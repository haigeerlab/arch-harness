"""Thin read-only filesystem adapter with symlink escape prevention."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from arch_harness.core.manifest import MANIFEST_REL_PATH, Manifest
from arch_harness.core.structure_rules import (
    ExemptionTargetState,
    StructureSnapshot,
    count_effective_lines,
    extract_markdown_links,
)
from arch_harness.core.test_plan_rules import (
    TEST_PLAN_REL_PATH,
    EvidenceFileState,
    collect_referenced_evidence_paths,
)

EXCLUDED_UNIT_DIRS = frozenset(
    {
        "node_modules",
        "dist",
        "build",
        "target",
        "vendor",
        "__pycache__",
        ".git",
        ".venv",
        "venv",
        "coverage",
        ".turbo",
        ".next",
        ".nuxt",
        ".cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)


def safe_resolve_within(repo_root: Path, rel_path: str) -> Path | None:
    """Resolve rel_path against repo_root and return None if it escapes via traversal or symlink."""
    if not rel_path or rel_path.startswith("/") or "\x00" in rel_path:
        return None
    try:
        root_resolved = repo_root.resolve()
        candidate = (root_resolved / rel_path).resolve()
    except (OSError, RuntimeError):
        return None
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def read_text_if_exists(repo_root: Path, rel_path: str) -> str | None:
    """Read UTF-8 text file safely inside repo_root; return None if missing or outside root."""
    target = safe_resolve_within(repo_root, rel_path)
    if target is None or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")


def read_manifest_raw(repo_root: Path) -> tuple[bool, Any, str | None]:
    """Read and decode .harness/manifest.json. Returns (exists, data, error_message)."""
    manifest_path = safe_resolve_within(repo_root, MANIFEST_REL_PATH)
    if manifest_path is None:
        return True, None, f"{MANIFEST_REL_PATH} escapes repository root via symlink"
    if not manifest_path.is_file():
        return False, None, None
    try:
        raw_text = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return True, None, f"Failed to read {MANIFEST_REL_PATH}: {exc}"
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return True, None, f"Invalid JSON in {MANIFEST_REL_PATH}: {exc}"
    return True, data, None


def discover_workspace_units(repo_root: Path, unit_roots: tuple[str, ...]) -> tuple[str, ...]:
    root_resolved = repo_root.resolve()
    discovered: set[str] = set()
    for unit_root in unit_roots:
        if unit_root == ".":
            discovered.add(".")
            continue
        prefix = unit_root[:-2]
        base_dir = safe_resolve_within(root_resolved, prefix)
        if base_dir is None or not base_dir.is_dir():
            continue
        try:
            entries = sorted(base_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name in EXCLUDED_UNIT_DIRS:
                continue
            rel_entry = f"{prefix}/{name}"
            resolved = safe_resolve_within(root_resolved, rel_entry)
            if resolved is None or not resolved.is_dir():
                continue
            discovered.add(rel_entry)
    return tuple(sorted(discovered))


def _check_broken_links(repo_root: Path, agents_text: str | None) -> tuple[tuple[int, str], ...]:
    if agents_text is None:
        return ()
    broken: list[tuple[int, str]] = []
    for line_no, target in extract_markdown_links(agents_text):
        resolved = safe_resolve_within(repo_root, target)
        if resolved is None or not resolved.exists():
            broken.append((line_no, target))
    return tuple(broken)


def scan_structure(repo_root: Path, manifest: Manifest) -> StructureSnapshot:
    """Gather read-only filesystem snapshot required by core.structure_rules."""
    root_resolved = repo_root.resolve()
    agents_text = read_text_if_exists(root_resolved, "AGENTS.md")
    constraints_text = read_text_if_exists(root_resolved, "CONSTRAINTS.md")
    capability_map_text = read_text_if_exists(root_resolved, "spec/CAPABILITY-MAP.md")
    broken_links = _check_broken_links(root_resolved, agents_text)

    if manifest.repo_shape == "single":
        discovered_units: tuple[str, ...] = ()
    else:
        discovered_units = discover_workspace_units(root_resolved, manifest.unit_roots)

    existing_unit_paths: set[str] = set()
    for unit in manifest.units:
        resolved = safe_resolve_within(root_resolved, unit.path)
        if resolved is not None and resolved.is_dir():
            existing_unit_paths.add(unit.path)

    exemption_targets: dict[str, ExemptionTargetState] = {}
    for ex in manifest.exemptions:
        if ex.rule != "max-lines":
            continue
        resolved = safe_resolve_within(root_resolved, ex.path)
        if resolved is None:
            exemption_targets[ex.id] = ExemptionTargetState(
                exemption_id=ex.id,
                exists=False,
                effective_lines=None,
                escaped=True,
            )
            continue
        if not resolved.is_file():
            exemption_targets[ex.id] = ExemptionTargetState(
                exemption_id=ex.id,
                exists=False,
                effective_lines=None,
                escaped=False,
            )
            continue
        content = resolved.read_text(encoding="utf-8", errors="replace")
        exemption_targets[ex.id] = ExemptionTargetState(
            exemption_id=ex.id,
            exists=True,
            effective_lines=count_effective_lines(content),
            escaped=False,
        )

    return StructureSnapshot(
        agents_text=agents_text,
        constraints_text=constraints_text,
        capability_map_text=capability_map_text,
        broken_links=broken_links,
        discovered_units=discovered_units,
        existing_unit_paths=frozenset(existing_unit_paths),
        exemption_targets=exemption_targets,
    )


def scan_test_plan(
    repo_root: Path,
    *,
    verify_evidence: bool = False,
) -> tuple[str | None, dict[str, EvidenceFileState]]:
    """Read `docs/TEST-PLAN.md` safely and optionally verify referenced evidence files on disk."""
    root_resolved = repo_root.resolve()
    plan_text = read_text_if_exists(root_resolved, TEST_PLAN_REL_PATH)
    if plan_text is None or not verify_evidence:
        return plan_text, {}

    states: dict[str, EvidenceFileState] = {}
    for rel_path in collect_referenced_evidence_paths(plan_text):
        resolved = safe_resolve_within(root_resolved, rel_path)
        if resolved is None:
            states[rel_path] = EvidenceFileState(path=rel_path, exists=False, size_bytes=0, escaped=True)
            continue
        if not resolved.is_file():
            states[rel_path] = EvidenceFileState(path=rel_path, exists=False, size_bytes=0, escaped=False)
            continue
        try:
            size_bytes = resolved.stat().st_size
        except OSError:
            size_bytes = 0
        states[rel_path] = EvidenceFileState(path=rel_path, exists=True, size_bytes=size_bytes, escaped=False)
    return plan_text, states
