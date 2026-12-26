"""Thin CLI entrypoint for `arch-harness` (doctor / floor / structure / gate / init / check / evolve)."""

from __future__ import annotations

import argparse
import datetime
import math
import sys
from pathlib import Path
from typing import Sequence

from arch_harness.adapters.ext_registry import (
    discover_extensions,
    resolve_extensions_root,
    resolve_runtime_argv,
)
from arch_harness.adapters.fs_scan import read_manifest_raw, read_text_if_exists, scan_structure, scan_test_plan
from arch_harness.adapters.fs_write import probe_init_workspace, validate_init_targets, write_init_files
from arch_harness.adapters.git_diff import check_git_available, collect_git_diff, resolve_default_base
from arch_harness.adapters.runner import run_gate_command
from arch_harness.core.check_policy import StepOutcome, aggregate_check
from arch_harness.core.evolve_rules import evaluate_evolve
from arch_harness.core.floor_rules import evaluate_floor, redact_text_secrets
from arch_harness.core.gate_policy import GateRunInput, evaluate_gates, select_gates_for_stage
from arch_harness.core.init_rules import (
    DEFAULT_WORKSPACE_UNIT_ROOTS,
    InitRequest,
    build_init_plan,
)
from arch_harness.core.manifest import (
    MANIFEST_REL_PATH,
    SUPPORTED_GATE_STAGES,
    Manifest,
    parse_iso_date,
    parse_manifest,
)
from arch_harness.core.report import Report, build_report, make_finding, render_json, render_text
from arch_harness.core.structure_rules import evaluate_structure, parse_passed_modules
from arch_harness.core.test_plan_rules import TEST_PLAN_REL_PATH, evaluate_test_plan_entries, parse_test_plan_entries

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


def run_env_preflight(repo_arg: str, tool: str) -> tuple[Path, Report | None]:
    """Validate Python >= 3.10, git availability, and target repository directory."""
    if sys.version_info < (3, 10):
        return (
            Path(repo_arg),
            _protocol_error(
                tool,
                "PROTO_PYTHON_TOO_OLD",
                ".",
                f"Python >= 3.10 is required, got {sys.version_info.major}.{sys.version_info.minor}",
                "Install or switch to Python 3.10 or newer before running arch-harness",
            ),
        )

    try:
        repo_root = Path(repo_arg).resolve()
    except (OSError, RuntimeError) as exc:
        return (
            Path(repo_arg),
            _protocol_error(
                tool,
                "PROTO_GIT_MISSING",
                ".",
                f"Failed to resolve repository path '{repo_arg}': {exc}",
                "Ensure --repo points to an accessible git repository without symlink loops",
            ),
        )
    git_ok, git_err = check_git_available(repo_root)
    if not git_ok:
        return (
            repo_root,
            _protocol_error(
                tool,
                "PROTO_GIT_MISSING",
                ".",
                git_err or "git check failed",
                "Ensure git is installed and --repo points to a valid git repository",
            ),
        )
    return repo_root, None


def run_preflight(repo_arg: str, tool: str) -> tuple[Path, Manifest | None, Report | None]:
    """Shared Fail-Closed preflight executed by doctor, floor, structure, gate, check, and evolve."""
    repo_root, env_err = run_env_preflight(repo_arg, tool)
    if env_err is not None:
        return repo_root, None, env_err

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


