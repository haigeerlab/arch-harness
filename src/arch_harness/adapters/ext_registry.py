"""Thin adapter for discovering and resolving bundled Layer-3 extensions."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Sequence

from arch_harness.core.ext_rules import (
    EXTENSION_MANIFEST_NAME,
    ExtensionManifest,
    parse_extension_manifest,
)
from arch_harness.core.report import Finding, make_finding


def resolve_extensions_root() -> Path | None:
    """Locate bundled extensions first, falling back to the source repository layout."""
    here = Path(__file__).resolve()
    bundled = here.parent.parent / "_bundled_extensions"
    if bundled.is_dir():
        return bundled
    repo_ext = here.parents[3] / "extensions"
    if repo_ext.is_dir():
        return repo_ext
    return None


def discover_extensions(ext_root: Path) -> tuple[dict[str, tuple[Path, ExtensionManifest]], list[Finding]]:
    """Scan direct subdirectories of ext_root for valid extension.json manifests."""
    discovered: dict[str, tuple[Path, ExtensionManifest]] = {}
    findings: list[Finding] = []
    try:
        root_resolved = ext_root.resolve()
        entries = sorted(root_resolved.iterdir(), key=lambda p: p.name)
    except (OSError, RuntimeError) as exc:
        return {}, [
            make_finding(
                "EXT_MANIFEST_INVALID",
                EXTENSION_MANIFEST_NAME,
                1,
                f"Failed to read extensions root: {exc}",
                "Verify the arch-harness installation contains a readable extensions directory",
            )
        ]

    for child in entries:
        if child.name.startswith(".") or child.name == "__pycache__":
            continue
        try:
            child_resolved = child.resolve(strict=True)
            if not child_resolved.is_relative_to(root_resolved):
                findings.append(
                    make_finding(
                        "EXT_MANIFEST_INVALID",
                        f"{child.name}/{EXTENSION_MANIFEST_NAME}",
                        1,
                        f"Extension directory '{child.name}' escapes extensions root via symlink",
                        f"Remove the escaping symlink '{child.name}' from the extensions directory",
                    )
                )
                continue
            if not child_resolved.is_dir():
                continue
        except (OSError, RuntimeError) as exc:
            findings.append(
                make_finding(
                    "EXT_MANIFEST_INVALID",
                    f"{child.name}/{EXTENSION_MANIFEST_NAME}",
                    1,
                    f"Failed to resolve extension directory '{child.name}': {exc}",
                    f"Remove broken or looping symlink '{child.name}' from the extensions directory",
                )
            )
            continue

        manifest_path = child_resolved / EXTENSION_MANIFEST_NAME
        if not manifest_path.exists() and not manifest_path.is_symlink():
            continue

        rel_manifest = f"{child.name}/{EXTENSION_MANIFEST_NAME}"
        try:
            manifest_resolved = manifest_path.resolve(strict=True)
            if not manifest_resolved.is_relative_to(child_resolved) or not manifest_resolved.is_file():
                findings.append(
                    make_finding(
                        "EXT_MANIFEST_INVALID",
                        rel_manifest,
                        1,
                        f"Extension manifest '{rel_manifest}' escapes extension directory or is not a regular file",
                        f"Replace '{rel_manifest}' with a regular file inside '{child.name}'",
                    )
                )
                continue
            raw_data = json.loads(manifest_resolved.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError) as exc:
            findings.append(
                make_finding(
                    "EXT_MANIFEST_INVALID",
                    rel_manifest,
                    1,
                    f"Failed to parse '{rel_manifest}': {exc}",
                    f"Fix syntax or permissions in '{rel_manifest}' so it is valid UTF-8 JSON",
                )
            )
            continue

        manifest, parse_findings = parse_extension_manifest(raw_data, child.name)
        if parse_findings or manifest is None:
            findings.extend(parse_findings)
            continue

        tool_invalid = False
        for tool in manifest.tools.values():
            entry_candidate = child_resolved / tool.entry
            try:
                entry_resolved = entry_candidate.resolve(strict=True)
                if not entry_resolved.is_relative_to(child_resolved) or not entry_resolved.is_file():
                    findings.append(
                        make_finding(
                            "EXT_MANIFEST_INVALID",
                            rel_manifest,
                            1,
                            f"Tool '{tool.name}' entry '{tool.entry}' is missing or escapes '{child.name}'",
                            f"Ensure '{tool.entry}' exists as a regular file inside '{child.name}'",
                        )
                    )
                    tool_invalid = True
            except (OSError, RuntimeError) as exc:
                findings.append(
                    make_finding(
                        "EXT_MANIFEST_INVALID",
                        rel_manifest,
                        1,
                        f"Failed to resolve tool '{tool.name}' entry '{tool.entry}': {exc}",
                        f"Fix '{tool.entry}' in '{rel_manifest}' so it resolves safely inside '{child.name}'",
                    )
                )
                tool_invalid = True
        if not tool_invalid:
            discovered[manifest.name] = (child_resolved, manifest)

    return discovered, findings


def resolve_runtime_argv(
    runtime: str,
    entry_path: Path,
    tool_args: Sequence[str],
) -> tuple[list[str] | None, str | None]:
    """Build subprocess argv for a declared extension runtime."""
    if runtime == "python":
        return [sys.executable, "-B", str(entry_path), *tool_args], None
    if runtime == "node":
        node_bin = shutil.which("node")
        if node_bin is None:
            return None, "Required runtime 'node' was not found on PATH"
        return [node_bin, str(entry_path), *tool_args], None
    return None, f"Unsupported extension runtime: {runtime!r}"
