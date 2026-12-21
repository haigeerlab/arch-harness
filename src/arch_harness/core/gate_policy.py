"""Pure gate exit-code evaluation and aggregation (0 / 1 / 2 / 77)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from arch_harness.core.manifest import GATE_STAGE_ORDER, MANIFEST_REL_PATH, GateSpec
from arch_harness.core.report import Finding, make_finding

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_PROTOCOL_ERROR = 2
EXIT_NA = 77


def select_gates_for_stage(
    gates: Mapping[str, GateSpec],
    stage: str | None,
) -> tuple[list[GateSpec], list[str]]:
    """Select cumulative gates up to `stage`, returning (selected, skipped_unverified_notes)."""
    if stage is None:
        return list(gates.values()), []
    target_rank = GATE_STAGE_ORDER[stage]
    selected: list[GateSpec] = []
    skipped_notes: list[str] = []
    for gate in gates.values():
        if GATE_STAGE_ORDER[gate.stage] <= target_rank:
            selected.append(gate)
        else:
            skipped_notes.append(f"gate '{gate.name}' (stage={gate.stage}) skipped at --stage {stage}")
    return selected, skipped_notes


@dataclass(frozen=True)
class GateRunInput:
    name: str
    configured_status: str
    has_command: bool
    exit_code: int | None
    timed_out: bool
    duration_ms: int = 0
    output_tail: str | None = None


def evaluate_gates(results: list[GateRunInput] | tuple[GateRunInput, ...]) -> tuple[str, int, int, list[dict[str, Any]], list[Finding]]:
    """Aggregate per-gate execution results into (status, exit_code, skipped_count, gate_records, findings)."""
    gate_records: list[dict[str, Any]] = []
    findings: list[Finding] = []
    skipped = 0
    failed = 0

    for item in results:
        if item.configured_status == "deferred" and not item.has_command:
            skipped += 1
            gate_records.append(
                {
                    "name": item.name,
                    "configuredStatus": item.configured_status,
                    "status": "SKIPPED",
                    "exitCode": None,
                    "durationMs": 0,
                }
            )
            continue

        if item.timed_out:
            failed += 1
            record: dict[str, Any] = {
                "name": item.name,
                "configuredStatus": item.configured_status,
                "status": "FAIL",
                "exitCode": None,
                "durationMs": item.duration_ms,
            }
            if item.output_tail:
                record["outputTail"] = item.output_tail
            gate_records.append(record)
            findings.append(
                make_finding(
                    "GAT_CMD_TIMEOUT",
                    MANIFEST_REL_PATH,
                    1,
                    f"Gate '{item.name}' timed out and its process group was terminated",
                    f"Optimize gates.{item.name}.command or increase --timeout before re-running",
                )
            )
            continue

        if item.exit_code == EXIT_PASS:
            gate_records.append(
                {
                    "name": item.name,
                    "configuredStatus": item.configured_status,
                    "status": "PASS",
                    "exitCode": EXIT_PASS,
                    "durationMs": item.duration_ms,
                }
            )
            continue

        if item.exit_code == EXIT_NA:
            if item.configured_status == "deferred":
                skipped += 1
                gate_records.append(
                    {
                        "name": item.name,
                        "configuredStatus": item.configured_status,
                        "status": "SKIPPED",
                        "exitCode": EXIT_NA,
                        "durationMs": item.duration_ms,
                    }
                )
            else:
                failed += 1
                record = {
                    "name": item.name,
                    "configuredStatus": item.configured_status,
                    "status": "FAIL",
                    "exitCode": EXIT_NA,
                    "durationMs": item.duration_ms,
                }
                if item.output_tail:
                    record["outputTail"] = item.output_tail
                gate_records.append(record)
                findings.append(
                    make_finding(
                        "GAT_UNEXPECTED_NA",
                        MANIFEST_REL_PATH,
                        1,
                        f"Enabled gate '{item.name}' returned exit code 77 (N/A is only allowed for deferred gates)",
                        f"Ensure gates.{item.name}.command actually runs checks and returns 0/1, or defer it via Plan approval",
                    )
                )
            continue

        failed += 1
        record = {
            "name": item.name,
            "configuredStatus": item.configured_status,
            "status": "FAIL",
            "exitCode": item.exit_code,
            "durationMs": item.duration_ms,
        }
        if item.output_tail:
            record["outputTail"] = item.output_tail
        gate_records.append(record)
        findings.append(
            make_finding(
                "GAT_CMD_FAILED",
                MANIFEST_REL_PATH,
                1,
                f"Gate '{item.name}' failed with exit code {item.exit_code}",
                f"Fix the failure reported by gates.{item.name}.command and re-run arch-harness gate --only {item.name}",
            )
        )

    if failed > 0:
        return "FAIL", EXIT_FAIL, skipped, gate_records, findings
    if len(results) > 0 and skipped == len(results):
        return "SKIPPED", EXIT_PASS, skipped, gate_records, findings
    return "PASS", EXIT_PASS, skipped, gate_records, findings