def _split_csv_flags(values: Sequence[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    items: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                items.append(cleaned)
    return tuple(items)


GATE_OUTPUT_TAIL_MAX_CHARS = 2048


def _build_gate_output_tail(stdout: str, stderr: str, max_chars: int = GATE_OUTPUT_TAIL_MAX_CHARS) -> str | None:
    parts = [p.strip() for p in (stdout, stderr) if p and p.strip()]
    if not parts:
        return None
    # Redact before truncating so secrets spanning the truncation boundary cannot leak their suffix.
    redacted = redact_text_secrets("\n".join(parts))
    if len(redacted) <= max_chars:
        return redacted
    if max_chars <= 3:
        return redacted[-max_chars:]
    return "..." + redacted[-(max_chars - 3) :]


def _validate_stage_arg(tool: str, stage: str | None, *, only: str | None) -> Report | None:
    if stage is None:
        return None
    if stage not in SUPPORTED_GATE_STAGES:
        return _protocol_error(
            tool,
            "PROTO_MANIFEST_INVALID",
            ".",
            f"Invalid --stage value {stage!r}: expected module, milestone, or final",
            "Pass --stage module, --stage milestone, or --stage final",
        )
    if only is not None:
        return _protocol_error(
            tool,
            "PROTO_MANIFEST_INVALID",
            ".",
            "Options --stage and --only cannot be used together",
            "Remove either --stage or --only and retry",
        )
    return None


def _execute_gates(
    repo_root: Path,
    manifest: Manifest,
    *,
    only: str | None,
    stage: str | None,
    timeout: float,
) -> tuple[str, int, int, list[dict[str, object]], list, tuple[str, ...]]:
    if only is not None:
        selected = [manifest.gates[only]]
        skipped_notes: list[str] = []
    else:
        selected, skipped_notes = select_gates_for_stage(manifest.gates, stage)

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
        exit_code, timed_out, duration_ms, stdout, stderr = run_gate_command(
            gate.command,
            cwd=repo_root,
            timeout_sec=float(timeout),
        )
        is_failure = timed_out or (exit_code != 0 and not (exit_code == 77 and gate.status == "deferred"))
        output_tail = _build_gate_output_tail(stdout, stderr) if is_failure else None
        run_inputs.append(
            GateRunInput(
                name=gate.name,
                configured_status=gate.status,
                has_command=True,
                exit_code=exit_code,
                timed_out=timed_out,
                duration_ms=duration_ms,
                output_tail=output_tail,
            )
        )
    status, exit_code, skipped, gate_records, findings = evaluate_gates(run_inputs)
    return status, exit_code, skipped, gate_records, findings, tuple(skipped_notes)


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

    stage_err = _validate_stage_arg("gate", args.stage, only=args.only)
    if stage_err is not None:
        return _emit(stage_err, as_json=args.json)

    if args.only is not None and args.only not in manifest.gates:
        report = _protocol_error(
            "gate",
            "GAT_UNKNOWN_GATE",
            MANIFEST_REL_PATH,
            f"Gate '{args.only}' is not defined in {MANIFEST_REL_PATH}",
            f"Check gates keys in {MANIFEST_REL_PATH} and pass an existing name to --only",
        )
        return _emit(report, as_json=args.json)

    status, exit_code, skipped, gate_records, findings, stage_unverified = _execute_gates(
        repo_root,
        manifest,
        only=args.only,
        stage=args.stage,
        timeout=float(args.timeout),
    )
    report = build_report(
        "gate",
        findings,
        status=status,
        exit_code=exit_code,
        skipped=skipped,
        unverified=stage_unverified,
        gates=gate_records,
    )
    return _emit(report, as_json=args.json)


def _cmd_init(args: argparse.Namespace) -> int:
    repo_root, env_err = run_env_preflight(args.repo, "init")
    if env_err is not None:
        return _emit(env_err, as_json=args.json)

    unit_roots = _split_csv_flags(args.unit_roots)
    probe_roots = unit_roots if unit_roots else DEFAULT_WORKSPACE_UNIT_ROOTS
    probe = probe_init_workspace(repo_root, args.shape, probe_roots)

    req = InitRequest(
        repo_name=repo_root.name or "root",
        repo_shape=args.shape,
        blueprint=args.blueprint,
        languages=_split_csv_flags(args.languages),
        unit_roots=unit_roots,
        explicit_units=tuple(args.unit or ()),
        capabilities=_split_csv_flags(args.capability),
        rule_key=args.rule_key,
        gate_specs=tuple(args.gate or ()),
        deferred_gate_specs=tuple(args.deferred_gate or ()),
        with_docs=bool(args.with_docs),
        dry_run=bool(args.dry_run),
        profile=args.profile,
    )
    plan, plan_err = build_init_plan(req, probe)
    if plan_err is not None or plan is None:
        assert plan_err is not None
        return _emit(plan_err, as_json=args.json)

    _, target_err = validate_init_targets(repo_root, plan.files_to_write)
    if target_err is not None:
        report = build_report(
            "init",
            [target_err],
            status="FAIL",
            exit_code=1,
            planned_files=plan.planned_files,
        )
        return _emit(report, as_json=args.json)

    if args.dry_run:
        report = build_report(
            "init",
            [],
            status="PASS",
            exit_code=0,
            planned_files=plan.planned_files,
        )
        return _emit(report, as_json=args.json, notes=("Dry-run mode: no files were written.",))

    written, write_err = write_init_files(repo_root, plan.files_to_write)
    written_by_path = {item["path"]: item for item in written}
    final_planned = [
        written_by_path.get(item["path"], item)
        for item in plan.planned_files
    ]
    if write_err is not None:
        report = build_report(
            "init",
            [write_err],
            status="FAIL",
            exit_code=1,
            planned_files=final_planned,
        )
        return _emit(report, as_json=args.json)

    report = build_report(
        "init",
        [],
        status="PASS",
        exit_code=0,
        planned_files=final_planned,
    )
    return _emit(report, as_json=args.json)


def _cmd_check(args: argparse.Namespace) -> int:
    repo_root, manifest, err_report = run_preflight(args.repo, "check")
    if err_report is not None or manifest is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)

    if args.today is not None:
        today, derr = parse_iso_date(args.today)
        if derr is not None or today is None:
            report = _protocol_error(
                "check",
                "PROTO_MANIFEST_INVALID",
                ".",
                f"Invalid --today value {args.today!r}: {derr}",
                "Pass a valid calendar date formatted as YYYY-MM-DD to --today",
            )
            return _emit(report, as_json=args.json)
    else:
        today = datetime.date.today()

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        report = _protocol_error(
            "check",
            "PROTO_MANIFEST_INVALID",
            ".",
            f"Invalid --timeout value {args.timeout}: must be a finite positive number",
            "Pass a finite positive number of seconds to --timeout",
        )
        return _emit(report, as_json=args.json)

    if args.skip_gates and args.only is not None:
        report = _protocol_error(
            "check",
            "PROTO_MANIFEST_INVALID",
            ".",
            "Options --skip-gates and --only cannot be used together",
            "Remove either --skip-gates or --only and retry arch-harness check",
        )
        return _emit(report, as_json=args.json)

    stage_err = _validate_stage_arg("check", args.stage, only=args.only)
    if stage_err is not None:
        return _emit(stage_err, as_json=args.json)

    if args.verify_evidence and args.stage not in ("milestone", "final"):
        report = _protocol_error(
            "check",
            "PROTO_MANIFEST_INVALID",
            ".",
            "Option --verify-evidence requires --stage milestone or --stage final",
            "Pass --stage milestone or --stage final alongside --verify-evidence",
        )
        return _emit(report, as_json=args.json)

    if args.only is not None and args.only not in manifest.gates:
        report = _protocol_error(
            "check",
            "GAT_UNKNOWN_GATE",
            MANIFEST_REL_PATH,
            f"Gate '{args.only}' is not defined in {MANIFEST_REL_PATH}",
            f"Check gates keys in {MANIFEST_REL_PATH} and pass an existing name to --only",
        )
        return _emit(report, as_json=args.json)

    base_ref, base_err = resolve_default_base(repo_root, args.base)
    if base_err is not None or base_ref is None:
        report = _protocol_error(
            "check",
            "PROTO_MANIFEST_INVALID",
            ".",
            base_err or "Failed to resolve git base ref",
            "Pass a valid git commit, branch, or tag to --base",
        )
        return _emit(report, as_json=args.json)

    diff_data, base_manifest, curr_manifest, diff_err = collect_git_diff(repo_root, base_ref)
    if diff_err is not None:
        report = _protocol_error(
            "check",
            "PROTO_MANIFEST_INVALID",
            ".",
            diff_err,
            "Ensure git diff can run cleanly against the specified --base ref",
        )
        return _emit(report, as_json=args.json)

    outcomes: list[StepOutcome] = [
        StepOutcome(step="doctor", status="PASS", exit_code=0),
    ]

    snapshot = scan_structure(repo_root, manifest)
    structure_findings = evaluate_structure(manifest, snapshot, today=today)
    structure_report = build_report("structure", structure_findings)
    outcomes.append(
        StepOutcome(
            step="structure",
            status=structure_report.status,
            exit_code=structure_report.exit_code,
            findings=structure_report.findings,
        )
    )

    floor_findings = evaluate_floor(
        manifest,
        diff_data,
        base_manifest_raw=base_manifest,
        current_manifest_raw=curr_manifest,
    )
    floor_report = build_report("floor", floor_findings)
    outcomes.append(
        StepOutcome(
            step="floor",
            status=floor_report.status,
            exit_code=floor_report.exit_code,
            findings=floor_report.findings,
        )
    )

    notes: tuple[str, ...] = ()
    if args.skip_gates:
        outcomes.append(
            StepOutcome(
                step="gate",
                status="SKIPPED",
                exit_code=0,
                unverified=("gates skipped via --skip-gates",),
            )
        )
    else:
        g_status, g_exit, g_skipped, g_records, g_findings, stage_unverified = _execute_gates(
            repo_root,
            manifest,
            only=args.only,
            stage=args.stage,
            timeout=float(args.timeout),
        )
        outcomes.append(
            StepOutcome(
                step="gate",
                status=g_status,
                exit_code=g_exit,
                findings=tuple(g_findings),
                skipped=g_skipped,
                unverified=stage_unverified,
                gates=tuple(g_records),
            )
        )
        notes = (SECURITY_NOTE,)

    if args.stage in ("milestone", "final"):
        plan_text, evidence_states = scan_test_plan(repo_root, verify_evidence=bool(args.verify_evidence))
        entries = parse_test_plan_entries(plan_text) if plan_text is not None else []
        if not entries:
            reason = "absent" if plan_text is None else "has 0 recognized entries"
            note = f"{TEST_PLAN_REL_PATH} {reason}; functional/scenario plan check skipped"
            outcomes.append(StepOutcome(step="test-plan", status="SKIPPED", exit_code=0, unverified=(note,)))
        else:
            cap_text = read_text_if_exists(repo_root, "spec/CAPABILITY-MAP.md")
            passed_mods = parse_passed_modules(cap_text) if cap_text is not None else frozenset()
            tp_findings, tp_unverified = evaluate_test_plan_entries(
                entries,
                stage=args.stage,
                passed_modules=passed_mods,
                verify_evidence=bool(args.verify_evidence),
                evidence_states=evidence_states,
            )
            tp_report = build_report("test-plan", tp_findings)
            outcomes.append(
                StepOutcome(
                    step="test-plan",
                    status=tp_report.status,
                    exit_code=tp_report.exit_code,
                    findings=tp_report.findings,
                    unverified=tuple(tp_unverified),
                )
            )

    report = aggregate_check(outcomes)
    return _emit(report, as_json=args.json, notes=notes)


def _cmd_evolve(args: argparse.Namespace) -> int:
    repo_root, manifest, err_report = run_preflight(args.repo, "evolve")
    if err_report is not None or manifest is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)

    if args.today is not None:
        today, derr = parse_iso_date(args.today)
        if derr is not None or today is None:
            report = _protocol_error(
                "evolve",
                "PROTO_MANIFEST_INVALID",
                ".",
                f"Invalid --today value {args.today!r}: {derr}",
                "Pass a valid calendar date formatted as YYYY-MM-DD to --today",
            )
            return _emit(report, as_json=args.json)
    else:
        today = datetime.date.today()

    if args.expiring_within < 0:
        report = _protocol_error(
            "evolve",
            "PROTO_MANIFEST_INVALID",
            ".",
            f"Invalid --expiring-within value {args.expiring_within}: must be >= 0",
            "Pass a non-negative integer number of days to --expiring-within",
        )
        return _emit(report, as_json=args.json)

    snapshot = scan_structure(repo_root, manifest)
    structure_findings = evaluate_structure(manifest, snapshot, today=today)
    proposals = evaluate_evolve(
        manifest,
        snapshot,
        structure_findings,
        today=today,
        expiring_within_days=args.expiring_within,
    )
    report = build_report("evolve", structure_findings, proposals=proposals)
    return _emit(report, as_json=args.json)


