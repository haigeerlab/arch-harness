"""Thin CLI entrypoint for `arch-harness` (doctor / floor / structure / gate)."""

from __future__ import annotations

import argparse
import datetime
import math
import sys
from pathlib import Path
from typing import Sequence

from arch_harness.adapters.fs_scan import read_manifest_raw, scan_structure
from arch_harness.adapters.git_diff import check_git_available, collect_git_diff, resolve_default_base
from arch_harness.adapters.runner import run_gate_command
from arch_harness.core.floor_rules import evaluate_floor
from arch_harness.core.gate_policy import GateRunInput, evaluate_gates
from arch_harness.core.manifest import MANIFEST_REL_PATH, Manifest, parse_iso_date, parse_manifest
from arch_harness.core.report import Report, build_report, make_finding, render_json, render_text
from arch_harness.core.structure_rules import evaluate_structure

SECURITY_NOTE = "Security: Do not run `arch-harness gate` directly on unreviewed external PRs."


def _emit(report: Report, *, as_json: bool, notes: tuple[str, ...] = ()) -> int:
    if as_json:
        print(render_json(report))
    else:
        print(render_text(report, notes=notes))
    return report.exit_code


def _protocol_error(tool: str, code: str, file: str, message: str, fix_hint: str) -> Report:
    return build_report(
        tool,
        [make_finding(code, file, 1, message, fix_hint)],
        status="PROTOCOL_ERROR",
        exit_code=2,
    )


def run_preflight(repo_arg: str, tool: str) -> tuple[Path, Manifest | None, Report | None]:
    """Shared Fail-Closed preflight executed by doctor, floor, structure, and gate."""
    if sys.version_info < (3, 10):
        return (
            Path(repo_arg),
            None,
            _protocol_error(
                tool,
                "PROTO_PYTHON_TOO_OLD",
                ".",
                f"Python >= 3.10 is required, got {sys.version_info.major}.{sys.version_info.minor}",
                "Install or switch to Python 3.10 or newer before running arch-harness",
            ),
        )

    repo_root = Path(repo_arg).resolve()
    git_ok, git_err = check_git_available(repo_root)
    if not git_ok:
        return (
            repo_root,
            None,
            _protocol_error(
                tool,
                "PROTO_GIT_MISSING",
                ".",
                git_err or "git check failed",
                "Ensure git is installed and --repo points to a valid git repository",
            ),
        )

    exists, raw_data, read_err = read_manifest_raw(repo_root)
    if not exists:
        return (
            repo_root,
            None,
            _protocol_error(
                tool,
                "PROTO_MANIFEST_MISSING",
                MANIFEST_REL_PATH,
                f"Missing {MANIFEST_REL_PATH} in '{repo_root.name}'",
                f"Create {MANIFEST_REL_PATH} conforming to Schema v1 before running {tool}",
            ),
        )
    if read_err is not None:
        return (
            repo_root,
            None,
            _protocol_error(
                tool,
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                read_err,
                f"Fix syntax or path issues in {MANIFEST_REL_PATH} so it is valid JSON",
            ),
        )

    manifest, findings = parse_manifest(raw_data)
    if findings or manifest is None:
        return (
            repo_root,
            None,
            build_report(tool, findings, status="PROTOCOL_ERROR", exit_code=2),
        )
    return repo_root, manifest, None


def _cmd_doctor(args: argparse.Namespace) -> int:
    _, _, err_report = run_preflight(args.repo, "doctor")
    if err_report is not None:
        return _emit(err_report, as_json=args.json)
    report = build_report("doctor", [], status="PASS", exit_code=0)
    return _emit(report, as_json=args.json, notes=(SECURITY_NOTE,))


def _cmd_floor(args: argparse.Namespace) -> int:
    repo_root, manifest, err_report = run_preflight(args.repo, "floor")
    if err_report is not None or manifest is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)

    base_ref, base_err = resolve_default_base(repo_root, args.base)
    if base_err is not None or base_ref is None:
        report = _protocol_error(
            "floor",
            "PROTO_MANIFEST_INVALID",
            ".",
            base_err or "Failed to resolve git base ref",
            "Pass a valid git commit, branch, or tag to --base",
        )
        return _emit(report, as_json=args.json)

    diff_data, base_manifest, curr_manifest, diff_err = collect_git_diff(repo_root, base_ref)
    if diff_err is not None:
        report = _protocol_error(
            "floor",
            "PROTO_MANIFEST_INVALID",
            ".",
            diff_err,
            "Ensure git diff can run cleanly against the specified --base ref",
        )
        return _emit(report, as_json=args.json)

    findings = evaluate_floor(
        manifest,
        diff_data,
        base_manifest_raw=base_manifest,
        current_manifest_raw=curr_manifest,
    )
    report = build_report("floor", findings)
    return _emit(report, as_json=args.json)


