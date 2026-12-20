"""Pure structure checks: doc budgets, broken links, units, gate promotion, and stale exemptions."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

from arch_harness.core.manifest import MANIFEST_REL_PATH, Manifest
from arch_harness.core.report import Finding, make_finding

AGENTS_MAX_LINES = 100
CONSTRAINTS_MAX_LINES = 40
CONSTRAINTS_MAX_RULES = 15

_CONSTRAINT_RULE_RE = re.compile(r"(?:^- F\d+\s|^\|\s*C\d+\s*\|)")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_EXTERNAL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_PASS_TOKEN_RE = re.compile(r"\bPASS\b")
_MODULE_ID_RE = re.compile(r"^`?([A-Za-z0-9][A-Za-z0-9._-]*)`?")


@dataclass(frozen=True)
class ExemptionTargetState:
    exemption_id: str
    exists: bool
    effective_lines: int | None
    escaped: bool = False


@dataclass(frozen=True)
class StructureSnapshot:
    agents_text: str | None
    constraints_text: str | None
    capability_map_text: str | None
    broken_links: tuple[tuple[int, str], ...]
    discovered_units: tuple[str, ...]
    existing_unit_paths: frozenset[str]
    exemption_targets: dict[str, ExemptionTargetState]


def count_effective_lines(text: str) -> int:
    """Count lines excluding blank lines and single-line comments (//, #, --)."""
    count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("//") or stripped.startswith("#") or stripped.startswith("--"):
            continue
        count += 1
    return count


def count_constraint_rules(text: str) -> int:
    """Count rules matching `- F<digits> ` or `| C<digits> |`."""
    return sum(1 for line in text.splitlines() if _CONSTRAINT_RULE_RE.match(line))


def extract_markdown_links(text: str) -> list[tuple[int, str]]:
    """Extract relative Markdown link targets, skipping code fences, inline code, URLs, and anchors."""
    results: list[tuple[int, str]] = []
    in_fence = False
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if _FENCE_RE.match(raw_line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        cleaned = _INLINE_CODE_RE.sub("", raw_line)
        for match in _MD_LINK_RE.finditer(cleaned):
            raw_target = match.group(1).strip()
            if not raw_target or raw_target.startswith("#"):
                continue
            if _EXTERNAL_SCHEME_RE.match(raw_target):
                continue
            target = raw_target.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            results.append((line_no, target))
    return results


_STATUS_HEADER_RE = re.compile(r"^(?:status|状态|当前状态)$", re.IGNORECASE)
_MODULE_ID_HEADER_RE = re.compile(r"^(?:module(?:\s*id)?|模块(?:\s*id)?)$", re.IGNORECASE)


def parse_passed_modules(text: str) -> frozenset[str]:
    """Parse module IDs whose Markdown table status column contains standalone PASS."""
    passed: set[str] = set()
    status_col: int | None = None
    module_col: int = 0
    in_table = False
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            in_table = False
            status_col = None
            module_col = 0
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        if not in_table:
            in_table = True
            status_col = None
            module_col = 0
            for idx, header in enumerate(cells):
                cleaned = header.strip("`* ")
                if idx > 0 and _STATUS_HEADER_RE.match(cleaned):
                    status_col = idx
                    break
            matched_module_col: int | None = None
            for idx, header in enumerate(cells):
                cleaned = header.strip("`* ")
                if idx != status_col and _MODULE_ID_HEADER_RE.match(cleaned):
                    matched_module_col = idx
                    break
            if matched_module_col is not None:
                module_col = matched_module_col
            if status_col is not None:
                continue
        if status_col is None or status_col >= len(cells) or module_col >= len(cells):
            continue
        if _PASS_TOKEN_RE.search(cells[status_col]):
            id_match = _MODULE_ID_RE.match(cells[module_col])
            if id_match:
                passed.add(id_match.group(1))
    return frozenset(passed)


def evaluate_structure(
    manifest: Manifest,
    snapshot: StructureSnapshot,
    *,
    today: datetime.date,
) -> list[Finding]:
    """Evaluate all M1 structure, unit registration, gate promotion, and exemption rules."""
    findings: list[Finding] = []

    if snapshot.agents_text is not None:
        agents_lines = len(snapshot.agents_text.splitlines())
        if agents_lines > AGENTS_MAX_LINES:
            findings.append(
                make_finding(
                    "STR_DOC_BUDGET_EXCEEDED",
                    "AGENTS.md",
                    1,
                    f"AGENTS.md has {agents_lines} lines (limit: {AGENTS_MAX_LINES})",
                    "Trim AGENTS.md back to <= 100 lines by moving deep details into docs/",
                )
            )

    if snapshot.constraints_text is not None:
        constraints_lines = len(snapshot.constraints_text.splitlines())
        if constraints_lines > CONSTRAINTS_MAX_LINES:
            findings.append(
                make_finding(
                    "STR_DOC_BUDGET_EXCEEDED",
                    "CONSTRAINTS.md",
                    1,
                    f"CONSTRAINTS.md has {constraints_lines} lines (limit: {CONSTRAINTS_MAX_LINES})",
                    "Propose trimming CONSTRAINTS.md to <= 40 lines by promoting enforced rules into automated checks",
                )
            )
        rule_count = count_constraint_rules(snapshot.constraints_text)
        if rule_count > CONSTRAINTS_MAX_RULES:
            findings.append(
                make_finding(
                    "STR_DOC_BUDGET_EXCEEDED",
                    "CONSTRAINTS.md",
                    1,
                    f"CONSTRAINTS.md has {rule_count} rules (limit: {CONSTRAINTS_MAX_RULES})",
                    "Retire mechanized rules from CONSTRAINTS.md so total rules stay <= 15",
                )
            )

    for line_no, target in snapshot.broken_links:
        findings.append(
            make_finding(
                "STR_DOC_LINK_BROKEN",
                "AGENTS.md",
                line_no,
                f"Broken or escaping relative link target '{target}' in AGENTS.md",
                f"Fix or remove link '{target}' in AGENTS.md so it points to an existing in-repo file",
            )
        )

    registered_paths = {unit.path for unit in manifest.units}

    # single repos fix the sole unit at '.' and skip subdirectory discovery.
    if manifest.repo_shape == "workspace":
        for found_path in snapshot.discovered_units:
            if found_path not in registered_paths:
                findings.append(
                    make_finding(
                        "STR_UNIT_UNREGISTERED",
                        found_path,
                        1,
                        f"Discovered unit directory '{found_path}' is not registered in {MANIFEST_REL_PATH}",
                        f"Register '{found_path}' under units[] in {MANIFEST_REL_PATH} as part of the module Plan",
                    )
                )

    for unit in manifest.units:
        if unit.path not in snapshot.existing_unit_paths:
            findings.append(
                make_finding(
                    "STR_GHOST_UNIT",
                    MANIFEST_REL_PATH,
                    1,
                    f"Registered unit path '{unit.path}' does not exist on disk",
                    f"Remove ghost unit '{unit.path}' from units[] in {MANIFEST_REL_PATH} or restore the directory",
                )
            )

    if snapshot.capability_map_text is not None:
        passed_modules = parse_passed_modules(snapshot.capability_map_text)
        for gate_name, gate in manifest.gates.items():
            if gate.status == "deferred" and gate.enable_at_module in passed_modules:
                findings.append(
                    make_finding(
                        "STR_GATE_PROMOTION_REQUIRED",
                        MANIFEST_REL_PATH,
                        1,
                        f"Module '{gate.enable_at_module}' is PASS in spec/CAPABILITY-MAP.md, "
                        f"but gate '{gate_name}' is still 'deferred'",
                        f"Promote gates.{gate_name} in {MANIFEST_REL_PATH} to status 'enabled' with a valid command",
                    )
                )

    for ex in manifest.exemptions:
        # Unknown rules fail closed with STOP_AND_ASK_HUMAN and never suggest deletion.
        if ex.rule != "max-lines":
            findings.append(
                make_finding(
                    "STR_EXEMPTION_RULE_UNKNOWN",
                    MANIFEST_REL_PATH,
                    1,
                    f"Exemption '{ex.id}' uses unsupported rule '{ex.rule}' (fail-closed)",
                    "Stop and ask a human how to evaluate this exemption rule; do not delete it automatically",
                )
            )
            continue

        expires_date = datetime.date.fromisoformat(ex.expires)
        if today > expires_date:
            findings.append(
                make_finding(
                    "STR_EXEMPTION_EXPIRED",
                    MANIFEST_REL_PATH,
                    1,
                    f"Exemption '{ex.id}' expired on {ex.expires} (today: {today.isoformat()})",
                    f"Fix the underlying issue and remove expired exemption '{ex.id}' from {MANIFEST_REL_PATH}",
                )
            )

        state = snapshot.exemption_targets.get(ex.id)
        if state is None or not state.exists or state.escaped or state.effective_lines is None:
            reason = "escapes repository root" if (state and state.escaped) else "is missing or not a regular file"
            findings.append(
                make_finding(
                    "STR_EXEMPTION_TARGET_MISSING",
                    MANIFEST_REL_PATH,
                    1,
                    f"Exemption '{ex.id}' target '{ex.path}' {reason}",
                    f"Verify the target path for exemption '{ex.id}' and update or remove it explicitly in {MANIFEST_REL_PATH}",
                )
            )
            continue

        assert ex.target_max is not None
        if state.effective_lines <= ex.target_max:
            findings.append(
                make_finding(
                    "STR_EXEMPTION_TARGET_MET",
                    MANIFEST_REL_PATH,
                    1,
                    f"Exemption '{ex.id}' target '{ex.path}' has {state.effective_lines} effective lines "
                    f"<= {ex.target_max}",
                    f"Remove stale exemption '{ex.id}' from {MANIFEST_REL_PATH} exemptions[]",
                )
            )

    return findings
