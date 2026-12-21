#!/usr/bin/env python3
"""Thin Layer-3 Go native toolchain adapter (gofmt / vet / test-race / govulncheck)."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

SUPPORTED_CHECKS = ("gofmt", "vet", "test-race", "govulncheck")


def _finding(code: str, file: str, line: int, message: str, fix_hint: str, action: str = "AUTO_FIXABLE") -> dict[str, Any]:
    tier = "A" if action == "STOP_AND_ASK_HUMAN" else ("B" if action == "PLAN_UPDATE" else "C")
    return {"code": code, "severity": "blocking", "tier": tier, "file": file, "line": max(1, int(line)), "message": message, "fixHint": fix_hint, "action": action}


def _emit(findings: list[dict[str, Any]], *, status: str, exit_code: int, as_json: bool, skipped: int = 0) -> int:
    payload = {"schemaVersion": 1, "tool": "check-go-toolchain", "status": status, "exitCode": exit_code, "findings": findings, "summary": {"blocking": len(findings), "warn": 0, "skipped": skipped}, "unverified": []}
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[check-go-toolchain] status={status} exitCode={exit_code} blocking={len(findings)} skipped={skipped}")
        for f in findings:
            print(f"  [BLOCKING][{f['code']}] {f['file']}:{f['line']} - {f['message']}")
    return exit_code


def _run_cmd(argv: list[str], cwd: Path, timeout_sec: float) -> tuple[int | None, bool, str, str]:
    proc = subprocess.Popen(argv, cwd=str(cwd), shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bridge native Go checks into 4-state JSON.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--checks", default="gofmt,vet")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--deferred", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        return _emit([_finding("GO_CHECK_INVALID", ".", 1, f"Invalid --timeout '{args.timeout}'", "Pass a finite positive number of seconds", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    try:
        repo_root = Path(args.repo).resolve()
    except (OSError, RuntimeError) as exc:
        return _emit([_finding("GO_PATH_INVALID", args.repo, 1, f"Failed to resolve repository path: {exc}", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    if not repo_root.is_dir():
        return _emit([_finding("GO_PATH_INVALID", args.repo, 1, "Repository path is not a directory", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    checks = [c.strip() for c in args.checks.split(",") if c.strip()]
    unknown = [c for c in checks if c not in SUPPORTED_CHECKS]
    if not checks or unknown:
        return _emit([_finding("GO_CHECK_INVALID", ".", 1, f"Unsupported --checks: {', '.join(unknown) or 'empty'}", f"Use a subset of: {', '.join(SUPPORTED_CHECKS)}", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    targets: list[str] = []
    for raw in args.target:
        rel = Path(raw)
        if not raw or "\x00" in raw or raw.startswith("-") or rel.is_absolute() or ".." in rel.parts:
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Invalid --target '{raw}'", "Use a repository-relative target without '..' or leading '-'", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        try:
            resolved_target = (repo_root / rel).resolve()
        except (OSError, RuntimeError) as exc:
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Failed to resolve --target '{raw}': {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        if not resolved_target.is_relative_to(repo_root):
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Escaping --target '{raw}'", "Keep --target inside the repository", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        targets.append(raw)

    findings: list[dict[str, Any]] = []
    skipped = 0
    for check in checks:
        bin_name = "gofmt" if check == "gofmt" else ("govulncheck" if check == "govulncheck" else "go")
        binary = shutil.which(bin_name)
        if binary is None:
            if args.deferred:
                skipped += 1
                continue
            return _emit([_finding("GO_TOOL_MISSING", bin_name, 1, f"Required tool '{bin_name}' was not found on PATH", f"Install '{bin_name}' or use --deferred", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        if check == "gofmt":
            cmd = [binary, "-l", "--", *(targets or ["."])]
        elif check == "vet":
            cmd = [binary, "vet", *(targets or ["./..."])]
        elif check == "test-race":
            cmd = [binary, "test", "-race", *(targets or ["./..."])]
        else:
            cmd = [binary, *(targets or ["./..."])]
        rc, timed_out, out, err = _run_cmd(cmd, repo_root, args.timeout)
        if timed_out:
            findings.append(_finding("GO_TOOL_TIMEOUT", check, 1, f"Check '{check}' timed out after {args.timeout}s", "Increase --timeout or narrow --target"))
        elif check == "gofmt" and rc == 0:
            for line in out.splitlines():
                if line.strip():
                    findings.append(_finding("GO_UNFORMATTED", line.strip(), 1, "File is not gofmt-formatted", f"Run `gofmt -w {line.strip()}`"))
        elif rc != 0:
            detail = (err or out).strip().splitlines()[-1:] or [f"exited with code {rc}"]
            findings.append(_finding(f"GO_{check.upper().replace('-', '_')}_FAILED", check, 1, f"{check} failed: {detail[0][:240]}", f"Run '{check}' directly to inspect full diagnostics"))

    if findings:
        return _emit(findings, status="FAIL", exit_code=1, as_json=args.json, skipped=skipped)
    if skipped == len(checks):
        return _emit([], status="SKIPPED", exit_code=77, as_json=args.json, skipped=skipped)
    return _emit([], status="PASS", exit_code=0, as_json=args.json, skipped=skipped)


if __name__ == "__main__":
    raise SystemExit(main())
