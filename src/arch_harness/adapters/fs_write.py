"""Thin filesystem probe and exclusive safe-write adapter for `arch-harness init`."""

from __future__ import annotations

import errno
import json
import os
import re
from pathlib import Path
from typing import Any, Sequence

from arch_harness.adapters.fs_scan import discover_workspace_units
from arch_harness.core.init_rules import CAPABILITY_MAP_REL_PATH, InitProbe
from arch_harness.core.manifest import MANIFEST_REL_PATH, validate_relative_path
from arch_harness.core.report import Finding, make_finding

_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
_FILE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
_TOML_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_TOML_NAME_RE = re.compile(r"""^\s*name\s*=\s*(?P<q>["'])(?P<val>[^"']+)(?P=q)\s*(?:#.*)?$""")
_GO_MODULE_RE = re.compile(r"""^\s*module\s+(?:"(?P<quoted>[^"]*)"|(?P<bare>[^\s"]+))(?:\s*//.*)?$""")
_GO_MAJOR_VER_RE = re.compile(r"^v\d+$")


def is_safe_write_target(repo_root: Path, rel_path: str) -> tuple[Path | None, str | None]:
    """Validate that rel_path stays strictly inside repo_root with no symlink segments."""
    clean_rel, err = validate_relative_path(rel_path, allow_dot=False)
    if err is not None or clean_rel is None:
        return None, f"Invalid relative target path {rel_path!r}: {err}"
    try:
        root_resolved = repo_root.resolve()
    except (OSError, RuntimeError) as exc:
        return None, f"Failed to resolve repository root: {exc}"

    parts = clean_rel.split("/")
    current = root_resolved
    deepest_existing: Path = root_resolved
    for part in parts:
        current = current / part
        try:
            if current.is_symlink():
                return None, f"Refusing to traverse symlink segment at '{current.relative_to(root_resolved)}'"
            if current.exists():
                deepest_existing = current
        except (OSError, RuntimeError) as exc:
            return None, f"Failed to inspect target path '{clean_rel}': {exc}"

    try:
        deepest_resolved = deepest_existing.resolve()
        deepest_resolved.relative_to(root_resolved)
        target_resolved = (root_resolved / clean_rel).resolve()
        target_resolved.relative_to(root_resolved)
    except (OSError, RuntimeError, ValueError) as exc:
        return None, f"Target path '{clean_rel}' escapes repository root: {exc}"
    return target_resolved, None


