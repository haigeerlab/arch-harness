#!/usr/bin/env python3
"""Thin Layer-3 Python native toolchain adapter (ruff / mypy / pyright / bandit / unittest)."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SUPPORTED_CHECKS = ("ruff", "mypy", "pyright", "bandit", "unittest")
INSTALL_HINTS = {
    "ruff": "Install ruff (`python3 -m pip install ruff`) or use --deferred",
    "mypy": "Install mypy (`python3 -m pip install mypy`) or use --deferred",
    "pyright": "Install pyright or use --deferred",
    "bandit": "Install bandit (`python3 -m pip install bandit`) or use --deferred",
}


def _finding(code: str, file: str, line: int, message: str, fix_hint: str, action: str = "AUTO_FIXABLE") -> dict[str, Any]:
    tier = "A" if action == "STOP_AND_ASK_HUMAN" else ("B" if action == "PLAN_UPDATE" else "C")
    return {
        "code": code,
        "severity": "blocking",
        "tier": tier,
        "file": file,
        "line": max(1, int(line)),
        "message": message,
        "fixHint": fix_hint,
        "action": action,
    }


def _emit(findings: list[dict[str, Any]], *, status: str, exit_code: int, as_json: bool, skipped: int = 0) -> int:
    payload = {
        "schemaVersion": 1,
        "tool": "check-py-toolchain",
        "status": status,
        "exitCode": exit_code,
        "findings": findings,
        "summary": {"blocking": sum(1 for f in findings if f["severity"] == "blocking"), "warn": 0, "skipped": skipped},
        "unverified": [],
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[check-py-toolchain] status={status} exitCode={exit_code} blocking={payload['summary']['blocking']} skipped={skipped}")
        for f in findings:
            print(f"  [{f['severity'].upper()}][{f['code']}] {f['file']}:{f['line']} - {f['message']}")
    return exit_code


def _run_cmd(argv: list[str], cwd: Path, timeout_sec: float) -> tuple[int | None, bool, str, str]:
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd),
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout_sec)
        return proc.returncode, False, out, err
    except subprocess.TimeoutExpired:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            time.sleep(0.2)
        try:
            proc.communicate(timeout=1.0)
        except Exception:
            pass
        return None, True, "", ""


def _parse_json_output(check: str, raw: str, repo_root: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    items: list[dict[str, Any]] = []
    if check == "ruff" and isinstance(data, list):
        for entry in data:
            loc = entry.get("location") or {}
            file_raw = str(entry.get("filename") or ".")
            try:
                rel = Path(file_raw).resolve().relative_to(repo_root).as_posix()
            except ValueError:
                rel = file_raw
            items.append(_finding(f"PY_RUFF_{entry.get('code') or 'ERR'}", rel, int(loc.get("row") or 1), str(entry.get("message") or "ruff violation"), "Fix the reported ruff diagnostic"))
    elif check == "bandit" and isinstance(data, dict):
        for entry in data.get("results") or []:
            items.append(_finding("PY_BANDIT_FINDING", str(entry.get("filename") or "."), int(entry.get("line_number") or 1), str(entry.get("issue_text") or "bandit security finding"), "Address the security issue reported by bandit"))
    elif check == "pyright" and isinstance(data, dict):
        for entry in data.get("generalDiagnostics") or []:
            if entry.get("severity") != "error":
                continue
            rng = (entry.get("range") or {}).get("start") or {}
            items.append(_finding("PY_TYPE_ERROR", str(entry.get("file") or "."), int(rng.get("line", 0)) + 1, str(entry.get("message") or "pyright error"), "Fix the reported pyright type error"))
    return items


def _validate_targets(repo_root: Path, targets: list[str]) -> tuple[list[str], list[dict[str, Any]]]:
    clean: list[str] = []
    for raw in targets:
        rel = Path(raw)
        if not raw or "\x00" in raw or raw.startswith("-") or rel.is_absolute() or ".." in rel.parts:
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Invalid --target '{raw}'", "Use repository-relative paths without '..' or leading '-'", action="PLAN_UPDATE")]
        try:
            resolved = (repo_root / rel).resolve()
        except (OSError, RuntimeError) as exc:
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Failed to resolve --target '{raw}': {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")]
        if not resolved.is_relative_to(repo_root):
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Target '{raw}' escapes repository root", "Keep --target inside the repository", action="STOP_AND_ASK_HUMAN")]
        clean.append(raw)
    return clean, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bridge native Python linters, typecheckers, security, and tests.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--checks", default="ruff")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--deferred", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        return _emit([_finding("PY_CHECK_INVALID", ".", 1, f"Invalid --timeout '{args.timeout}'", "Pass a finite positive number of seconds", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    try:
        repo_root = Path(args.repo).resolve()
    except (OSError, RuntimeError) as exc:
        return _emit([_finding("PY_PATH_INVALID", args.repo, 1, f"Failed to resolve repository path: {exc}", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    if not repo_root.is_dir():
        return _emit([_finding("PY_PATH_INVALID", args.repo, 1, "Repository path is not a directory", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    checks = [c.strip() for c in args.checks.split(",") if c.strip()]
    unknown = [c for c in checks if c not in SUPPORTED_CHECKS]
    if not checks or unknown:
        return _emit([_finding("PY_CHECK_INVALID", ".", 1, f"Unsupported --checks: {', '.join(unknown) or 'empty'}", f"Use a comma-separated subset of: {', '.join(SUPPORTED_CHECKS)}", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    targets, t_errs = _validate_targets(repo_root, args.target)
    if t_errs:
        return _emit(t_errs, status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    findings: list[dict[str, Any]] = []
    skipped = 0
    for check in checks:
        scope = targets or (["src", "tests"] if check == "ruff" and (repo_root / "src").is_dir() and (repo_root / "tests").is_dir() else ["."])
        if check == "unittest":
            argv_cmd = [sys.executable, "-m", "unittest", "discover", "-s", targets[0] if targets else "tests", "-t", "."]
        else:
            binary = shutil.which(check)
            if binary is None:
                if args.deferred:
                    skipped += 1
                    continue
                return _emit([_finding("PY_TOOL_MISSING", check, 1, f"Required tool '{check}' was not found on PATH", INSTALL_HINTS[check], action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
            if check == "ruff":
                argv_cmd = [binary, "check", "--output-format", "json", "--", *scope]
            elif check == "bandit":
                argv_cmd = [binary, "-r", "-q", "-f", "json", "--", *scope]
            elif check == "pyright":
                argv_cmd = [binary, "--outputjson", "--", *scope]
            else:
                argv_cmd = [binary, "--", *scope]

        rc, timed_out, out, err = _run_cmd(argv_cmd, repo_root, args.timeout)
        if timed_out:
            findings.append(_finding("PY_TOOL_TIMEOUT", check, 1, f"Check '{check}' timed out after {args.timeout}s", "Increase --timeout or narrow --target"))
        elif rc != 0:
            parsed = _parse_json_output(check, out, repo_root) if check in ("ruff", "bandit", "pyright") else []
            if parsed:
                findings.extend(parsed)
            else:
                detail = (err or out).strip().splitlines()[-1:] or [f"exited with code {rc}"]
                findings.append(_finding(f"PY_{check.upper()}_FAILED", check, 1, f"{check} failed: {detail[0][:240]}", f"Run '{check}' directly to inspect full diagnostics"))

    if findings:
        return _emit(findings, status="FAIL", exit_code=1, as_json=args.json, skipped=skipped)
    if skipped == len(checks):
        return _emit([], status="SKIPPED", exit_code=77, as_json=args.json, skipped=skipped)
    return _emit([], status="PASS", exit_code=0, as_json=args.json, skipped=skipped)


if __name__ == "__main__":
    raise SystemExit(main())
