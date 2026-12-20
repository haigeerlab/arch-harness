"""Thin git adapter for repository checks, default base resolution, and diff collection."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from arch_harness.adapters.fs_scan import read_manifest_raw
from arch_harness.core.floor_rules import DiffData, parse_unified_diff
from arch_harness.core.manifest import MANIFEST_REL_PATH

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288f1b69d04"


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def check_git_available(repo_root: Path) -> tuple[bool, str | None]:
    """Verify git binary exists and repo_root is inside a valid git work tree."""
    if shutil.which("git") is None:
        return False, "git executable was not found in PATH"
    if not repo_root.is_dir():
        return False, f"Repository path '{repo_root}' does not exist or is not a directory"
    proc = _run_git(repo_root, ["rev-parse", "--is-inside-work-tree"])
    if proc.returncode != 0 or proc.stdout.strip() != "true":
        return False, f"Path '{repo_root}' is not inside a valid git work tree"
    return True, None


def _ref_exists(repo_root: Path, ref: str) -> bool:
    proc = _run_git(repo_root, ["rev-parse", "--verify", "--quiet", ref])
    return proc.returncode == 0


def resolve_default_base(repo_root: Path, explicit_base: str | None) -> tuple[str | None, str | None]:
    """Resolve diff base ref. Explicit invalid ref returns an error string."""
    if explicit_base is not None:
        if explicit_base.strip() == "" or not _ref_exists(repo_root, explicit_base):
            return None, f"Invalid or unknown git base ref: {explicit_base!r}"
        return explicit_base, None

    branch_proc = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    current_branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else ""

    if current_branch and current_branch != "main" and _ref_exists(repo_root, "main"):
        return "main", None
    if _ref_exists(repo_root, "HEAD"):
        return "HEAD", None
    empty_tree_proc = _run_git(repo_root, ["hash-object", "-t", "tree", "/dev/null"])
    if empty_tree_proc.returncode == 0 and empty_tree_proc.stdout.strip():
        return empty_tree_proc.stdout.strip(), None
    return EMPTY_TREE_SHA, None


def _read_manifest_at_ref(repo_root: Path, ref: str) -> tuple[bool, Any]:
    """Read and parse .harness/manifest.json at a git ref. Returns (found, parsed_or_sentinel)."""
    if ref == EMPTY_TREE_SHA:
        return False, None
    proc = _run_git(repo_root, ["show", f"{ref}:{MANIFEST_REL_PATH}"])
    if proc.returncode != 0:
        return False, None
    try:
        return True, json.loads(proc.stdout)
    except json.JSONDecodeError:
        return True, "<invalid-json>"


def collect_git_diff(repo_root: Path, base_ref: str) -> tuple[DiffData, Any, Any, str | None]:
    """Collect unified=0 diff against base_ref plus base/current manifest JSON if touched."""
    proc = _run_git(
        repo_root,
        [
            "-c",
            "core.quotepath=false",
            "diff",
            "--unified=0",
            "--no-color",
            "--find-renames",
            base_ref,
        ],
    )
    if proc.returncode != 0:
        return DiffData(touched_paths=(), added_lines=()), None, None, proc.stderr.strip() or "git diff failed"

    diff_data = parse_unified_diff(proc.stdout)
    base_manifest_raw: Any = None
    curr_manifest_raw: Any = None
    if MANIFEST_REL_PATH in diff_data.touched_paths:
        _, base_manifest_raw = _read_manifest_at_ref(repo_root, base_ref)
        exists, decoded, read_err = read_manifest_raw(repo_root)
        if exists and read_err is None:
            curr_manifest_raw = decoded
        elif exists:
            curr_manifest_raw = "<invalid-json>"
        else:
            curr_manifest_raw = "<deleted>"
    return diff_data, base_manifest_raw, curr_manifest_raw, None