def _detect_project_name(root_resolved: Path) -> str | None:
    """Safely detect project name from package.json, pyproject.toml [project], or go.mod."""
    pkg_target, _ = is_safe_write_target(root_resolved, "package.json")
    if pkg_target is not None and pkg_target.is_file():
        try:
            data = json.loads(pkg_target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                raw_name = data.get("name")
                if isinstance(raw_name, str) and raw_name.strip():
                    return raw_name.strip()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            pass

    py_target, _ = is_safe_write_target(root_resolved, "pyproject.toml")
    if py_target is not None and py_target.is_file():
        try:
            text = py_target.read_text(encoding="utf-8")
            in_project = False
            for line in text.splitlines():
                stripped = line.lstrip()
                if stripped.startswith("["):
                    sec_match = _TOML_SECTION_RE.match(line)
                    in_project = bool(sec_match and sec_match.group(1).strip() == "project")
                    continue
                if in_project:
                    name_match = _TOML_NAME_RE.match(line)
                    if name_match and name_match.group("val").strip():
                        return name_match.group("val").strip()
        except (OSError, UnicodeDecodeError, ValueError):
            pass

    go_target, _ = is_safe_write_target(root_resolved, "go.mod")
    if go_target is not None and go_target.is_file():
        try:
            text = go_target.read_text(encoding="utf-8")
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("//"):
                    continue
                mod_match = _GO_MODULE_RE.match(line)
                if mod_match:
                    mod_path = (mod_match.group("quoted") or mod_match.group("bare") or "").strip()
                    parts = [part for part in mod_path.split("/") if part]
                    if len(parts) >= 2 and _GO_MAJOR_VER_RE.match(parts[-1]):
                        candidate = parts[-2]
                    elif parts:
                        candidate = parts[-1]
                    else:
                        candidate = ""
                    if candidate:
                        return candidate
                    break
        except (OSError, UnicodeDecodeError, ValueError):
            pass
    return None


def probe_init_workspace(repo_root: Path, repo_shape: str, unit_roots: tuple[str, ...]) -> InitProbe:
    """Inspect existing files and workspace units without modifying disk."""
    root_resolved = repo_root.resolve()
    manifest_target, manifest_err = is_safe_write_target(root_resolved, MANIFEST_REL_PATH)
    manifest_escaped = manifest_target is None and manifest_err is not None
    manifest_exists = bool(
        manifest_target is not None and (manifest_target.exists() or manifest_target.is_symlink())
    )

    agents_target, _ = is_safe_write_target(root_resolved, "AGENTS.md")
    constraints_target, _ = is_safe_write_target(root_resolved, "CONSTRAINTS.md")
    cap_map_target, _ = is_safe_write_target(root_resolved, CAPABILITY_MAP_REL_PATH)
    agents_exists = bool(agents_target is not None and (agents_target.exists() or agents_target.is_symlink()))
    constraints_exists = bool(
        constraints_target is not None and (constraints_target.exists() or constraints_target.is_symlink())
    )
    cap_map_exists = bool(cap_map_target is not None and (cap_map_target.exists() or cap_map_target.is_symlink()))

    discovered: tuple[str, ...] = ()
    detected_project_name: str | None = None
    if repo_shape == "workspace":
        discovered = discover_workspace_units(root_resolved, unit_roots)
    elif repo_shape == "single":
        detected_project_name = _detect_project_name(root_resolved)

    return InitProbe(
        manifest_exists=manifest_exists,
        manifest_escaped=manifest_escaped,
        agents_exists=agents_exists,
        constraints_exists=constraints_exists,
        discovered_units=discovered,
        detected_project_name=detected_project_name,
        capability_map_exists=cap_map_exists,
    )


def validate_init_targets(
    repo_root: Path,
    files: Sequence[tuple[str, str]],
) -> tuple[list[tuple[str, str]], Finding | None]:
    """Validate all target paths stay inside repo_root with no symlink segments or conflicts."""
    validated: list[tuple[str, str]] = []
    for rel_path, content in files:
        target, err = is_safe_write_target(repo_root, rel_path)
        if target is None:
            return [], make_finding(
                "INIT_WRITE_FAILED",
                rel_path,
                1,
                err or f"Unsafe target path '{rel_path}'",
                "Remove escaping symlinks or invalid path segments before running arch-harness init",
            )
        if target.exists() or target.is_symlink():
            return [], make_finding(
                "INIT_TARGET_EXISTS",
                rel_path,
                1,
                f"Refusing to overwrite existing '{rel_path}'",
                f"Inspect '{rel_path}' manually or omit conflicting files",
            )
        validated.append((rel_path, content))
    return validated, None


def _write_exclusive_under_root_fd(root_fd: int, rel_path: str, content: str) -> None:
    """Create parent dirs and file exclusively using dir_fd + O_NOFOLLOW to bind to root_fd."""
    parts = rel_path.split("/")
    cur_fd = os.dup(root_fd)
    try:
        for segment in parts[:-1]:
            try:
                os.mkdir(segment, mode=0o755, dir_fd=cur_fd)
            except FileExistsError:
                pass
            next_fd = os.open(segment, _DIR_FLAGS, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = next_fd
        file_fd = os.open(parts[-1], _FILE_FLAGS, mode=0o644, dir_fd=cur_fd)
        try:
            with os.fdopen(file_fd, "w", encoding="utf-8") as handle:
                file_fd = -1
                handle.write(content)
        finally:
            if file_fd != -1:
                os.close(file_fd)
    finally:
        os.close(cur_fd)


def write_init_files(
    repo_root: Path,
    files: Sequence[tuple[str, str]],
) -> tuple[list[dict[str, Any]], Finding | None]:
    """Preflight all targets, then exclusively create each file anchored to a root directory fd."""
    validated, err_finding = validate_init_targets(repo_root, files)
    if err_finding is not None:
        return [], err_finding

    try:
        root_resolved = repo_root.resolve()
        root_fd = os.open(root_resolved, _DIR_FLAGS)
    except (OSError, RuntimeError) as exc:
        return [], make_finding(
            "INIT_WRITE_FAILED",
            ".",
            1,
            f"Failed to lock repository root directory: {exc}",
            "Verify repository directory permissions and ensure it is not a symlink loop",
        )

    written: list[dict[str, Any]] = []
    try:
        for rel_path, content in validated:
            try:
                _write_exclusive_under_root_fd(root_fd, rel_path, content)
            except OSError as exc:
                if exc.errno == errno.EEXIST:
                    return written, make_finding(
                        "INIT_TARGET_EXISTS",
                        rel_path,
                        1,
                        f"Refusing to overwrite existing '{rel_path}'",
                        f"Inspect '{rel_path}' manually and retry arch-harness init",
                    )
                return written, make_finding(
                    "INIT_WRITE_FAILED",
                    rel_path,
                    1,
                    f"Failed to write '{rel_path}': {exc}",
                    "Ensure no symlink segments or permission errors exist and retry arch-harness init",
                )
            written.append({"path": rel_path, "status": "created"})
    finally:
        os.close(root_fd)
    return written, None
