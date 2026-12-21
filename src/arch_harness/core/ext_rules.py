"""Pure Layer-3 extension manifest validation rules (zero I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from arch_harness.core.manifest import validate_relative_path
from arch_harness.core.report import Finding, make_finding

EXTENSION_MANIFEST_NAME = "extension.json"
SUPPORTED_EXT_RUNTIMES = frozenset({"python", "node"})
_ROOT_KEYS = frozenset({"schemaVersion", "name", "description", "tools"})
_TOOL_KEYS = frozenset({"runtime", "entry", "description"})


@dataclass(frozen=True)
class ExtensionToolSpec:
    name: str
    runtime: str
    entry: str
    description: str = ""


@dataclass(frozen=True)
class ExtensionManifest:
    schema_version: int
    name: str
    description: str
    tools: dict[str, ExtensionToolSpec]


def _err(file: str, message: str, fix_hint: str) -> Finding:
    return make_finding("EXT_MANIFEST_INVALID", file, 1, message, fix_hint)


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def parse_extension_manifest(raw: Any, ext_dir_name: str) -> tuple[ExtensionManifest | None, list[Finding]]:
    """Validate an extension.json payload using strict Fail-Closed rules."""
    manifest_file = f"{ext_dir_name}/{EXTENSION_MANIFEST_NAME}"
    findings: list[Finding] = []
    if not isinstance(raw, dict):
        return None, [
            _err(
                manifest_file,
                "Extension manifest root must be a JSON object",
                f"Rewrite {manifest_file} as a valid schemaVersion 1 JSON object",
            )
        ]

    for key in sorted(raw.keys()):
        if key not in _ROOT_KEYS:
            findings.append(
                _err(
                    manifest_file,
                    f"Unknown key '{key}' in {manifest_file}",
                    f"Remove unsupported key '{key}' from {manifest_file}",
                )
            )

    for req in ("schemaVersion", "name", "description", "tools"):
        if req not in raw:
            findings.append(
                _err(
                    manifest_file,
                    f"Missing required field '{req}' in {manifest_file}",
                    f"Add required field '{req}' to {manifest_file}",
                )
            )

    schema_version: int | None = None
    if "schemaVersion" in raw:
        raw_sv = raw["schemaVersion"]
        if type(raw_sv) is not int or raw_sv != 1:
            findings.append(
                _err(
                    manifest_file,
                    f"Field 'schemaVersion' must be integer 1, got {raw_sv!r}",
                    f"Set 'schemaVersion' to 1 in {manifest_file}",
                )
            )
        else:
            schema_version = raw_sv

    name: str | None = None
    if "name" in raw:
        raw_name = raw["name"]
        if not _is_non_empty_str(raw_name):
            findings.append(
                _err(
                    manifest_file,
                    "Field 'name' must be a non-empty string",
                    f"Set 'name' to '{ext_dir_name}' in {manifest_file}",
                )
            )
        elif raw_name != ext_dir_name:
            findings.append(
                _err(
                    manifest_file,
                    f"Field 'name' ({raw_name!r}) must match extension directory name ({ext_dir_name!r})",
                    f"Rename 'name' in {manifest_file} to '{ext_dir_name}'",
                )
            )
        else:
            name = raw_name

    description: str | None = None
    if "description" in raw:
        raw_desc = raw["description"]
        if not _is_non_empty_str(raw_desc):
            findings.append(
                _err(
                    manifest_file,
                    "Field 'description' must be a non-empty string",
                    f"Provide a concise summary in 'description' inside {manifest_file}",
                )
            )
        else:
            description = raw_desc

    tools: dict[str, ExtensionToolSpec] = {}
    if "tools" in raw:
        raw_tools = raw["tools"]
        if not isinstance(raw_tools, dict) or not raw_tools:
            findings.append(
                _err(
                    manifest_file,
                    "Field 'tools' must be a non-empty JSON object",
                    f"Declare at least one tool entry under 'tools' in {manifest_file}",
                )
            )
        else:
            for tool_name, item in raw_tools.items():
                ctx = f"tools.{tool_name}"
                if not _is_non_empty_str(tool_name):
                    findings.append(
                        _err(
                            manifest_file,
                            "Tool name in 'tools' must be a non-empty string",
                            f"Use a non-empty identifier for each key under 'tools' in {manifest_file}",
                        )
                    )
                    continue
                if not isinstance(item, dict):
                    findings.append(
                        _err(
                            manifest_file,
                            f"'{ctx}' must be a JSON object",
                            f"Define '{ctx}' with 'runtime', 'entry', and optional 'description'",
                        )
                    )
                    continue
                for key in sorted(item.keys()):
                    if key not in _TOOL_KEYS:
                        findings.append(
                            _err(
                                manifest_file,
                                f"Unknown key '{key}' in '{ctx}'",
                                f"Remove unsupported key '{key}' from '{ctx}' in {manifest_file}",
                            )
                        )
                runtime: str | None = None
                if "runtime" not in item:
                    findings.append(
                        _err(
                            manifest_file,
                            f"Missing required field '{ctx}.runtime'",
                            f"Set '{ctx}.runtime' to one of: {', '.join(sorted(SUPPORTED_EXT_RUNTIMES))}",
                        )
                    )
                elif not isinstance(item["runtime"], str) or item["runtime"] not in SUPPORTED_EXT_RUNTIMES:
                    findings.append(
                        _err(
                            manifest_file,
                            f"Unsupported '{ctx}.runtime': {item['runtime']!r}",
                            f"Set '{ctx}.runtime' to one of: {', '.join(sorted(SUPPORTED_EXT_RUNTIMES))}",
                        )
                    )
                else:
                    runtime = item["runtime"]

                entry: str | None = None
                if "entry" not in item:
                    findings.append(
                        _err(
                            manifest_file,
                            f"Missing required field '{ctx}.entry'",
                            f"Set '{ctx}.entry' to a relative file path inside {ext_dir_name}",
                        )
                    )
                else:
                    clean_entry, perr = validate_relative_path(item["entry"], allow_dot=False)
                    if perr is not None or clean_entry is None:
                        findings.append(
                            _err(
                                manifest_file,
                                f"Invalid '{ctx}.entry': {perr}",
                                f"Use a normalized relative path inside {ext_dir_name} for '{ctx}.entry'",
                            )
                        )
                    else:
                        entry = clean_entry

                tool_desc = ""
                if "description" in item:
                    if not isinstance(item["description"], str):
                        findings.append(
                            _err(
                                manifest_file,
                                f"'{ctx}.description' must be a string",
                                f"Set '{ctx}.description' to a short text description",
                            )
                        )
                    else:
                        tool_desc = item["description"]

                if runtime is not None and entry is not None:
                    tools[tool_name] = ExtensionToolSpec(
                        name=tool_name,
                        runtime=runtime,
                        entry=entry,
                        description=tool_desc,
                    )

    if findings or schema_version is None or name is None or description is None:
        return None, findings
    return ExtensionManifest(schema_version=schema_version, name=name, description=description, tools=tools), []
