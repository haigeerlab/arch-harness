#!/usr/bin/env python3
"""Thin Layer-3 Go core purity checker bridging stdlib go/parser + go/ast."""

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


def _finding(code: str, file: str, line: int, message: str, fix_hint: str, action: str = "AUTO_FIXABLE") -> dict[str, Any]:
    tier = "A" if action == "STOP_AND_ASK_HUMAN" else ("B" if action == "PLAN_UPDATE" else "C")
    return {"code": code, "severity": "blocking", "tier": tier, "file": file, "line": max(1, int(line)), "message": message, "fixHint": fix_hint, "action": action}


def _emit(findings: list[dict[str, Any]], *, status: str, exit_code: int, as_json: bool, skipped: int = 0) -> int:
    payload = {"schemaVersion": 1, "tool": "check-go-purity", "status": status, "exitCode": exit_code, "findings": findings, "summary": {"blocking": len(findings), "warn": 0, "skipped": skipped}, "unverified": []}
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[check-go-purity] status={status} exitCode={exit_code} blocking={len(findings)} skipped={skipped}")
        for f in findings:
            print(f"  [BLOCKING][{f['code']}] {f['file']}:{f['line']} - {f['message']}")
    return exit_code


def _run_go(argv: list[str], cwd: Path, timeout_sec: float) -> tuple[int | None, bool, str, str]:
    env = dict(os.environ, GOWORK="off")
    proc = subprocess.Popen(argv, cwd=str(cwd), env=env, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)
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
    parser = argparse.ArgumentParser(description="Check Go internal/core purity via stdlib go/parser.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--core-dir", action="append", default=[])
    parser.add_argument("--forbid-import", action="append", default=[])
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

    requested = args.core_dir or ["internal/core"]
    scan_dirs: list[str] = []
    for raw in requested:
        rel = Path(raw)
        if not raw or "\x00" in raw or raw.startswith("-") or rel.is_absolute() or ".." in rel.parts:
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Invalid --core-dir '{raw}'", "Use a repository-relative path without '..' or leading '-'", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        raw_cand = repo_root / rel
        try:
            cand = raw_cand.resolve(strict=raw_cand.is_symlink())
        except (OSError, RuntimeError) as exc:
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Failed to resolve --core-dir '{raw}': {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        if not cand.is_relative_to(repo_root):
            return _emit([_finding("GO_PATH_INVALID", raw, 1, f"Core directory '{raw}' escapes repository root", "Remove escaping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
        if cand.is_dir():
            for go_file in sorted(cand.rglob("*.go")):
                try:
                    resolved_go = go_file.resolve(strict=True)
                except (OSError, RuntimeError) as exc:
                    return _emit([_finding("GO_PATH_INVALID", go_file.name, 1, f"Failed to resolve Go file symlink: {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
                if not resolved_go.is_relative_to(repo_root):
                    return _emit([_finding("GO_PATH_INVALID", go_file.name, 1, "Symlinked Go file escapes repository root", "Remove escaping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
            scan_dirs.append(str(cand))
    if not scan_dirs:
        if args.deferred:
            return _emit([], status="SKIPPED", exit_code=77, as_json=args.json, skipped=1)
        return _emit([_finding("GO_PATH_INVALID", requested[0], 1, f"Core directory '{requested[0]}' not found", "Pass --core-dir <rel> or --deferred", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    go_bin = shutil.which("go")
    if go_bin is None:
        if args.deferred:
            return _emit([], status="SKIPPED", exit_code=77, as_json=args.json, skipped=1)
        return _emit([_finding("GO_TOOL_MISSING", "go", 1, "Required tool 'go' was not found on PATH", "Install Go 1.21+ or use --deferred", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    astcheck_dir = Path(__file__).resolve().parent.parent / "astcheck"
    cmd = [go_bin, "run", ".", "-repo", str(repo_root)]
    for d in scan_dirs:
        cmd.extend(["-dir", d])
    for f_imp in args.forbid_import:
        cmd.extend(["-forbid", f_imp])
    rc, timed_out, out, err = _run_go(cmd, astcheck_dir, args.timeout)
    if timed_out:
        return _emit([_finding("GO_TOOL_TIMEOUT", "check-go-purity", 1, f"Go AST check timed out after {args.timeout}s", "Increase --timeout")], status="FAIL", exit_code=1, as_json=args.json)
    if rc != 0:
        detail = (err or out).strip().splitlines()[-1:] or [f"exited with code {rc}"]
        return _emit([_finding("GO_ASTCHECK_ERROR", "astcheck", 1, f"astcheck failed: {detail[0][:240]}", "Verify Go toolchain and astcheck module")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    try:
        raw_findings = json.loads(out)
    except json.JSONDecodeError as exc:
        return _emit([_finding("GO_ASTCHECK_ERROR", "astcheck", 1, f"Invalid JSON from astcheck: {exc}", "Inspect astcheck output")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    proto_codes = {"GO_PATH_INVALID", "GO_WALK_ERROR"}
    findings = [_finding(str(f["code"]), str(f["file"]), int(f.get("line", 1)), str(f["message"]), str(f.get("fixHint", "")), action="STOP_AND_ASK_HUMAN" if f["code"] == "GO_PATH_INVALID" else "AUTO_FIXABLE") for f in raw_findings]
    if any(f["code"] in proto_codes for f in findings):
        return _emit(findings, status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    return _emit(findings, status="FAIL" if findings else "PASS", exit_code=1 if findings else 0, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
