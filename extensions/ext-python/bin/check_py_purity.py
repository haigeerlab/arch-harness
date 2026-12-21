#!/usr/bin/env python3
"""Thin Layer-3 Python core/ purity checker powered by stdlib ast."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

FORBIDDEN_TOP_IMPORTS = frozenset(
    {"os", "subprocess", "shutil", "socket", "http", "urllib", "sqlite3", "tempfile", "glob"}
)
FORBIDDEN_PATHLIB_NAMES = frozenset({"Path", "PosixPath", "WindowsPath"})
FORBIDDEN_BOUNDARY_PARTS = frozenset({"adapters", "cli"})
FORBIDDEN_CALLS = frozenset({"open", "eval", "exec"})
FORBIDDEN_METHODS = frozenset(
    {"resolve", "read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink", "rmdir", "open"}
)
BROAD_EXCEPT_NAMES = frozenset({"Exception", "BaseException"})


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


def _emit(tool: str, findings: list[dict[str, Any]], *, status: str, exit_code: int, as_json: bool, skipped: int = 0) -> int:
    payload = {
        "schemaVersion": 1,
        "tool": tool,
        "status": status,
        "exitCode": exit_code,
        "findings": findings,
        "summary": {"blocking": sum(1 for f in findings if f["severity"] == "blocking"), "warn": 0, "skipped": skipped},
        "unverified": [],
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[{tool}] status={status} exitCode={exit_code} blocking={payload['summary']['blocking']} skipped={skipped}")
        for f in findings:
            print(f"  [{f['severity'].upper()}][{f['code']}] {f['file']}:{f['line']} - {f['message']}")
    return exit_code


def _is_broad_empty_except(handler: ast.ExceptHandler) -> bool:
    is_broad = handler.type is None or (isinstance(handler.type, ast.Name) and handler.type.id in BROAD_EXCEPT_NAMES)
    if not is_broad or len(handler.body) != 1:
        return False
    stmt = handler.body[0]
    if isinstance(stmt, ast.Pass):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _scan_file(path: Path, rel_path: str, extra_forbidden: frozenset[str]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel_path)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        line = getattr(exc, "lineno", 1) or 1
        return [_finding("PY_SYNTAX_ERROR", rel_path, line, f"Failed to parse Python file: {exc}", "Fix syntax or UTF-8 encoding error")]

    pathlib_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                top = parts[0]
                if top == "pathlib":
                    pathlib_aliases.add(alias.asname or "pathlib")
                elif top in FORBIDDEN_TOP_IMPORTS or alias.name in extra_forbidden or top in extra_forbidden:
                    findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden I/O import '{alias.name}' in core/", "Move I/O logic to adapters/ and pass pure data into core/"))
                elif any(part in FORBIDDEN_BOUNDARY_PARTS for part in parts):
                    findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden boundary import '{alias.name}' in core/", "Keep core/ decoupled from adapters/ and cli/"))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            parts = [p for p in mod.split(".") if p]
            top = parts[0] if parts else ""
            if top == "pathlib":
                for alias in node.names:
                    if alias.name in FORBIDDEN_PATHLIB_NAMES or alias.name == "*":
                        findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden pathlib import '{alias.name}' in core/", "Use PurePosixPath or plain strings inside core/"))
            elif top in FORBIDDEN_TOP_IMPORTS or mod in extra_forbidden or top in extra_forbidden:
                findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden I/O import from '{mod}' in core/", "Move I/O logic to adapters/"))
            elif any(part in FORBIDDEN_BOUNDARY_PARTS for part in parts) or (node.level > 0 and any(a.name in FORBIDDEN_BOUNDARY_PARTS for a in node.names)):
                target = mod or ",".join(a.name for a in node.names)
                findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden boundary import '{target}' in core/", "Keep core/ decoupled from adapters/ and cli/"))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in pathlib_aliases and node.attr in FORBIDDEN_PATHLIB_NAMES:
            findings.append(_finding("PY_CORE_FORBIDDEN_IMPORT", rel_path, node.lineno, f"Forbidden pathlib.{node.attr} usage in core/", "Use PurePosixPath or plain strings inside core/"))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                findings.append(_finding("PY_CORE_IO_CALL", rel_path, node.lineno, f"Forbidden call '{node.func.id}()' in core/", "Move filesystem/dynamic calls out of core/"))
            elif isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_METHODS:
                findings.append(_finding("PY_CORE_IO_CALL", rel_path, node.lineno, f"Forbidden method call '.{node.func.attr}()' in core/", "Move I/O method calls to adapters/"))
        elif isinstance(node, ast.ExceptHandler) and _is_broad_empty_except(node):
            findings.append(_finding("PY_EMPTY_EXCEPT", rel_path, node.lineno, "Empty broad except handler silently swallows errors", "Handle specific exceptions or propagate the error explicitly"))
    return findings


def _resolve_core_dirs(repo_root: Path, requested: list[str]) -> tuple[list[Path], list[dict[str, Any]]]:
    if not requested:
        candidates = sorted(p for p in (*repo_root.glob("src/*/core"), repo_root / "core") if p.exists() or p.is_symlink())
        resolved_dirs: list[Path] = []
        for cand in candidates:
            try:
                resolved = cand.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                return [], [_finding("PY_PATH_INVALID", cand.name, 1, f"Failed to resolve core dir: {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")]
            if not resolved.is_relative_to(repo_root):
                return [], [_finding("PY_PATH_INVALID", cand.name, 1, "Discovered core dir escapes repository root", "Remove escaping symlink", action="STOP_AND_ASK_HUMAN")]
            if resolved.is_dir():
                resolved_dirs.append(resolved)
        return resolved_dirs, []
    resolved_dirs = []
    for raw in requested:
        rel = Path(raw)
        if not raw or "\x00" in raw or raw.startswith("-") or rel.is_absolute() or ".." in rel.parts:
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Invalid --core-dir '{raw}'", "Use a repository-relative path without '..' or leading '-'", action="PLAN_UPDATE")]
        raw_cand = repo_root / rel
        try:
            cand = raw_cand.resolve(strict=raw_cand.is_symlink())
        except (OSError, RuntimeError) as exc:
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Failed to resolve --core-dir '{raw}': {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")]
        if not cand.is_relative_to(repo_root):
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Path '{raw}' escapes repository root", "Keep --core-dir inside the repository", action="STOP_AND_ASK_HUMAN")]
        if not cand.is_dir():
            return [], [_finding("PY_PATH_INVALID", raw, 1, f"Core directory '{raw}' does not exist", "Pass an existing core directory or --deferred", action="PLAN_UPDATE")]
        resolved_dirs.append(cand)
    return resolved_dirs, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Python core/ purity via stdlib ast.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--core-dir", action="append", default=[])
    parser.add_argument("--forbid-import", action="append", default=[])
    parser.add_argument("--deferred", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        repo_root = Path(args.repo).resolve()
    except (OSError, RuntimeError) as exc:
        return _emit("check-py-purity", [_finding("PY_PATH_INVALID", args.repo, 1, f"Failed to resolve repository path: {exc}", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    if not repo_root.is_dir():
        return _emit("check-py-purity", [_finding("PY_PATH_INVALID", args.repo, 1, "Repository path is not a directory", "Pass a valid --repo directory", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    core_dirs, dir_errs = _resolve_core_dirs(repo_root, args.core_dir)
    if dir_errs:
        if args.deferred and args.core_dir and all("does not exist" in f["message"] for f in dir_errs):
            return _emit("check-py-purity", [], status="SKIPPED", exit_code=77, as_json=args.json, skipped=1)
        return _emit("check-py-purity", dir_errs, status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
    if not core_dirs:
        if args.deferred:
            return _emit("check-py-purity", [], status="SKIPPED", exit_code=77, as_json=args.json, skipped=1)
        return _emit("check-py-purity", [_finding("PY_PATH_INVALID", ".", 1, "No Python core/ directory found (checked src/*/core and core)", "Pass --core-dir <rel> or --deferred", action="PLAN_UPDATE")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)

    extra_forbidden = frozenset(m.strip() for m in args.forbid_import if m.strip())
    findings: list[dict[str, Any]] = []
    for core_dir in core_dirs:
        for py_file in sorted(core_dir.rglob("*.py")):
            try:
                resolved_file = py_file.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                return _emit("check-py-purity", [_finding("PY_PATH_INVALID", py_file.name, 1, f"Failed to resolve Python file symlink: {exc}", "Fix broken or looping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
            if not resolved_file.is_relative_to(repo_root):
                return _emit("check-py-purity", [_finding("PY_PATH_INVALID", py_file.name, 1, "Symlinked Python file escapes repository root", "Remove escaping symlink", action="STOP_AND_ASK_HUMAN")], status="PROTOCOL_ERROR", exit_code=2, as_json=args.json)
            if not resolved_file.is_file():
                continue
            findings.extend(_scan_file(resolved_file, resolved_file.relative_to(repo_root).as_posix(), extra_forbidden))
    return _emit("check-py-purity", findings, status="FAIL" if findings else "PASS", exit_code=1 if findings else 0, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