def _check_python_version(tool: str) -> Report | None:
    if sys.version_info < (3, 10):
        return _protocol_error(
            tool,
            "PROTO_PYTHON_TOO_OLD",
            ".",
            f"Python >= 3.10 is required, got {sys.version_info.major}.{sys.version_info.minor}",
            "Install or switch to Python 3.10 or newer before running arch-harness",
        )
    return None


def _load_extensions_or_error(tool: str) -> tuple[dict | None, Report | None]:
    ver_err = _check_python_version(tool)
    if ver_err is not None:
        return None, ver_err
    ext_root = resolve_extensions_root()
    if ext_root is None:
        return None, _protocol_error(
            tool,
            "EXT_MANIFEST_INVALID",
            "extensions",
            "Could not locate bundled or repository extensions directory",
            "Reinstall arch-harness or run from the source repository containing extensions/",
        )
    discovered, findings = discover_extensions(ext_root)
    if findings:
        return None, build_report(tool, findings, status="PROTOCOL_ERROR", exit_code=2)
    return discovered, None


def _cmd_ext_list(args: argparse.Namespace) -> int:
    discovered, err_report = _load_extensions_or_error("ext")
    if err_report is not None or discovered is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)
    ext_items = [
        {
            "name": manifest.name,
            "description": manifest.description,
            "tools": [
                {
                    "name": tool.name,
                    "runtime": tool.runtime,
                    "entry": tool.entry,
                    "description": tool.description,
                }
                for _, tool in sorted(manifest.tools.items())
            ],
        }
        for _, (_, manifest) in sorted(discovered.items())
    ]
    report = build_report("ext", [], status="PASS", exit_code=0, extensions=ext_items)
    return _emit(report, as_json=args.json)