def _cmd_structure(args: argparse.Namespace) -> int:
    repo_root, manifest, err_report = run_preflight(args.repo, "structure")
    if err_report is not None or manifest is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)

    if args.today is not None:
        today, derr = parse_iso_date(args.today)
        if derr is not None or today is None:
            report = _protocol_error(
                "structure",
                "PROTO_MANIFEST_INVALID",
                ".",
                f"Invalid --today value {args.today!r}: {derr}",
                "Pass a valid calendar date formatted as YYYY-MM-DD to --today",
            )
            return _emit(report, as_json=args.json)
    else:
        today = datetime.date.today()

    snapshot = scan_structure(repo_root, manifest)
    findings = evaluate_structure(manifest, snapshot, today=today)
    report = build_report("structure", findings)
    return _emit(report, as_json=args.json)


def _cmd_gate(args: argparse.Namespace) -> int:
    repo_root, manifest, err_report = run_preflight(args.repo, "gate")
    if err_report is not None or manifest is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        report = _protocol_error(
            "gate",
            "PROTO_MANIFEST_INVALID",
            ".",
            f"Invalid --timeout value {args.timeout}: must be a finite positive number",
            "Pass a finite positive number of seconds to --timeout",
        )
        return _emit(report, as_json=args.json)

    if args.only is not None:
        if args.only not in manifest.gates:
            report = _protocol_error(
                "gate",
                "GAT_UNKNOWN_GATE",
                MANIFEST_REL_PATH,
                f"Gate '{args.only}' is not defined in {MANIFEST_REL_PATH}",
                f"Check gates keys in {MANIFEST_REL_PATH} and pass an existing name to --only",
            )
            return _emit(report, as_json=args.json)
        selected = [manifest.gates[args.only]]
    else:
        selected = list(manifest.gates.values())

    run_inputs: list[GateRunInput] = []
    for gate in selected:
        if gate.status == "deferred" and gate.command is None:
            run_inputs.append(
                GateRunInput(
                    name=gate.name,
                    configured_status=gate.status,
                    has_command=False,
                    exit_code=None,
                    timed_out=False,
                    duration_ms=0,
                )
            )
            continue
        assert gate.command is not None
        exit_code, timed_out, duration_ms, _, _ = run_gate_command(
            gate.command,
            cwd=repo_root,
            timeout_sec=float(args.timeout),
        )
        run_inputs.append(
            GateRunInput(
                name=gate.name,
                configured_status=gate.status,
                has_command=True,
                exit_code=exit_code,
                timed_out=timed_out,
                duration_ms=duration_ms,
            )
        )

    status, exit_code, skipped, gate_records, findings = evaluate_gates(run_inputs)
    report = build_report(
        "gate",
        findings,
        status=status,
        exit_code=exit_code,
        skipped=skipped,
        gates=gate_records,
    )
    return _emit(report, as_json=args.json)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arch-harness",
        description="Universal zero-dependency software engineering harness core board.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_doctor = subparsers.add_parser("doctor", help="Validate runtime, git, and manifest v1 protocol.")
    p_doctor.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_doctor.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_doctor.set_defaults(func=_cmd_doctor)

    p_floor = subparsers.add_parser("floor", help="Scan git diff for Tier-A edits, suppressions, and secrets.")
    p_floor.add_argument("--base", default=None, help="Git base ref to diff against.")
    p_floor.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_floor.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_floor.set_defaults(func=_cmd_floor)

    p_structure = subparsers.add_parser(
        "structure",
        help="Verify doc budgets, links, unit registration, gate promotions, and stale exemptions.",
    )
    p_structure.add_argument("--today", default=None, help="Override today's date (YYYY-MM-DD) for deterministic checks.")
    p_structure.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_structure.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_structure.set_defaults(func=_cmd_structure)

    p_gate = subparsers.add_parser("gate", help="Run staged manifest gates with unified 0/1/2/77 exit codes.")
    p_gate.add_argument("--only", default=None, help="Run only the named gate.")
    p_gate.add_argument("--timeout", type=float, default=120.0, help="Per-gate timeout in seconds (default: 120).")
    p_gate.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_gate.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_gate.set_defaults(func=_cmd_gate)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
