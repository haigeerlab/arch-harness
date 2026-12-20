"""Pure read-only evolution proposal rules for `arch-harness evolve` (zero I/O)."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any, Sequence

from arch_harness.core.manifest import MANIFEST_REL_PATH, Manifest
from arch_harness.core.report import Finding
from arch_harness.core.structure_rules import (
    AGENTS_MAX_LINES,
    CONSTRAINTS_MAX_LINES,
    CONSTRAINTS_MAX_RULES,
    StructureSnapshot,
    count_constraint_rules,
)

AGENTS_PRESSURE_LINES = int(AGENTS_MAX_LINES * 0.8)
CONSTRAINTS_PRESSURE_LINES = int(CONSTRAINTS_MAX_LINES * 0.8)
CONSTRAINTS_PRESSURE_RULES = 12

_QUOTED_NAME_RE = re.compile(r"'([^']+)'")


@dataclass(frozen=True)
class Proposal:
    kind: str
    priority: str
    tier: str
    action: str
    target: str
    summary: str
    suggested_snippet: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "priority": self.priority,
            "tier": self.tier,
            "action": self.action,
            "target": self.target,
            "summary": self.summary,
            "suggestedSnippet": self.suggested_snippet,
        }


def _match_exemption_id(finding: Finding, manifest: Manifest) -> str | None:
    for ex in manifest.exemptions:
        if f"'{ex.id}'" in finding.message:
            return ex.id
    return None


def _match_gate_name(finding: Finding, manifest: Manifest) -> str | None:
    for name in manifest.gates:
        if f"gate '{name}'" in finding.message:
            return name
    return None


def _unit_rule_key_hint(unit_path: str) -> str:
    segment = unit_path.rsplit("/", 1)[-1].lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", segment).strip("-")
    return cleaned or "unit"


def _map_structure_finding(finding: Finding, manifest: Manifest) -> Proposal | None:
    code = finding.code
    if code == "STR_UNIT_UNREGISTERED":
        return Proposal(
            kind="register_unit",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=finding.file,
            summary=finding.message,
            suggested_snippet={
                "path": finding.file,
                "capabilities": ["<capability>"],
                "ruleKey": _unit_rule_key_hint(finding.file),
            },
        )
    if code == "STR_GHOST_UNIT":
        match = _QUOTED_NAME_RE.search(finding.message)
        unit_path = match.group(1) if match else finding.file
        return Proposal(
            kind="remove_ghost_unit",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=unit_path,
            summary=finding.message,
            suggested_snippet={"removeUnitPath": unit_path},
        )
    if code == "STR_GATE_PROMOTION_REQUIRED":
        gate_name = _match_gate_name(finding, manifest) or "<gate>"
        return Proposal(
            kind="promote_gate",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=gate_name,
            summary=finding.message,
            suggested_snippet={"gate": gate_name, "status": "enabled"},
        )
    if code in ("STR_EXEMPTION_EXPIRED", "STR_EXEMPTION_TARGET_MET"):
        ex_id = _match_exemption_id(finding, manifest) or "<exemption-id>"
        return Proposal(
            kind="remove_stale_exemption",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=ex_id,
            summary=finding.message,
            suggested_snippet={"removeExemptionId": ex_id},
        )
    if code == "STR_EXEMPTION_TARGET_MISSING":
        ex_id = _match_exemption_id(finding, manifest) or "<exemption-id>"
        return Proposal(
            kind="verify_missing_exemption_target",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=ex_id,
            summary=finding.message,
            suggested_snippet={"exemptionId": ex_id, "verifyTargetExists": True},
        )
    if code == "STR_DOC_BUDGET_EXCEEDED":
        return Proposal(
            kind="trim_docs",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=finding.file,
            summary=finding.message,
            suggested_snippet=None,
        )
    if code == "STR_DOC_LINK_BROKEN":
        return Proposal(
            kind="fix_doc_link",
            priority="required",
            tier=finding.tier,
            action=finding.action,
            target=f"{finding.file}:{finding.line}",
            summary=finding.message,
            suggested_snippet=None,
        )
    if code == "STR_EXEMPTION_RULE_UNKNOWN":
        ex_id = _match_exemption_id(finding, manifest) or "<exemption-id>"
        return Proposal(
            kind="escalate_unknown_exemption_rule",
            priority="required",
            tier="A",
            action="STOP_AND_ASK_HUMAN",
            target=ex_id,
            summary=finding.message,
            suggested_snippet=None,
        )
    return None


def evaluate_evolve(
    manifest: Manifest,
    snapshot: StructureSnapshot,
    structure_findings: Sequence[Finding],
    *,
    today: datetime.date,
    expiring_within_days: int = 14,
) -> tuple[dict[str, Any], ...]:
    """Generate strictly read-only required and advisory evolution proposals."""
    proposals: list[Proposal] = []
    budget_exceeded_files: set[str] = set()

    for finding in structure_findings:
        if finding.code == "STR_DOC_BUDGET_EXCEEDED":
            budget_exceeded_files.add(finding.file)
        mapped = _map_structure_finding(finding, manifest)
        if mapped is not None:
            proposals.append(mapped)

    for ex in manifest.exemptions:
        if ex.rule != "max-lines":
            continue
        expires_date = datetime.date.fromisoformat(ex.expires)
        days_left = (expires_date - today).days
        if 0 <= days_left <= expiring_within_days:
            proposals.append(
                Proposal(
                    kind="exemption_expiring_soon",
                    priority="advisory",
                    tier="B",
                    action="PLAN_UPDATE",
                    target=ex.id,
                    summary=f"Exemption '{ex.id}' for '{ex.path}' expires in {days_left} day(s) ({ex.expires})",
                    suggested_snippet={
                        "exemptionId": ex.id,
                        "expires": ex.expires,
                        "daysRemaining": days_left,
                    },
                )
            )

    if "AGENTS.md" not in budget_exceeded_files and snapshot.agents_text is not None:
        agents_lines = len(snapshot.agents_text.splitlines())
        if agents_lines > AGENTS_PRESSURE_LINES:
            proposals.append(
                Proposal(
                    kind="doc_budget_pressure",
                    priority="advisory",
                    tier="B",
                    action="PLAN_UPDATE",
                    target="AGENTS.md",
                    summary=f"AGENTS.md is at {agents_lines}/{AGENTS_MAX_LINES} lines (pressure threshold: {AGENTS_PRESSURE_LINES})",
                    suggested_snippet={"file": "AGENTS.md", "lines": agents_lines, "limit": AGENTS_MAX_LINES},
                )
            )

    if "CONSTRAINTS.md" not in budget_exceeded_files and snapshot.constraints_text is not None:
        c_lines = len(snapshot.constraints_text.splitlines())
        c_rules = count_constraint_rules(snapshot.constraints_text)
        if c_lines > CONSTRAINTS_PRESSURE_LINES or c_rules >= CONSTRAINTS_PRESSURE_RULES:
            proposals.append(
                Proposal(
                    kind="doc_budget_pressure",
                    priority="advisory",
                    tier="B",
                    action="PLAN_UPDATE",
                    target="CONSTRAINTS.md",
                    summary=(
                        f"CONSTRAINTS.md is at {c_lines}/{CONSTRAINTS_MAX_LINES} lines "
                        f"and {c_rules}/{CONSTRAINTS_MAX_RULES} rules"
                    ),
                    suggested_snippet={
                        "file": "CONSTRAINTS.md",
                        "lines": c_lines,
                        "lineLimit": CONSTRAINTS_MAX_LINES,
                        "rules": c_rules,
                        "ruleLimit": CONSTRAINTS_MAX_RULES,
                        "manifest": MANIFEST_REL_PATH,
                    },
                )
            )

    return tuple(item.to_dict() for item in proposals)