def _cmd_ext_path(args: argparse.Namespace) -> int:
    discovered, err_report = _load_extensions_or_error("ext")
    if err_report is not None or discovered is None:
        assert err_report is not None
        return _emit(err_report, as_json=args.json)
    if args.extension not in discovered:
        known = ", ".join(sorted(discovered)) or "none"
        report = _protocol_error(
            "ext",
            "EXT_UNKNOWN",
            args.extension,
            f"Unknown extension '{args.extension}' (available: {known})",
            "Run `arch-harness ext list` to inspect available extensions",
        )
        return _emit(report, as_json=args.json)
    ext_dir, manifest = discovered[args.extension]
    if args.tool is None:
        resolved = ext_dir
        item = {"name": manifest.name, "path": str(resolved)}
    else:
        if args.tool not in manifest.tools:
            known_tools = ", ".join(sorted(manifest.tools)) or "none"
            report = _protocol_error(
                "ext",
                "EXT_UNKNOWN",
                f"{args.extension}/{args.tool}",
                f"Unknown tool '{args.tool}' in extension '{args.extension}' (available: {known_tools})",
                "Run `arch-harness ext list` to inspect available tools",
            )
            return _emit(report, as_json=args.json)
        tool_spec = manifest.tools[args.tool]
        resolved = (ext_dir / tool_spec.entry).resolve()
        item = {"name": manifest.name, "tool": tool_spec.name, "runtime": tool_spec.runtime, "path": str(resolved)}
    if args.json:
        report = build_report("ext", [], status="PASS", exit_code=0, extensions=[item])
        return _emit(report, as_json=True)
    print(str(resolved))
    return 0


