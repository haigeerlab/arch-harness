"""Thin filesystem probe and exclusive safe-write adapter for `arch-harness init`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from arch_harness.adapters.fs_scan import discover_workspace_units, safe_resolve_within
from arch_harness.core.init_rules import InitProbe
from arch_harness.core.manifest import MANIFEST_REL_PATH, validate_relative_path
from arch_harness.core.report import Finding, make_finding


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


def probe_init_workspace(repo_root: Path, repo_shape: str, unit_roots: tuple[str, ...]) -> InitProbe:
    """Inspect existing files and workspace units without modifying disk."""
    root_resolved = repo_root.resolve()
    manifest_target, manifest_err = is_safe_write_target(root_resolved, MANIFEST_REL_PATH)
    manifest_escaped = manifest_target is None and manifest_err is not None
    manifest_exists = bool(
        manifest_target is not None and (manifest_target.exists() or manifest_target.is_symlink())
    )

    agents_resolved = safe_resolve_within(root_resolved, "AGENTS.md")
    constraints_resolved = safe_resolve_within(root_resolved, "CONSTRAINTS.md")
    agents_exists = bool(agents_resolved is not None and (agents_resolved.exists() or agents_resolved.is_symlink()))
    constraints_exists = bool(
        constraints_resolved is not None and (constraints_resolved.exists() or constraints_resolved.is_symlink())
    )

    discovered: tuple[str, ...] = ()
    if repo_shape == "workspace":
        discovered = discover_workspace_units(root_resolved, unit_roots)

    return InitProbe(
        manifest_exists=manifest_exists,
        manifest_escaped=manifest_escaped,
        agents_exists=agents_exists,
        constraints_exists=constraints_exists,
        discovered_units=discovered,
    )


def write_init_files(
    repo_root: Path,
    files: Sequence[tuple[str, str]],
) -> tuple[list[dict[str, Any]], Finding | None]:
    """Preflight all targets, then exclusively create each file without overwriting."""
    resolved_targets: list[tuple[str, Path, str]] = []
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
        resolved_targets.append((rel_path, target, content))

    written: list[dict[str, Any]] = []
    for rel_path, target, content in resolved_targets:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "x", encoding="utf-8") as handle:
                handle.write(content)
        except FileExistsError:
            return written, make_finding(
                "INIT_TARGET_EXISTS",
                rel_path,
                1,
                f"Refusing to overwrite existing '{rel_path}'",
                f"Inspect '{rel_path}' manually and retry arch-harness init",
            )
        except OSError as exc:
            return written, make_finding(
                "INIT_WRITE_FAILED",
                rel_path,
                1,
                f"Failed to write '{rel_path}': {exc}",
                "Check filesystem permissions and repository state before retrying arch-harness init",
            )
        written.append({"path": rel_path, "status": "created"})
    return written, None
