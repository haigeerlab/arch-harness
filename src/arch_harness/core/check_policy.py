"""Pure aggregation policy for `arch-harness check` (zero I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from arch_harness.core.report import Finding, Report, build_report


@dataclass(frozen=True)
class StepOutcome:
    step: str
    status: str
    exit_code: int
    findings: tuple[Finding, ...] = ()
    skipped: int = 0
    unverified: tuple[str, ...] = ()
    gates: tuple[dict[str, Any], ...] | None = None


def aggregate_check(outcomes: Sequence[StepOutcome]) -> Report:
    """Aggregate multiple harness step outcomes with priority PROTOCOL_ERROR > FAIL > PASS."""
    all_findings: list[Finding] = []
    all_unverified: list[str] = []
    total_skipped = 0
    last_gates: tuple[dict[str, Any], ...] | None = None
    steps: list[dict[str, Any]] = []

    has_protocol_error = False
    has_fail = False

    for outcome in outcomes:
        all_findings.extend(outcome.findings)
        all_unverified.extend(outcome.unverified)
        total_skipped += outcome.skipped
        if outcome.gates is not None:
            last_gates = outcome.gates
        blocking = sum(1 for item in outcome.findings if item.severity == "blocking")
        warn = sum(1 for item in outcome.findings if item.severity == "warn")
        steps.append(
            {
                "step": outcome.step,
                "status": outcome.status,
                "exitCode": outcome.exit_code,
                "blocking": blocking,
                "warn": warn,
                "skipped": outcome.skipped,
            }
        )
        if outcome.status == "PROTOCOL_ERROR" or outcome.exit_code == 2:
            has_protocol_error = True
        elif outcome.status == "FAIL" or outcome.exit_code == 1 or blocking > 0:
            has_fail = True

    if has_protocol_error:
        top_status = "PROTOCOL_ERROR"
        top_exit = 2
    elif has_fail:
        top_status = "FAIL"
        top_exit = 1
    else:
        top_status = "PASS"
        top_exit = 0

    return build_report(
        "check",
        all_findings,
        status=top_status,
        exit_code=top_exit,
        skipped=total_skipped,
        unverified=all_unverified,
        gates=last_gates,
        steps=steps,
    )
