"""Unified 4-state evidence report, diagnostic registry, and renderers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

REPORT_SCHEMA_VERSION = 1
VALID_STATUSES = frozenset({"PASS", "FAIL", "SKIPPED", "PROTOCOL_ERROR"})
VALID_SEVERITIES = frozenset({"blocking", "warn"})
VALID_TIERS = frozenset({"A", "B", "C"})
VALID_ACTIONS = frozenset({"AUTO_FIXABLE", "PLAN_UPDATE", "STOP_AND_ASK_HUMAN"})

# Unique source of truth: code -> (severity, tier, action)
DIAGNOSTIC_SPECS: dict[str, tuple[str, str, str]] = {
    "PROTO_PYTHON_TOO_OLD": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "PROTO_GIT_MISSING": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "PROTO_MANIFEST_MISSING": ("blocking", "B", "PLAN_UPDATE"),
    "PROTO_MANIFEST_INVALID": ("blocking", "B", "PLAN_UPDATE"),
    "PROTO_SCHEMA_UNSUPPORTED": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "PROTO_BLUEPRINT_UNKNOWN": ("blocking", "B", "PLAN_UPDATE"),
    "FLR_PROTECTED_PATH_TOUCHED": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "FLR_SUPPRESSION_ADDED": ("blocking", "C", "AUTO_FIXABLE"),
    "FLR_SECRET_SUSPECT": ("blocking", "C", "AUTO_FIXABLE"),
    "FLR_TODO_ADDED": ("warn", "C", "AUTO_FIXABLE"),
    "FLR_EMPTY_BLOCK_SUSPECT": ("warn", "C", "AUTO_FIXABLE"),
    "STR_DOC_BUDGET_EXCEEDED": ("blocking", "B", "PLAN_UPDATE"),
    "STR_DOC_LINK_BROKEN": ("blocking", "B", "PLAN_UPDATE"),
    "STR_UNIT_UNREGISTERED": ("blocking", "B", "PLAN_UPDATE"),
    "STR_GHOST_UNIT": ("blocking", "B", "PLAN_UPDATE"),
    "STR_GATE_PROMOTION_REQUIRED": ("blocking", "B", "PLAN_UPDATE"),
    "STR_EXEMPTION_EXPIRED": ("blocking", "B", "PLAN_UPDATE"),
    "STR_EXEMPTION_TARGET_MET": ("blocking", "B", "PLAN_UPDATE"),
    "STR_EXEMPTION_TARGET_MISSING": ("blocking", "B", "PLAN_UPDATE"),
    "STR_EXEMPTION_RULE_UNKNOWN": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "GAT_UNKNOWN_GATE": ("blocking", "B", "PLAN_UPDATE"),
    "GAT_UNEXPECTED_NA": ("blocking", "B", "PLAN_UPDATE"),
    "GAT_CMD_FAILED": ("blocking", "C", "AUTO_FIXABLE"),
    "GAT_CMD_TIMEOUT": ("blocking", "C", "AUTO_FIXABLE"),
    "INIT_TARGET_EXISTS": ("blocking", "B", "PLAN_UPDATE"),
    "INIT_WRITE_FAILED": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "EXT_UNKNOWN": ("blocking", "B", "PLAN_UPDATE"),
    "EXT_RUNTIME_MISSING": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "EXT_MANIFEST_INVALID": ("blocking", "A", "STOP_AND_ASK_HUMAN"),
    "TP_ENTRY_UNRESOLVED": ("blocking", "C", "AUTO_FIXABLE"),
    "TP_REFERENCE_MISSING": ("blocking", "C", "AUTO_FIXABLE"),
    "TP_EVIDENCE_MISSING": ("blocking", "C", "AUTO_FIXABLE"),
}


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    tier: str
    file: str
    line: int
    message: str
    fix_hint: str
    action: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "tier": self.tier,
            "file": self.file,
            "line": self.line,
            "message": self.message,
            "fixHint": self.fix_hint,
            "action": self.action,
        }


@dataclass(frozen=True)
class Report:
    schema_version: int
    tool: str
    status: str
    exit_code: int
    findings: tuple[Finding, ...]
    summary: dict[str, int]
    unverified: tuple[str, ...] = field(default_factory=tuple)
    gates: tuple[dict[str, Any], ...] | None = None
    steps: tuple[dict[str, Any], ...] | None = None
    proposals: tuple[dict[str, Any], ...] | None = None
    planned_files: tuple[dict[str, Any], ...] | None = None
    extensions: tuple[dict[str, Any], ...] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schemaVersion": self.schema_version,
            "tool": self.tool,
            "status": self.status,
            "exitCode": self.exit_code,
            "findings": [item.to_dict() for item in self.findings],
            "summary": dict(self.summary),
            "unverified": list(self.unverified),
        }
        if self.gates is not None:
            payload["gates"] = [dict(item) for item in self.gates]
        if self.steps is not None:
            payload["steps"] = [dict(item) for item in self.steps]
        if self.proposals is not None:
            payload["proposals"] = [dict(item) for item in self.proposals]
        if self.planned_files is not None:
            payload["plannedFiles"] = [dict(item) for item in self.planned_files]
        if self.extensions is not None:
            payload["extensions"] = [dict(item) for item in self.extensions]
        return payload


def make_finding(
    code: str,
    file: str,
    line: int,
    message: str,
    fix_hint: str,
    *,
    severity: str | None = None,
    tier: str | None = None,
    action: str | None = None,
) -> Finding:
    """Create a finding using DIAGNOSTIC_SPECS defaults."""
    if code not in DIAGNOSTIC_SPECS:
        raise ValueError(f"Unknown diagnostic code: {code}")
    default_severity, default_tier, default_action = DIAGNOSTIC_SPECS[code]
    resolved_severity = severity if severity is not None else default_severity
    resolved_tier = tier if tier is not None else default_tier
    resolved_action = action if action is not None else default_action
    if resolved_severity not in VALID_SEVERITIES:
        raise ValueError(f"Invalid severity: {resolved_severity}")
    if resolved_tier not in VALID_TIERS:
        raise ValueError(f"Invalid tier: {resolved_tier}")
    if resolved_action not in VALID_ACTIONS:
        raise ValueError(f"Invalid action: {resolved_action}")
    return Finding(
        code=code,
        severity=resolved_severity,
        tier=resolved_tier,
        file=file,
        line=max(1, int(line)),
        message=message,
        fix_hint=fix_hint,
        action=resolved_action,
    )


def build_report(
    tool: str,
    findings: list[Finding] | tuple[Finding, ...],
    *,
    status: str | None = None,
    exit_code: int | None = None,
    skipped: int = 0,
    unverified: list[str] | tuple[str, ...] = (),
    gates: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
    steps: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
    proposals: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
    planned_files: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
    extensions: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
) -> Report:
    """Build a normalized 4-state report from findings."""
    blocking = sum(1 for item in findings if item.severity == "blocking")
    warn = sum(1 for item in findings if item.severity == "warn")
    if status is None:
        resolved_status = "FAIL" if blocking > 0 else "PASS"
    else:
        resolved_status = status
    if resolved_status not in VALID_STATUSES:
        raise ValueError(f"Invalid report status: {resolved_status}")
    if exit_code is None:
        if resolved_status == "PROTOCOL_ERROR":
            resolved_exit = 2
        elif resolved_status == "FAIL":
            resolved_exit = 1
        else:
            resolved_exit = 0
    else:
        resolved_exit = exit_code
    summary = {"blocking": blocking, "warn": warn, "skipped": skipped}
    return Report(
        schema_version=REPORT_SCHEMA_VERSION,
        tool=tool,
        status=resolved_status,
        exit_code=resolved_exit,
        findings=tuple(findings),
        summary=summary,
        unverified=tuple(unverified),
        gates=tuple(gates) if gates is not None else None,
        steps=tuple(steps) if steps is not None else None,
        proposals=tuple(proposals) if proposals is not None else None,
        planned_files=tuple(planned_files) if planned_files is not None else None,
        extensions=tuple(extensions) if extensions is not None else None,
    )


def render_json(report: Report) -> str:
    """Render report as strictly valid JSON string."""
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def render_text(report: Report, *, notes: tuple[str, ...] = ()) -> str:
    """Render report in concise human-readable form."""
    lines = [
        f"[{report.tool}] status={report.status} exitCode={report.exit_code} "
        f"blocking={report.summary['blocking']} warn={report.summary['warn']} skipped={report.summary['skipped']}"
    ]
    if report.steps is not None:
        for step in report.steps:
            lines.append(
                f"  - step {step['step']}: {step['status']} "
                f"(exitCode={step['exitCode']}, blocking={step['blocking']}, "
                f"warn={step['warn']}, skipped={step['skipped']})"
            )
    if report.planned_files is not None:
        for item in report.planned_files:
            lines.append(f"  - file {item['path']}: {item['status']}")
    if report.extensions is not None:
        for ext in report.extensions:
            if "path" in ext and "tools" not in ext:
                label = f"{ext['name']}/{ext['tool']}" if ext.get("tool") else ext["name"]
                lines.append(f"  - ext {label}: {ext['path']}")
            else:
                tools_summary = ", ".join(tool["name"] for tool in ext.get("tools", ()))
                lines.append(f"  - ext {ext['name']}: {ext.get('description', '')} [{tools_summary}]")
    if report.gates is not None:
        for gate in report.gates:
            detail = f" ({gate['exitCode']})" if gate.get("exitCode") is not None else ""
            lines.append(f"  - gate {gate['name']}: {gate['status']}{detail}")
    if report.proposals is not None:
        for prop in report.proposals:
            lines.append(
                f"  [{prop['priority']}][tier:{prop['tier']}][{prop['action']}] "
                f"{prop['kind']} {prop['target']} - {prop['summary']}"
            )
    for item in report.findings:
        lines.append(
            f"  [{item.severity.upper()}][tier:{item.tier}][{item.action}] "
            f"{item.code} {item.file}:{item.line} - {item.message}"
        )
        lines.append(f"    fixHint: {item.fix_hint}")
    for item in report.unverified:
        lines.append(f"  [unverified] {item}")
    for note in notes:
        lines.append(f"  [note] {note}")
    return "\n".join(lines)
