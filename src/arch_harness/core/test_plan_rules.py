"""Pure zero-I/O verification rules for `docs/TEST-PLAN.md` at milestone/final stages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from arch_harness.core.report import Finding, make_finding

TEST_PLAN_REL_PATH = "docs/TEST-PLAN.md"

_ENTRY_ID_RE = re.compile(r"^(?:(?:FN|SC|IX|TP|SEC|REL)-[A-Z0-9-]+|S\d+)$")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_BACKTICK_SPAN_RE = re.compile(r"`([^`]+)`")
_TOKEN_SPLIT_RE = re.compile(r"[\s,，;；]+")
_MODULE_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|[A-Za-z0-9][A-Za-z0-9._-]*")

_STATUS_HEADERS = frozenset({"status", "状态", "结果状态"})
_MODULE_HEADERS = frozenset({"module", "模块"})
_REF_HEADERS = frozenset(
    {
        "测试引用",
        "test ref",
        "test reference",
        "测试引用 / n/a 理由",
        "测试引用 / na 理由",
    }
)
_EVIDENCE_REQ_HEADERS = frozenset({"必需证据", "required evidence"})
_EVIDENCE_PATH_HEADERS = frozenset({"证据路径", "evidence path"})
_NOTE_HEADERS = frozenset({"备注", "备注 / 理由", "reason", "notes", "理由"})

_VALID_STATUSES = frozenset({"PASS", "N/A", "PENDING", "FAIL", "BLOCKED"})
_PLACEHOLDER_VALUES = frozenset({"", "-", "—", "–", "tbd", "todo", "n/a", "na"})
_MEDIA_REQ_TOKENS = ("截图", "录屏", "screenshot", "video")
_MEDIA_NEGATED_RE = re.compile(r"(?:无|无需|不需|不需要|免|no\s+|without\s+)(?:截图|录屏|screenshot|video)", re.IGNORECASE)


def _cell_requires_media(raw_cell: str) -> bool:
    if not raw_cell:
        return False
    stripped = _MEDIA_NEGATED_RE.sub("", raw_cell.lower())
    return any(tok in stripped for tok in _MEDIA_REQ_TOKENS)


@dataclass(frozen=True)
class EvidenceFileState:
    path: str
    exists: bool
    size_bytes: int
    escaped: bool = False


@dataclass(frozen=True)
class TestPlanEntry:
    entry_id: str
    line: int
    status: str
    modules: tuple[str, ...]
    ref_text: str | None
    note_text: str | None
    has_ref_col: bool
    requires_media: bool
    evidence_paths: tuple[str, ...]


def _split_row(raw_line: str) -> list[str]:
    stripped = raw_line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _normalize_header(cell: str) -> str:
    cleaned = cell.strip().strip("`* ").lower()
    # Strip trailing parenthetical annotations like "(commitSha)"
    cleaned = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(bool(cell) and set(cell) <= set("-: ") for cell in cells)


def _strip_ticks(value: str) -> str:
    return value.strip().strip("`").strip()


def _is_placeholder(value: str | None) -> bool:
    if value is None:
        return True
    cleaned = _strip_ticks(value)
    lowered = cleaned.lower()
    if lowered in _PLACEHOLDER_VALUES:
        return True
    if cleaned.startswith("<") and cleaned.endswith(">"):
        return True
    return False


def _is_valid_na_reason(value: str | None) -> bool:
    return not _is_placeholder(value)


def _parse_modules(raw_cell: str | None) -> tuple[str, ...]:
    if raw_cell is None:
        return ()
    cleaned = raw_cell.strip()
    if _is_placeholder(cleaned):
        return ()
    items: list[str] = []
    for part in _TOKEN_SPLIT_RE.split(cleaned):
        token = _strip_ticks(part)
        if not token or _is_placeholder(token):
            continue
        if _MODULE_ID_RE.fullmatch(token):
            items.append(token)
    return tuple(items)


def _extract_evidence_paths(raw_cell: str | None) -> tuple[str, ...]:
    if raw_cell is None:
        return ()
    cleaned = raw_cell.strip()
    if _is_placeholder(cleaned):
        return ()
    span_matches = [m.strip() for m in _BACKTICK_SPAN_RE.findall(cleaned) if m.strip()]
    if span_matches:
        candidates = span_matches
    else:
        candidates = [tok.strip() for tok in _TOKEN_SPLIT_RE.split(cleaned) if tok.strip()]
    paths: list[str] = []
    for item in candidates:
        # Drop trailing "(commitSha)" style suffixes on a path token.
        token = re.sub(r"[（(][^）)]*[）)]$", "", item).strip()
        if not token or _is_placeholder(token):
            continue
        paths.append(token)
    return tuple(paths)


def _find_col(headers: list[str], candidates: frozenset[str]) -> int | None:
    for idx, header in enumerate(headers):
        if header in candidates:
            return idx
    return None


def parse_test_plan_entries(text: str) -> list[TestPlanEntry]:
    """Parse whitelisted TEST-PLAN rows from Markdown tables with an explicit Status column."""
    entries: list[TestPlanEntry] = []
    in_fence = False
    in_table = False
    col_map: dict[str, int | None] | None = None

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if _FENCE_RE.match(raw_line):
            in_fence = not in_fence
            in_table = False
            col_map = None
            continue
        if in_fence:
            continue

        stripped = raw_line.strip()
        if not stripped.startswith("|"):
            in_table = False
            col_map = None
            continue

        cells = _split_row(stripped)
        if _is_separator_row(cells):
            continue

        if not in_table:
            in_table = True
            headers = [_normalize_header(c) for c in cells]
            status_col = _find_col(headers, _STATUS_HEADERS)
            if status_col is None:
                col_map = None
                continue
            col_map = {
                "status": status_col,
                "module": _find_col(headers, _MODULE_HEADERS),
                "ref": _find_col(headers, _REF_HEADERS),
                "evidence_req": _find_col(headers, _EVIDENCE_REQ_HEADERS),
                "evidence_path": _find_col(headers, _EVIDENCE_PATH_HEADERS),
                "note": _find_col(headers, _NOTE_HEADERS),
            }
            continue

        if col_map is None or not cells:
            continue

        entry_id = _strip_ticks(cells[0])
        if not _ENTRY_ID_RE.fullmatch(entry_id):
            continue

        status_col = col_map["status"]
        assert status_col is not None
        status = _strip_ticks(cells[status_col]).upper() if status_col < len(cells) else ""

        def _cell(key: str) -> str | None:
            idx = col_map[key] if col_map is not None else None
            if idx is None or idx >= len(cells):
                return None
            return cells[idx]

        requires_media = _cell_requires_media(_cell("evidence_req") or "")

        entries.append(
            TestPlanEntry(
                entry_id=entry_id,
                line=line_no,
                status=status,
                modules=_parse_modules(_cell("module")),
                ref_text=_cell("ref"),
                note_text=_cell("note"),
                has_ref_col=col_map["ref"] is not None,
                requires_media=requires_media,
                evidence_paths=_extract_evidence_paths(_cell("evidence_path")),
            )
        )

    return entries


def collect_referenced_evidence_paths(text: str) -> tuple[str, ...]:
    """Return all unique evidence paths referenced by media-requiring PASS entries."""
    seen: set[str] = set()
    ordered: list[str] = []
    for entry in parse_test_plan_entries(text):
        if entry.status == "PASS" and entry.requires_media:
            for path in entry.evidence_paths:
                if path not in seen:
                    seen.add(path)
                    ordered.append(path)
    return tuple(ordered)


def evaluate_test_plan(
    text: str,
    *,
    stage: str,
    passed_modules: frozenset[str] = frozenset(),
    verify_evidence: bool = False,
    evidence_states: Mapping[str, EvidenceFileState] | None = None,
) -> tuple[list[Finding], list[str]]:
    """Evaluate TEST-PLAN text for `milestone` or `final` stage."""
    return evaluate_test_plan_entries(
        parse_test_plan_entries(text),
        stage=stage,
        passed_modules=passed_modules,
        verify_evidence=verify_evidence,
        evidence_states=evidence_states,
    )


def evaluate_test_plan_entries(
    entries: list[TestPlanEntry],
    *,
    stage: str,
    passed_modules: frozenset[str] = frozenset(),
    verify_evidence: bool = False,
    evidence_states: Mapping[str, EvidenceFileState] | None = None,
) -> tuple[list[Finding], list[str]]:
    """Apply the plan rules to already parsed entries."""
    findings: list[Finding] = []
    unverified: list[str] = []
    deferred_pending = 0
    unverified_media = 0

    for entry in entries:
        if entry.status not in _VALID_STATUSES:
            findings.append(
                make_finding(
                    "TP_ENTRY_UNRESOLVED",
                    TEST_PLAN_REL_PATH,
                    entry.line,
                    f"TEST-PLAN entry '{entry.entry_id}' has invalid status '{entry.status}'",
                    f"Set '{entry.entry_id}' status in {TEST_PLAN_REL_PATH} to PASS, N/A, PENDING, FAIL, or BLOCKED",
                )
            )
            continue

        if entry.status in ("FAIL", "BLOCKED"):
            findings.append(
                make_finding(
                    "TP_ENTRY_UNRESOLVED",
                    TEST_PLAN_REL_PATH,
                    entry.line,
                    f"TEST-PLAN entry '{entry.entry_id}' is {entry.status} at --stage {stage}",
                    f"Resolve '{entry.entry_id}' and update its status with real test evidence before {stage} signoff",
                )
            )
            continue

        if entry.status == "PENDING":
            if stage == "final":
                findings.append(
                    make_finding(
                        "TP_ENTRY_UNRESOLVED",
                        TEST_PLAN_REL_PATH,
                        entry.line,
                        f"TEST-PLAN entry '{entry.entry_id}' is still PENDING at --stage final",
                        f"Execute and verify '{entry.entry_id}' or mark N/A with an explicit reason in {TEST_PLAN_REL_PATH}",
                    )
                )
            elif any(mod in passed_modules for mod in entry.modules):
                matched = ", ".join(mod for mod in entry.modules if mod in passed_modules)
                findings.append(
                    make_finding(
                        "TP_ENTRY_UNRESOLVED",
                        TEST_PLAN_REL_PATH,
                        entry.line,
                        f"TEST-PLAN entry '{entry.entry_id}' is PENDING although module(s) {matched} are PASS",
                        f"Verify '{entry.entry_id}' for completed module(s) {matched} before closing the milestone",
                    )
                )
            else:
                deferred_pending += 1
            continue

        if entry.status == "PASS":
            if entry.has_ref_col and _is_placeholder(entry.ref_text):
                findings.append(
                    make_finding(
                        "TP_REFERENCE_MISSING",
                        TEST_PLAN_REL_PATH,
                        entry.line,
                        f"TEST-PLAN PASS entry '{entry.entry_id}' is missing a concrete test reference",
                        f"Add a real test path or runner reference for '{entry.entry_id}' in {TEST_PLAN_REL_PATH}",
                    )
                )
            if entry.requires_media:
                if not verify_evidence:
                    unverified_media += 1
                else:
                    states = evidence_states or {}
                    valid_media = any(
                        (st := states.get(path)) is not None
                        and st.exists
                        and not st.escaped
                        and st.size_bytes > 0
                        for path in entry.evidence_paths
                    )
                    if not valid_media:
                        detail = (
                            "no evidence path declared"
                            if not entry.evidence_paths
                            else "declared evidence file missing, empty, or escaping repo root"
                        )
                        findings.append(
                            make_finding(
                                "TP_EVIDENCE_MISSING",
                                TEST_PLAN_REL_PATH,
                                entry.line,
                                f"TEST-PLAN entry '{entry.entry_id}' requires media evidence: {detail}",
                                f"Capture non-empty in-repo screenshot/video evidence for '{entry.entry_id}' and update its path",
                            )
                        )
            continue

        if entry.status == "N/A":
            if not _is_valid_na_reason(entry.ref_text) and not _is_valid_na_reason(entry.note_text):
                findings.append(
                    make_finding(
                        "TP_REFERENCE_MISSING",
                        TEST_PLAN_REL_PATH,
                        entry.line,
                        f"TEST-PLAN N/A entry '{entry.entry_id}' is missing an explicit reason",
                        f"Document why '{entry.entry_id}' is N/A in the test reference or notes column",
                    )
                )

    if deferred_pending > 0:
        unverified.append(
            f"{deferred_pending} PENDING TEST-PLAN entry(ies) skipped for unstarted modules at --stage {stage}"
        )
    if unverified_media > 0:
        unverified.append(
            f"{unverified_media} media evidence entry(ies) not verified on disk (pass --verify-evidence locally)"
        )
    return findings, unverified
