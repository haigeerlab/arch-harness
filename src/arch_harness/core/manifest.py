"""Schema v1 manifest validation and purely lexical relative path checks."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any

from arch_harness.core.report import Finding, make_finding

MANIFEST_REL_PATH = ".harness/manifest.json"

SUPPORTED_REPO_SHAPES = frozenset({"single", "workspace"})
SUPPORTED_BLUEPRINTS = frozenset({"slgh", "contract-core"})
SUPPORTED_LANGUAGES = frozenset({"ts", "js", "py", "php", "rs", "cs", "gd", "go"})
SUPPORTED_GATE_STATUSES = frozenset({"deferred", "enabled"})
SUPPORTED_GATE_STAGES = frozenset({"module", "milestone", "final"})
DEFAULT_GATE_STAGE = "module"
GATE_STAGE_ORDER: dict[str, int] = {"module": 0, "milestone": 1, "final": 2}

TOP_LEVEL_KEYS = frozenset(
    {
        "schemaVersion",
        "repoShape",
        "blueprint",
        "languages",
        "unitRoots",
        "protectedPaths",
        "units",
        "gates",
        "exemptions",
    }
)
REQUIRED_TOP_LEVEL_KEYS = frozenset(
    {
        "schemaVersion",
        "repoShape",
        "blueprint",
        "languages",
        "unitRoots",
        "protectedPaths",
        "units",
    }
)
UNIT_KEYS = frozenset({"path", "capabilities", "ruleKey"})
GATE_KEYS = frozenset({"status", "enableAtModule", "command", "stage"})
EXEMPTION_KEYS = frozenset({"id", "rule", "path", "expires", "targetMax", "reason"})

_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_GLOB_META_CHARS = frozenset("*?[]{}")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEBAB_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class UnitSpec:
    path: str
    capabilities: tuple[str, ...]
    rule_key: str


@dataclass(frozen=True)
class GateSpec:
    name: str
    status: str
    enable_at_module: str | None
    command: str | tuple[str, ...] | None
    stage: str = DEFAULT_GATE_STAGE


@dataclass(frozen=True)
class ExemptionSpec:
    id: str
    rule: str
    path: str
    expires: str
    target_max: int | None
    reason: str


@dataclass(frozen=True)
class Manifest:
    schema_version: int
    repo_shape: str
    blueprint: str
    languages: tuple[str, ...]
    unit_roots: tuple[str, ...]
    protected_paths: tuple[str, ...]
    units: tuple[UnitSpec, ...]
    gates: dict[str, GateSpec]
    exemptions: tuple[ExemptionSpec, ...]


def _is_strict_int(value: Any) -> bool:
    return type(value) is int


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def validate_relative_path(raw: Any, *, allow_dot: bool = False) -> tuple[str | None, str | None]:
    """Perform strictly lexical validation for a repository-relative POSIX path."""
    if not isinstance(raw, str):
        return None, "must be a string"
    if raw == "":
        return None, "must not be empty"
    if "\x00" in raw:
        return None, "must not contain NUL byte"
    if "\\" in raw:
        return None, "must use POSIX '/' separators"
    if raw.startswith("/") or _DRIVE_PREFIX_RE.match(raw):
        return None, "must be a relative path"
    if raw == ".":
        if allow_dot:
            return ".", None
        return None, "'.' is not allowed here"
    if raw.endswith("/"):
        return None, "must not end with '/'"
    if "//" in raw:
        return None, "must not contain '//'"
    segments = raw.split("/")
    for seg in segments:
        if seg in ("", ".", ".."):
            return None, f"contains disallowed segment {seg!r}"
    return raw, None


def validate_unit_root(raw: Any) -> tuple[str | None, str | None]:
    """Validate safe POSIX unitRoot subset: '.' or '<clean_rel_dir>/*'."""
    if not isinstance(raw, str):
        return None, "must be a string"
    if raw == ".":
        return ".", None
    if raw.endswith("/*"):
        prefix = raw[:-2]
        if any(ch in _GLOB_META_CHARS for ch in prefix):
            return None, "wildcard characters are only permitted as trailing '/*'"
        clean_prefix, err = validate_relative_path(prefix, allow_dot=False)
        if err is not None:
            return None, f"invalid prefix: {err}"
        return f"{clean_prefix}/*", None
    return None, "only '.' or '<dir>/*' safe POSIX subset is supported"


def validate_protected_path_pattern(raw: Any) -> tuple[str | None, str | None]:
    """Validate safe Tier-A protectedPaths pattern: exact path, trailing-'/' dir prefix, or single-segment '*' glob."""
    if not isinstance(raw, str):
        return None, "must be a string"
    if raw == "":
        return None, "must not be empty"
    if "\x00" in raw:
        return None, "must not contain NUL byte"
    if "\\" in raw:
        return None, "must use POSIX '/' separators"
    if raw.startswith("/") or _DRIVE_PREFIX_RE.match(raw):
        return None, "must be a relative path"
    if "//" in raw:
        return None, "must not contain '//'"
    if raw.endswith("/"):
        prefix = raw[:-1]
        if any(ch in _GLOB_META_CHARS for ch in prefix):
            return None, "directory prefix must not contain wildcard characters"
        clean_prefix, err = validate_relative_path(prefix, allow_dot=False)
        if err is not None:
            return None, f"invalid directory prefix: {err}"
        return f"{clean_prefix}/", None
    if any(ch in _GLOB_META_CHARS for ch in raw):
        if any(ch in "?[]{}" for ch in raw):
            return None, "only '*' wildcard is supported in the final filename segment"
        dir_part, sep, base_part = raw.rpartition("/")
        if sep:
            if any(ch in _GLOB_META_CHARS for ch in dir_part):
                return None, "wildcards are only permitted in the final filename segment"
            clean_dir, derr = validate_relative_path(dir_part, allow_dot=False)
            if derr is not None:
                return None, f"invalid directory prefix: {derr}"
        else:
            clean_dir = ""
        if base_part in ("", ".", "..", "*"):
            return None, "filename glob must not be bare '*' or empty"
        if "**" in base_part:
            return None, "recursive '**' wildcard is not supported"
        return (f"{clean_dir}/{base_part}" if clean_dir else base_part), None
    return validate_relative_path(raw, allow_dot=False)


def is_protected_pattern_wildcard(pattern: str) -> bool:
    """Return True when a validated protectedPaths entry is a dir prefix or filename glob."""
    return pattern.endswith("/") or ("*" in pattern)


def _match_single_segment_star(text: str, pattern: str) -> bool:
    """Pure lexical matcher for a filename segment containing '*' without regex or fnmatch."""
    parts = pattern.split("*")
    if len(parts) == 1:
        return text == pattern
    if not text.startswith(parts[0]):
        return False
    pos = len(parts[0])
    for middle in parts[1:-1]:
        idx = text.find(middle, pos)
        if idx == -1:
            return False
        pos = idx + len(middle)
    suffix = parts[-1]
    if not suffix:
        return True
    return text.endswith(suffix) and len(text) - len(suffix) >= pos


def protected_path_matches(rel_path: str, pattern: str) -> bool:
    """Return True if a repo-relative path matches a validated protectedPaths pattern."""
    if pattern.endswith("/"):
        return rel_path.startswith(pattern)
    if "*" in pattern:
        pat_dir, _, pat_base = pattern.rpartition("/")
        path_dir, _, path_base = rel_path.rpartition("/")
        if pat_dir != path_dir:
            return False
        return _match_single_segment_star(path_base, pat_base)
    return rel_path == pattern


def unit_matches_root(unit_path: str, unit_root: str) -> bool:
    """Return True if unit_path lexically matches the validated unit_root."""
    if unit_root == ".":
        return unit_path == "."
    prefix = unit_root[:-2]
    if not unit_path.startswith(f"{prefix}/"):
        return False
    remainder = unit_path[len(prefix) + 1 :]
    return remainder != "" and "/" not in remainder


def parse_iso_date(raw: Any) -> tuple[datetime.date | None, str | None]:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(raw, str) or not _DATE_RE.match(raw):
        return None, "must match YYYY-MM-DD"
    try:
        return datetime.date.fromisoformat(raw), None
    except ValueError as exc:
        return None, str(exc)


def _err(code: str, message: str, fix_hint: str) -> Finding:
    return make_finding(code, MANIFEST_REL_PATH, 1, message, fix_hint)


def _validate_str_list(
    raw: Any,
    field_name: str,
    findings: list[Finding],
    *,
    allow_empty: bool = False,
) -> tuple[str, ...] | None:
    if not isinstance(raw, list):
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                f"Field '{field_name}' must be an array of strings",
                f"Change '{field_name}' in {MANIFEST_REL_PATH} to a JSON array of non-empty strings",
            )
        )
        return None
    if not allow_empty and len(raw) == 0:
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                f"Field '{field_name}' must not be empty",
                f"Add at least one valid entry to '{field_name}' in {MANIFEST_REL_PATH}",
            )
        )
        return None
    items: list[str] = []
    ok = True
    for idx, elem in enumerate(raw):
        if not _is_non_empty_str(elem):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Field '{field_name}[{idx}]' must be a non-empty string",
                    f"Set '{field_name}[{idx}]' to a non-empty string",
                )
            )
            ok = False
        else:
            items.append(elem)
    return tuple(items) if ok else None


def _check_unknown_keys(
    obj: dict[str, Any],
    allowed: frozenset[str],
    context: str,
    findings: list[Finding],
) -> None:
    for key in sorted(obj.keys()):
        if key not in allowed:
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Unknown key '{key}' in {context}",
                    f"Remove unsupported key '{key}' from {context} in {MANIFEST_REL_PATH}",
                )
            )


def _parse_units(
    raw: Any,
    repo_shape: str | None,
    unit_roots: tuple[str, ...] | None,
    findings: list[Finding],
) -> tuple[UnitSpec, ...]:
    if not isinstance(raw, list) or len(raw) == 0:
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                "Field 'units' must be a non-empty array of unit objects",
                f"Define at least one unit object in 'units' inside {MANIFEST_REL_PATH}",
            )
        )
        return ()
    units: list[UnitSpec] = []
    seen_paths: set[str] = set()
    seen_rule_keys: set[str] = set()
    for idx, item in enumerate(raw):
        ctx = f"units[{idx}]"
        if not isinstance(item, dict):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"'{ctx}' must be a JSON object",
                    f"Replace '{ctx}' with an object containing path, capabilities, and ruleKey",
                )
            )
            continue
        _check_unknown_keys(item, UNIT_KEYS, ctx, findings)
        for req in ("path", "capabilities", "ruleKey"):
            if req not in item:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Missing required field '{ctx}.{req}'",
                        f"Add '{req}' to '{ctx}' in {MANIFEST_REL_PATH}",
                    )
                )
        clean_path: str | None = None
        if "path" in item:
            clean_path, perr = validate_relative_path(item["path"], allow_dot=True)
            if perr is not None:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Invalid '{ctx}.path': {perr}",
                        f"Use a normalized repository-relative directory path for '{ctx}.path'",
                    )
                )
            elif clean_path in seen_paths:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Duplicate unit path '{clean_path}' in '{ctx}'",
                        "Ensure each entry in 'units' has a unique 'path' value",
                    )
                )
            else:
                seen_paths.add(clean_path)
                if repo_shape == "single" and clean_path != ".":
                    findings.append(
                        _err(
                            "PROTO_MANIFEST_INVALID",
                            f"repoShape 'single' only permits unit path '.', got '{clean_path}'",
                            "Set units to a single entry with path '.' or switch repoShape to 'workspace'",
                        )
                    )
                elif repo_shape == "workspace" and unit_roots:
                    if not any(unit_matches_root(clean_path, root) for root in unit_roots):
                        findings.append(
                            _err(
                                "PROTO_MANIFEST_INVALID",
                                f"Unit path '{clean_path}' does not match any unitRoots entry",
                                f"Adjust '{ctx}.path' or 'unitRoots' so the unit falls under a declared root",
                            )
                        )
        caps = _validate_str_list(item["capabilities"], f"{ctx}.capabilities", findings) if "capabilities" in item else None
        rule_key: str | None = None
        if "ruleKey" in item:
            if not _is_non_empty_str(item["ruleKey"]):
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.ruleKey' must be a non-empty string",
                        f"Set '{ctx}.ruleKey' to a unique non-empty identifier",
                    )
                )
            elif item["ruleKey"] in seen_rule_keys:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Duplicate ruleKey '{item['ruleKey']}' in '{ctx}'",
                        "Assign a unique 'ruleKey' to every unit",
                    )
                )
            else:
                rule_key = item["ruleKey"]
                seen_rule_keys.add(rule_key)
        if clean_path is not None and caps is not None and rule_key is not None:
            units.append(UnitSpec(path=clean_path, capabilities=caps, rule_key=rule_key))
    if repo_shape == "single" and len(raw) != 1:
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                f"repoShape 'single' requires exactly 1 unit ('.'), got {len(raw)}",
                "Keep only the '.' unit for 'single' repositories or switch repoShape to 'workspace'",
            )
        )
    return tuple(units)


def _parse_command(raw: Any, ctx: str, findings: list[Finding]) -> str | tuple[str, ...] | None:
    if isinstance(raw, str):
        if raw.strip() == "":
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"'{ctx}.command' string must not be empty",
                    f"Provide a non-empty command string or argv array for '{ctx}.command'",
                )
            )
            return None
        return raw
    if isinstance(raw, list):
        if len(raw) == 0 or not all(_is_non_empty_str(part) for part in raw):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"'{ctx}.command' array must be a non-empty list of non-empty strings",
                    f"Set '{ctx}.command' to a non-empty argv array such as [\"python3\", \"-m\", \"unittest\"]",
                )
            )
            return None
        return tuple(raw)
    findings.append(
        _err(
            "PROTO_MANIFEST_INVALID",
            f"'{ctx}.command' must be a string or string[]",
            f"Set '{ctx}.command' to a command string or argv string array",
        )
    )
    return None


def _parse_gates(raw: Any, findings: list[Finding]) -> dict[str, GateSpec]:
    if not isinstance(raw, dict):
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                "Field 'gates' must be a JSON object",
                f"Change 'gates' in {MANIFEST_REL_PATH} to an object mapping gate names to specs",
            )
        )
        return {}
    gates: dict[str, GateSpec] = {}
    for name, item in raw.items():
        ctx = f"gates.{name}"
        if not _is_non_empty_str(name):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    "Gate name must be a non-empty string",
                    "Rename the empty gate key in 'gates'",
                )
            )
            continue
        if not isinstance(item, dict):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"'{ctx}' must be a JSON object",
                    f"Define '{ctx}' as an object with 'status' and optional 'command'/'enableAtModule'",
                )
            )
            continue
        _check_unknown_keys(item, GATE_KEYS, ctx, findings)
        status: str | None = None
        if "status" not in item:
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Missing required field '{ctx}.status'",
                    f"Set '{ctx}.status' to 'deferred' or 'enabled'",
                )
            )
        elif not isinstance(item["status"], str) or item["status"] not in SUPPORTED_GATE_STATUSES:
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Invalid '{ctx}.status': {item['status']!r}",
                    f"Set '{ctx}.status' to 'deferred' or 'enabled'",
                )
            )
        else:
            status = item["status"]
        enable_at: str | None = None
        if "enableAtModule" in item:
            if not _is_non_empty_str(item["enableAtModule"]):
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.enableAtModule' must be a non-empty string",
                        f"Set '{ctx}.enableAtModule' to a valid module ID from spec/CAPABILITY-MAP.md",
                    )
                )
            else:
                enable_at = item["enableAtModule"]
        command: str | tuple[str, ...] | None = None
        if "command" in item:
            command = _parse_command(item["command"], ctx, findings)
        elif status == "enabled":
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Enabled gate '{ctx}' is missing required 'command'",
                    f"Add 'command' (recommended string[]) to '{ctx}' or set status to 'deferred'",
                )
            )
        stage = DEFAULT_GATE_STAGE
        stage_valid = True
        if "stage" in item:
            if not isinstance(item["stage"], str) or item["stage"] not in SUPPORTED_GATE_STAGES:
                stage_valid = False
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Invalid '{ctx}.stage': {item['stage']!r}",
                        f"Set '{ctx}.stage' to 'module', 'milestone', or 'final'",
                    )
                )
            else:
                stage = item["stage"]
        if status is not None and stage_valid and not (status == "enabled" and command is None):
            gates[name] = GateSpec(
                name=name,
                status=status,
                enable_at_module=enable_at,
                command=command,
                stage=stage,
            )
    return gates


def _parse_exemptions(raw: Any, findings: list[Finding]) -> tuple[ExemptionSpec, ...]:
    if not isinstance(raw, list):
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                "Field 'exemptions' must be a JSON array",
                f"Change 'exemptions' in {MANIFEST_REL_PATH} to a JSON array",
            )
        )
        return ()
    exemptions: list[ExemptionSpec] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw):
        ctx = f"exemptions[{idx}]"
        if not isinstance(item, dict):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"'{ctx}' must be a JSON object",
                    f"Replace '{ctx}' with an object containing id, rule, path, expires, and reason",
                )
            )
            continue
        _check_unknown_keys(item, EXEMPTION_KEYS, ctx, findings)
        for req in ("id", "rule", "path", "expires", "reason"):
            if req not in item:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Missing required field '{ctx}.{req}'",
                        f"Add '{req}' to '{ctx}' in {MANIFEST_REL_PATH}",
                    )
                )
        ex_id: str | None = None
        if "id" in item:
            if not _is_non_empty_str(item["id"]):
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.id' must be a non-empty string",
                        f"Set '{ctx}.id' to a unique identifier such as 'EX-001'",
                    )
                )
            elif item["id"] in seen_ids:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Duplicate exemption id '{item['id']}' in '{ctx}'",
                        "Ensure every exemption entry has a unique 'id'",
                    )
                )
            else:
                ex_id = item["id"]
                seen_ids.add(ex_id)
        rule: str | None = None
        if "rule" in item:
            if not _is_non_empty_str(item["rule"]):
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.rule' must be a non-empty string",
                        f"Set '{ctx}.rule' to a rule identifier such as 'max-lines'",
                    )
                )
            else:
                # Unknown rules intentionally pass schema check and fail closed in structure check.
                rule = item["rule"]
        clean_path: str | None = None
        if "path" in item:
            clean_path, perr = validate_relative_path(item["path"], allow_dot=False)
            if perr is not None:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Invalid '{ctx}.path': {perr}",
                        f"Set '{ctx}.path' to a normalized repository-relative file path",
                    )
                )
        expires: str | None = None
        if "expires" in item:
            parsed_date, derr = parse_iso_date(item["expires"])
            if derr is not None or parsed_date is None:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Invalid '{ctx}.expires': {derr}",
                        f"Set '{ctx}.expires' to a valid calendar date in YYYY-MM-DD format",
                    )
                )
            else:
                expires = item["expires"]
        target_max: int | None = None
        if "targetMax" in item:
            if not _is_strict_int(item["targetMax"]) or item["targetMax"] <= 0:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.targetMax' must be a positive integer",
                        f"Set '{ctx}.targetMax' to a positive integer (booleans are rejected)",
                    )
                )
            else:
                target_max = item["targetMax"]
        elif rule == "max-lines":
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Exemption '{ctx}' with rule 'max-lines' requires positive integer 'targetMax'",
                    f"Add positive integer 'targetMax' to '{ctx}' in {MANIFEST_REL_PATH}",
                )
            )
        reason: str | None = None
        if "reason" in item:
            if not _is_non_empty_str(item["reason"]):
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"'{ctx}.reason' must be a non-empty string",
                        f"Document why '{ctx}' is temporarily exempted",
                    )
                )
            else:
                reason = item["reason"]
        if (
            ex_id is not None
            and rule is not None
            and clean_path is not None
            and expires is not None
            and reason is not None
            and not (rule == "max-lines" and target_max is None)
        ):
            exemptions.append(
                ExemptionSpec(
                    id=ex_id,
                    rule=rule,
                    path=clean_path,
                    expires=expires,
                    target_max=target_max,
                    reason=reason,
                )
            )
    return tuple(exemptions)


def parse_manifest(data: Any) -> tuple[Manifest | None, list[Finding]]:
    """Validate raw decoded JSON into a Manifest, collecting all protocol errors."""
    findings: list[Finding] = []
    if not isinstance(data, dict):
        findings.append(
            _err(
                "PROTO_MANIFEST_INVALID",
                "Manifest root must be a JSON object",
                f"Rewrite {MANIFEST_REL_PATH} as a JSON object conforming to Schema v1",
            )
        )
        return None, findings

    _check_unknown_keys(data, TOP_LEVEL_KEYS, "manifest root", findings)
    for req in sorted(REQUIRED_TOP_LEVEL_KEYS):
        if req not in data:
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Missing required field '{req}'",
                    f"Add required field '{req}' to {MANIFEST_REL_PATH}",
                )
            )

    schema_version: int | None = None
    if "schemaVersion" in data:
        raw_sv = data["schemaVersion"]
        if not _is_strict_int(raw_sv):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    "Field 'schemaVersion' must be integer 1",
                    f"Set 'schemaVersion' to 1 in {MANIFEST_REL_PATH}",
                )
            )
        elif raw_sv != 1:
            findings.append(
                _err(
                    "PROTO_SCHEMA_UNSUPPORTED",
                    f"Unsupported manifest schemaVersion: {raw_sv}",
                    f"Migrate {MANIFEST_REL_PATH} to schemaVersion 1 or upgrade arch-harness",
                )
            )
        else:
            schema_version = raw_sv

    repo_shape: str | None = None
    if "repoShape" in data:
        raw_rs = data["repoShape"]
        if not isinstance(raw_rs, str) or raw_rs not in SUPPORTED_REPO_SHAPES:
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Invalid 'repoShape': {raw_rs!r}",
                    "Set 'repoShape' to 'single' or 'workspace'",
                )
            )
        else:
            repo_shape = raw_rs

    blueprint: str | None = None
    if "blueprint" in data:
        raw_bp = data["blueprint"]
        if not _is_non_empty_str(raw_bp) or not _KEBAB_RE.match(raw_bp):
            findings.append(
                _err(
                    "PROTO_MANIFEST_INVALID",
                    f"Invalid 'blueprint': {raw_bp!r} (must be non-empty kebab-case)",
                    "Set 'blueprint' to one of the supported values: 'slgh' or 'contract-core'",
                )
            )
        elif raw_bp not in SUPPORTED_BLUEPRINTS:
            findings.append(
                _err(
                    "PROTO_BLUEPRINT_UNKNOWN",
                    f"Unknown blueprint '{raw_bp}' (M1 supports: {', '.join(sorted(SUPPORTED_BLUEPRINTS))})",
                    "Set 'blueprint' to 'slgh' or 'contract-core'",
                )
            )
        else:
            blueprint = raw_bp

    languages: tuple[str, ...] | None = None
    if "languages" in data:
        parsed_langs = _validate_str_list(data["languages"], "languages", findings)
        if parsed_langs is not None:
            bad = [lang for lang in parsed_langs if lang not in SUPPORTED_LANGUAGES]
            if bad:
                findings.append(
                    _err(
                        "PROTO_MANIFEST_INVALID",
                        f"Unsupported language(s): {', '.join(bad)}",
                        f"Use built-in languages: {', '.join(sorted(SUPPORTED_LANGUAGES))}",
                    )
                )
            else:
                languages = parsed_langs

    unit_roots: tuple[str, ...] | None = None
    if "unitRoots" in data:
        parsed_roots = _validate_str_list(data["unitRoots"], "unitRoots", findings)
        if parsed_roots is not None:
            cleaned_roots: list[str] = []
            for idx, item in enumerate(parsed_roots):
                clean_root, rerr = validate_unit_root(item)
                if rerr is not None or clean_root is None:
                    findings.append(
                        _err(
                            "PROTO_MANIFEST_INVALID",
                            f"Invalid 'unitRoots[{idx}]' ({item!r}): {rerr}",
                            "Use '.' for single repos or safe '<dir>/*' patterns for workspace repos",
                        )
                    )
                else:
                    cleaned_roots.append(clean_root)
            if len(cleaned_roots) == len(parsed_roots):
                if repo_shape == "single" and cleaned_roots != ["."]:
                    findings.append(
                        _err(
                            "PROTO_MANIFEST_INVALID",
                            f"repoShape 'single' requires unitRoots to be ['.'], got {cleaned_roots!r}",
                            "Set 'unitRoots' to ['.'] or switch 'repoShape' to 'workspace'",
                        )
                    )
                else:
                    unit_roots = tuple(cleaned_roots)

    protected_paths: tuple[str, ...] | None = None
    if "protectedPaths" in data:
        parsed_pp = _validate_str_list(data["protectedPaths"], "protectedPaths", findings, allow_empty=True)
        if parsed_pp is not None:
            cleaned_pp: list[str] = []
            for idx, item in enumerate(parsed_pp):
                clean_pp, perr = validate_protected_path_pattern(item)
                if perr is not None or clean_pp is None:
                    findings.append(
                        _err(
                            "PROTO_MANIFEST_INVALID",
                            f"Invalid 'protectedPaths[{idx}]' ({item!r}): {perr}",
                            "Use exact relative path, trailing-'/' dir prefix, or single-segment '*' glob in 'protectedPaths'",
                        )
                    )
                else:
                    cleaned_pp.append(clean_pp)
            if len(cleaned_pp) == len(parsed_pp):
                protected_paths = tuple(cleaned_pp)

    units = _parse_units(data["units"], repo_shape, unit_roots, findings) if "units" in data else ()
    gates = _parse_gates(data["gates"], findings) if "gates" in data else {}
    exemptions = _parse_exemptions(data["exemptions"], findings) if "exemptions" in data else ()

    if findings:
        return None, findings

    assert schema_version is not None
    assert repo_shape is not None
    assert blueprint is not None
    assert languages is not None
    assert unit_roots is not None
    assert protected_paths is not None
    return (
        Manifest(
            schema_version=schema_version,
            repo_shape=repo_shape,
            blueprint=blueprint,
            languages=languages,
            unit_roots=unit_roots,
            protected_paths=protected_paths,
            units=units,
            gates=gates,
            exemptions=exemptions,
        ),
        [],
    )
