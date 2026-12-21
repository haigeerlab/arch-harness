"""Pure initialization rules for `arch-harness init` (zero I/O)."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from typing import Any

from arch_harness.core.manifest import (
    MANIFEST_REL_PATH,
    SUPPORTED_BLUEPRINTS,
    SUPPORTED_LANGUAGES,
    SUPPORTED_REPO_SHAPES,
    parse_manifest,
    unit_matches_root,
    validate_relative_path,
    validate_unit_root,
)
from arch_harness.core.report import Report, build_report, make_finding

DEFAULT_WORKSPACE_UNIT_ROOTS: tuple[str, ...] = ("packages/*", "apps/*")
SUPPORTED_INIT_PROFILES = frozenset({"lite", "standard", "strict"})
STRICT_DEFAULT_DEFERRED_GATES: tuple[str, ...] = ("lint", "test", "security")
CAPABILITY_MAP_REL_PATH = "spec/CAPABILITY-MAP.md"

DEFAULT_CAPABILITY_BY_LANG: dict[str, str] = {
    "py": "python-cli",
    "ts": "pure-ts",
    "js": "pure-js",
    "php": "php-service",
    "rs": "rust-core",
    "cs": "dotnet-app",
    "gd": "godot-game",
    "go": "go-core",
}

_SHELL_META_CHARS = frozenset("|&;><$`*?()~\n")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class InitRequest:
    repo_name: str
    repo_shape: str
    blueprint: str
    languages: tuple[str, ...]
    unit_roots: tuple[str, ...]
    explicit_units: tuple[str, ...]
    capabilities: tuple[str, ...]
    rule_key: str | None
    gate_specs: tuple[str, ...]
    deferred_gate_specs: tuple[str, ...]
    with_docs: bool
    dry_run: bool
    profile: str = "standard"


@dataclass(frozen=True)
class InitProbe:
    manifest_exists: bool
    manifest_escaped: bool
    agents_exists: bool
    constraints_exists: bool
    discovered_units: tuple[str, ...]
    detected_project_name: str | None = None
    capability_map_exists: bool = False


@dataclass(frozen=True)
class InitPlan:
    manifest_json_text: str
    files_to_write: tuple[tuple[str, str], ...]
    planned_files: tuple[dict[str, Any], ...]


def normalize_rule_key(raw: str) -> str:
    """Normalize a repository or unit name into a safe kebab-case identifier."""
    lowered = raw.strip().lower()
    slug = _NON_ALNUM_RE.sub("-", lowered).strip("-")
    return slug or "root"


def _extract_project_slug(raw_name: str) -> str:
    """Extract package slug (stripping optional @scope/) and normalize to kebab-case."""
    cleaned = raw_name.strip()
    if cleaned.startswith("@") and "/" in cleaned:
        cleaned = cleaned.rsplit("/", 1)[-1]
    return normalize_rule_key(cleaned)


def parse_gate_flag(raw: str) -> tuple[tuple[str, str | list[str]] | None, str | None]:
    """Parse NAME=COMMAND into (name, argv_list_or_shell_string)."""
    if "=" not in raw:
        return None, f"Invalid --gate value {raw!r}: expected NAME=COMMAND"
    name_raw, cmd_raw = raw.split("=", 1)
    name = name_raw.strip()
    cmd_str = cmd_raw.strip()
    if not name:
        return None, f"Invalid --gate value {raw!r}: gate name must not be empty"
    if not cmd_str:
        return None, f"Invalid --gate value {raw!r}: command must not be empty"
    try:
        tokens = shlex.split(cmd_str)
    except ValueError as exc:
        return None, f"Invalid --gate command {raw!r}: {exc}"
    if not tokens:
        return None, f"Invalid --gate value {raw!r}: command must not be empty"
    if any(ch in _SHELL_META_CHARS for ch in cmd_str):
        return (name, cmd_str), None
    return (name, tokens), None


def parse_deferred_gate_flag(raw: str) -> tuple[tuple[str, str | None] | None, str | None]:
    """Parse NAME or NAME=MODULE_ID for deferred gates."""
    if "=" in raw:
        name_raw, mod_raw = raw.split("=", 1)
        name = name_raw.strip()
        mod_id = mod_raw.strip()
        if not name:
            return None, f"Invalid --deferred-gate value {raw!r}: gate name must not be empty"
        if not mod_id:
            return None, f"Invalid --deferred-gate value {raw!r}: module id must not be empty"
        return (name, mod_id), None
    name = raw.strip()
    if not name:
        return None, f"Invalid --deferred-gate value {raw!r}: gate name must not be empty"
    return (name, None), None


def _protocol_error(code: str, file: str, message: str, fix_hint: str) -> Report:
    return build_report(
        "init",
        [make_finding(code, file, 1, message, fix_hint)],
        status="PROTOCOL_ERROR",
        exit_code=2,
    )


def _assign_unit_rule_keys(unit_paths: list[str], explicit_rule_key: str | None) -> list[str]:
    if len(unit_paths) == 1 and explicit_rule_key is not None:
        return [explicit_rule_key.strip()]
    base_keys: list[str] = []
    for path in unit_paths:
        segment = path.rsplit("/", 1)[-1]
        base_keys.append(normalize_rule_key(segment))
    counts: dict[str, int] = {}
    for key in base_keys:
        counts[key] = counts.get(key, 0) + 1
    used: set[str] = set()
    assigned: list[str] = []
    for path, base_key in zip(unit_paths, base_keys):
        candidate = base_key if counts[base_key] == 1 else normalize_rule_key(path)
        if candidate in used:
            suffix = 2
            while f"{candidate}-{suffix}" in used:
                suffix += 1
            candidate = f"{candidate}-{suffix}"
        used.add(candidate)
        assigned.append(candidate)
    return assigned


def _default_agents_md(repo_name: str) -> str:
    return "\n".join(
        [
            f"# AGENTS.md — `{repo_name}`",
            "",
            "- Governance contract: [CONSTRAINTS.md](./CONSTRAINTS.md)",
            f"- Harness manifest: [{MANIFEST_REL_PATH}](./{MANIFEST_REL_PATH})",
            "",
            "## Harness Commands",
            "",
            "- `arch-harness doctor --json`",
            "- `arch-harness structure --json`",
            "- `arch-harness floor --json`",
            "- `arch-harness gate --json`",
            "- `arch-harness check --json`",
            "- `arch-harness evolve --json`",
            "",
        ]
    )


def _default_constraints_md(repo_name: str) -> str:
    return "\n".join(
        [
            f"# CONSTRAINTS.md — `{repo_name}`",
            "",
            "> Tier-A protected contract. Budget: `<= 40` lines, `<= 15` rules.",
            "",
            "- F01 Keep changes scoped to the approved task and avoid weakening existing checks.",
            "- F02 Never commit secrets, credentials, local paths, or unredacted sensitive data.",
            "",
        ]
    )


def _default_capability_map_md(repo_name: str) -> str:
    return "\n".join(
        [
            f"# CAPABILITY-MAP — `{repo_name}`",
            "",
            "## Goal",
            "",
            f"Core capabilities and delivery milestones for `{repo_name}`.",
            "",
            "| Module id | Responsibility | Depends on | Milestone | Status |",
            "| --- | --- | --- | --- | --- |",
            "| core-slice | Core vertical slice | — | M1 | PENDING |",
            "",
            "Build order: core-slice",
            "",
        ]
    )


def build_init_plan(req: InitRequest, probe: InitProbe) -> tuple[InitPlan | None, Report | None]:
    """Validate init options, self-check the generated Schema v1 manifest, and plan file writes."""
    if req.profile not in SUPPORTED_INIT_PROFILES:
        return None, _protocol_error(
            "PROTO_MANIFEST_INVALID",
            MANIFEST_REL_PATH,
            f"Unsupported --profile value: {req.profile!r}",
            "Use --profile lite, standard, or strict",
        )
    if req.repo_shape not in SUPPORTED_REPO_SHAPES:
        return None, _protocol_error(
            "PROTO_MANIFEST_INVALID",
            MANIFEST_REL_PATH,
            f"Unsupported --shape value: {req.repo_shape!r}",
            "Use --shape single or --shape workspace",
        )
    if req.blueprint not in SUPPORTED_BLUEPRINTS:
        return None, _protocol_error(
            "PROTO_BLUEPRINT_UNKNOWN",
            MANIFEST_REL_PATH,
            f"Unsupported --blueprint value: {req.blueprint!r}",
            f"Use one of: {', '.join(sorted(SUPPORTED_BLUEPRINTS))}",
        )
    if not req.languages:
        return None, _protocol_error(
            "PROTO_MANIFEST_INVALID",
            MANIFEST_REL_PATH,
            "At least one language is required in --languages",
            f"Specify --languages using: {', '.join(sorted(SUPPORTED_LANGUAGES))}",
        )
    languages: list[str] = []
    for lang in req.languages:
        cleaned = lang.strip()
        if cleaned not in SUPPORTED_LANGUAGES:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"Unsupported language {cleaned!r}",
                f"Use built-in languages: {', '.join(sorted(SUPPORTED_LANGUAGES))}",
            )
        if cleaned not in languages:
            languages.append(cleaned)

    if req.capabilities:
        capabilities = [cap.strip() for cap in req.capabilities if cap.strip()]
        if not capabilities:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                "All provided --capability values are empty",
                "Pass non-empty capability identifiers to --capability",
            )
    else:
        capabilities = [DEFAULT_CAPABILITY_BY_LANG[languages[0]]]

    if req.repo_shape == "single":
        if req.unit_roots and req.unit_roots != (".",):
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"repoShape 'single' only allows unitRoots ['.'], got {list(req.unit_roots)!r}",
                "Omit --unit-roots or pass --unit-roots . for single repositories",
            )
        if req.explicit_units and req.explicit_units != (".",):
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"repoShape 'single' only allows unit '.', got {list(req.explicit_units)!r}",
                "Omit --unit or switch to --shape workspace",
            )
        unit_roots = ["."]
        unit_paths = ["."]
        if req.rule_key is not None and req.rule_key.strip():
            derived_key = req.rule_key.strip()
        elif probe.detected_project_name is not None and probe.detected_project_name.strip():
            derived_key = _extract_project_slug(probe.detected_project_name)
        else:
            derived_key = normalize_rule_key(req.repo_name)
        rule_keys = [derived_key]
    else:
        raw_roots = req.unit_roots if req.unit_roots else DEFAULT_WORKSPACE_UNIT_ROOTS
        unit_roots = []
        for raw_root in raw_roots:
            clean_root, rerr = validate_unit_root(raw_root)
            if rerr is not None or clean_root is None:
                return None, _protocol_error(
                    "PROTO_MANIFEST_INVALID",
                    MANIFEST_REL_PATH,
                    f"Invalid --unit-roots entry {raw_root!r}: {rerr}",
                    "Use '.' or safe '<dir>/*' POSIX patterns for --unit-roots",
                )
            if clean_root not in unit_roots:
                unit_roots.append(clean_root)

        if req.explicit_units:
            unit_paths = []
            for raw_unit in req.explicit_units:
                clean_unit, perr = validate_relative_path(raw_unit, allow_dot=True)
                if perr is not None or clean_unit is None:
                    return None, _protocol_error(
                        "PROTO_MANIFEST_INVALID",
                        MANIFEST_REL_PATH,
                        f"Invalid --unit path {raw_unit!r}: {perr}",
                        "Pass normalized repository-relative paths to --unit",
                    )
                if not any(unit_matches_root(clean_unit, root) for root in unit_roots):
                    return None, _protocol_error(
                        "PROTO_MANIFEST_INVALID",
                        MANIFEST_REL_PATH,
                        f"Unit path {clean_unit!r} does not match declared unitRoots {unit_roots!r}",
                        "Adjust --unit or --unit-roots so each unit matches a declared root",
                    )
                if clean_unit not in unit_paths:
                    unit_paths.append(clean_unit)
        else:
            unit_paths = list(probe.discovered_units)

        if not unit_paths:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"No workspace units found under {unit_roots!r}",
                "Create unit directories, pass --unit explicitly, or use --shape single",
            )
        if req.rule_key is not None and len(unit_paths) != 1:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                "--rule-key can only be used when initializing a single unit",
                "Remove --rule-key for multi-unit workspaces so unique ruleKeys are generated automatically",
            )
        if req.rule_key is not None and not req.rule_key.strip():
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                "--rule-key must not be empty",
                "Pass a non-empty identifier to --rule-key or omit it",
            )
        rule_keys = _assign_unit_rule_keys(unit_paths, req.rule_key)

    gates: dict[str, dict[str, Any]] = {}
    for raw_gate in req.gate_specs:
        parsed_gate, gerr = parse_gate_flag(raw_gate)
        if gerr is not None or parsed_gate is None:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                gerr or "Invalid --gate specification",
                "Use --gate NAME=COMMAND with balanced quotes",
            )
        g_name, g_cmd = parsed_gate
        if g_name in gates:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"Duplicate gate name {g_name!r}",
                "Ensure every --gate and --deferred-gate uses a unique name",
            )
        gates[g_name] = {"status": "enabled", "command": g_cmd}

    for raw_def in req.deferred_gate_specs:
        parsed_def, derr = parse_deferred_gate_flag(raw_def)
        if derr is not None or parsed_def is None:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                derr or "Invalid --deferred-gate specification",
                "Use --deferred-gate NAME or --deferred-gate NAME=MODULE_ID",
            )
        d_name, d_mod = parsed_def
        if d_name in gates:
            return None, _protocol_error(
                "PROTO_MANIFEST_INVALID",
                MANIFEST_REL_PATH,
                f"Duplicate gate name {d_name!r}",
                "Ensure every --gate and --deferred-gate uses a unique name",
            )
        entry: dict[str, Any] = {"status": "deferred"}
        if d_mod is not None:
            entry["enableAtModule"] = d_mod
        gates[d_name] = entry

    effective_with_docs = req.with_docs or req.profile == "strict"
    if req.profile == "strict":
        for gate_name in STRICT_DEFAULT_DEFERRED_GATES:
            if gate_name not in gates:
                gates[gate_name] = {"status": "deferred"}

    if req.profile == "lite" and not effective_with_docs:
        protected_paths: list[str] = []
    else:
        protected_paths = ["CONSTRAINTS.md"]

    manifest_dict: dict[str, Any] = {
        "schemaVersion": 1,
        "repoShape": req.repo_shape,
        "blueprint": req.blueprint,
        "languages": languages,
        "unitRoots": unit_roots,
        "protectedPaths": protected_paths,
        "units": [
            {"path": path, "capabilities": list(capabilities), "ruleKey": key}
            for path, key in zip(unit_paths, rule_keys)
        ],
        "gates": gates,
        "exemptions": [],
    }

    _, validation_findings = parse_manifest(manifest_dict)
    if validation_findings:
        return None, build_report("init", validation_findings, status="PROTOCOL_ERROR", exit_code=2)

    if probe.manifest_escaped:
        return None, build_report(
            "init",
            [
                make_finding(
                    "INIT_WRITE_FAILED",
                    MANIFEST_REL_PATH,
                    1,
                    f"Target path '{MANIFEST_REL_PATH}' escapes repository root via symlink",
                    "Remove the escaping symlink before running arch-harness init",
                )
            ],
            status="FAIL",
            exit_code=1,
            planned_files=({"path": MANIFEST_REL_PATH, "status": "blocked_escape"},),
        )

    if probe.manifest_exists:
        return None, build_report(
            "init",
            [
                make_finding(
                    "INIT_TARGET_EXISTS",
                    MANIFEST_REL_PATH,
                    1,
                    f"Refusing to overwrite existing '{MANIFEST_REL_PATH}'",
                    f"Inspect and update '{MANIFEST_REL_PATH}' manually or run arch-harness doctor/check",
                )
            ],
            status="FAIL",
            exit_code=1,
            planned_files=({"path": MANIFEST_REL_PATH, "status": "exists"},),
        )

    manifest_text = json.dumps(manifest_dict, ensure_ascii=False, indent=2) + "\n"
    planned_status = "planned" if req.dry_run else "create"
    files_to_write: list[tuple[str, str]] = [(MANIFEST_REL_PATH, manifest_text)]
    planned_files: list[dict[str, Any]] = [{"path": MANIFEST_REL_PATH, "status": planned_status}]

    if effective_with_docs:
        if probe.agents_exists:
            planned_files.append({"path": "AGENTS.md", "status": "skipped_exists"})
        else:
            files_to_write.append(("AGENTS.md", _default_agents_md(req.repo_name)))
            planned_files.append({"path": "AGENTS.md", "status": planned_status})
        if probe.constraints_exists:
            planned_files.append({"path": "CONSTRAINTS.md", "status": "skipped_exists"})
        else:
            files_to_write.append(("CONSTRAINTS.md", _default_constraints_md(req.repo_name)))
            planned_files.append({"path": "CONSTRAINTS.md", "status": planned_status})
        if req.profile == "strict":
            if probe.capability_map_exists:
                planned_files.append({"path": CAPABILITY_MAP_REL_PATH, "status": "skipped_exists"})
            else:
                files_to_write.append((CAPABILITY_MAP_REL_PATH, _default_capability_map_md(req.repo_name)))
                planned_files.append({"path": CAPABILITY_MAP_REL_PATH, "status": planned_status})

    return (
        InitPlan(
            manifest_json_text=manifest_text,
            files_to_write=tuple(files_to_write),
            planned_files=tuple(planned_files),
        ),
        None,
    )