def _cmd_ext_run(args: argparse.Namespace) -> int:
    raw_tool_args = list(args.tool_args or ())
    if raw_tool_args and raw_tool_args[0] == "--":
        raw_tool_args = raw_tool_args[1:]
    want_json = "--json" in raw_tool_args

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        report = _protocol_error(
            "ext",
            "PROTO_MANIFEST_INVALID",
            ".",
            f"Invalid --timeout value {args.timeout}: must be a finite positive number",
            "Pass a finite positive number of seconds to --timeout",
        )
        return _emit(report, as_json=want_json)

    discovered, err_report = _load_extensions_or_error("ext")
    if err_report is not None or discovered is None:
        assert err_report is not None
        return _emit(err_report, as_json=want_json)

    if args.extension not in discovered:
        known = ", ".join(sorted(discovered)) or "none"
        report = _protocol_error(
            "ext",
            "EXT_UNKNOWN",
            args.extension,
            f"Unknown extension '{args.extension}' (available: {known})",
            "Run `arch-harness ext list` to inspect available extensions",
        )
        return _emit(report, as_json=want_json)

    ext_dir, manifest = discovered[args.extension]
    if args.tool not in manifest.tools:
        known_tools = ", ".join(sorted(manifest.tools)) or "none"
        report = _protocol_error(
            "ext",
            "EXT_UNKNOWN",
            f"{args.extension}/{args.tool}",
            f"Unknown tool '{args.tool}' in extension '{args.extension}' (available: {known_tools})",
            "Run `arch-harness ext list` to inspect available tools",
        )
        return _emit(report, as_json=want_json)

    tool_spec = manifest.tools[args.tool]
    entry_path = (ext_dir / tool_spec.entry).resolve()
    argv, rt_err = resolve_runtime_argv(tool_spec.runtime, entry_path, raw_tool_args)
    if rt_err is not None or argv is None:
        report = _protocol_error(
            "ext",
            "EXT_RUNTIME_MISSING",
            f"{args.extension}/{args.tool}",
            rt_err or f"Runtime '{tool_spec.runtime}' is unavailable",
            f"Install '{tool_spec.runtime}' and ensure it is available on PATH before running this extension",
        )
        return _emit(report, as_json=want_json)

    exit_code, timed_out, duration_ms, stdout, stderr = run_gate_command(
        tuple(argv),
        cwd=Path.cwd(),
        timeout_sec=float(args.timeout),
    )
    if timed_out:
        report = build_report(
            "ext",
            [
                make_finding(
                    "GAT_CMD_TIMEOUT",
                    f"{args.extension}/{args.tool}",
                    1,
                    f"Extension tool '{args.extension}/{args.tool}' timed out after {duration_ms}ms",
                    "Increase --timeout or inspect the extension tool for hangs",
                )
            ],
            status="FAIL",
            exit_code=1,
        )
        return _emit(report, as_json=want_json)

    if stdout:
        sys.stdout.write(stdout)
    if stderr:
        sys.stderr.write(stderr)
    return 1 if exit_code is None else int(exit_code)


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
    p_gate.add_argument("--stage", default=None, help="Run cumulative gates up to stage: module, milestone, or final.")
    p_gate.add_argument("--timeout", type=float, default=120.0, help="Per-gate timeout in seconds (default: 120).")
    p_gate.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_gate.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_gate.set_defaults(func=_cmd_gate)

    p_init = subparsers.add_parser("init", help="Initialize a minimal Schema v1 .harness/manifest.json without overwriting.")
    p_init.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_init.add_argument("--shape", default="single", choices=("single", "workspace"), help="Repository shape (default: single).")
    p_init.add_argument("--blueprint", default="contract-core", help="Architecture blueprint (default: contract-core).")
    p_init.add_argument("--languages", action="append", required=True, help="Comma-separated or repeatable language codes.")
    p_init.add_argument("--unit-roots", action="append", default=None, help="Safe POSIX unitRoots (workspace only).")
    p_init.add_argument("--unit", action="append", default=None, help="Explicit unit path (repeatable, workspace only).")
    p_init.add_argument("--capability", action="append", default=None, help="Unit capability tag (comma-separated or repeatable).")
    p_init.add_argument("--rule-key", default=None, help="Explicit ruleKey (single-unit initialization only).")
    p_init.add_argument("--gate", action="append", default=None, help="Enabled gate NAME=COMMAND (repeatable).")
    p_init.add_argument("--deferred-gate", action="append", default=None, help="Deferred gate NAME or NAME=MODULE_ID (repeatable).")
    p_init.add_argument("--with-docs", action="store_true", help="Create minimal AGENTS.md and CONSTRAINTS.md if missing.")
    p_init.add_argument(
        "--profile",
        default="standard",
        choices=("lite", "standard", "strict"),
        help="Initialization profile (default: standard).",
    )
    p_init.add_argument("--dry-run", action="store_true", help="Validate and preview planned files without writing.")
    p_init.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_init.set_defaults(func=_cmd_init)

    p_check = subparsers.add_parser("check", help="Run doctor, structure, floor, and gate checks in one aggregated report.")
    p_check.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_check.add_argument("--base", default=None, help="Git base ref to diff against.")
    p_check.add_argument("--today", default=None, help="Override today's date (YYYY-MM-DD) for deterministic checks.")
    p_check.add_argument("--only", default=None, help="Run only the named gate.")
    p_check.add_argument("--stage", default=None, help="Run cumulative gates and TEST-PLAN checks for: module, milestone, or final.")
    p_check.add_argument(
        "--verify-evidence",
        action="store_true",
        help="Verify declared screenshot/video evidence files exist and are non-empty on disk (milestone/final only).",
    )
    p_check.add_argument("--timeout", type=float, default=120.0, help="Per-gate timeout in seconds (default: 120).")
    p_check.add_argument("--skip-gates", action="store_true", help="Skip gate execution and record it in unverified.")
    p_check.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_check.set_defaults(func=_cmd_check)

    p_evolve = subparsers.add_parser("evolve", help="Emit strictly read-only harness evolution proposals.")
    p_evolve.add_argument("--repo", default=".", help="Target repository path (default: '.').")
    p_evolve.add_argument("--today", default=None, help="Override today's date (YYYY-MM-DD) for deterministic checks.")
    p_evolve.add_argument("--expiring-within", type=int, default=14, help="Days ahead to warn about expiring exemptions (default: 14).")
    p_evolve.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_evolve.set_defaults(func=_cmd_evolve)

    p_ext = subparsers.add_parser("ext", help="Discover, locate, or run bundled Layer-3 extensions.")
    ext_sub = p_ext.add_subparsers(dest="ext_command", required=True)

    p_ext_list = ext_sub.add_parser("list", help="List available Layer-3 extensions and tools.")
    p_ext_list.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_ext_list.set_defaults(func=_cmd_ext_list)

    p_ext_path = ext_sub.add_parser("path", help="Print the verified path of an extension or tool entrypoint.")
    p_ext_path.add_argument("extension", help="Extension directory name (e.g., ext-python).")
    p_ext_path.add_argument("tool", nargs="?", default=None, help="Optional tool name declared in extension.json.")
    p_ext_path.add_argument("--json", action="store_true", help="Emit strictly valid JSON report to stdout.")
    p_ext_path.set_defaults(func=_cmd_ext_path)

    p_ext_run = ext_sub.add_parser("run", help="Run a bundled Layer-3 extension tool with timeout and killpg.")
    p_ext_run.add_argument("--timeout", type=float, default=120.0, help="Tool timeout in seconds (default: 120).")
    p_ext_run.add_argument("extension", help="Extension directory name (e.g., ext-python).")
    p_ext_run.add_argument("tool", help="Tool name declared in extension.json.")
    p_ext_run.add_argument("tool_args", nargs=argparse.REMAINDER, help="Arguments forwarded to the extension tool.")
    p_ext_run.set_defaults(func=_cmd_ext_run)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
