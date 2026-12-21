"""Pure floor rules: unified diff parsing, tier-A guards, suppressions, secrets, and heuristics."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any

from arch_harness.core.manifest import (
    DEFAULT_GATE_STAGE,
    GATE_STAGE_ORDER,
    MANIFEST_REL_PATH,
    Manifest,
    is_protected_pattern_wildcard,
    protected_path_matches,
)
from arch_harness.core.report import Finding, make_finding

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# Language suppression patterns mapped by lowercase file suffix.
_JS_TS_SUPPRESSION = re.compile(
    r"(?://|/\*|\*)\s*(?:@ts-ignore|@ts-expect-error|@ts-nocheck|"
    r"eslint-disable(?:-next-line|-line)?|v8\s+ignore|istanbul\s+ignore)"
)
_PY_SUPPRESSION = re.compile(r"(?:^|[\s;])#\s*(?:noqa\b|type:\s*ignore\b)")
_PHP_SUPPRESSION = re.compile(
    r"(?://|/\*|\*|#)\s*(?:@phpstan-ignore(?:-next-line|-line)?|@psalm-suppress)"
)
_RS_SUPPRESSION = re.compile(r"#!?\s*\[\s*allow\s*\(")
_CS_SUPPRESSION = re.compile(r"^\s*#pragma\s+warning\s+disable\b")
_GD_SUPPRESSION = re.compile(r"@warning_ignore\s*\(")
_GO_SUPPRESSION = re.compile(r"(?://|/\*|\*)\s*nolint\b")

_SUPPRESSION_PATTERNS: dict[str, re.Pattern[str]] = {
    ".ts": _JS_TS_SUPPRESSION,
    ".tsx": _JS_TS_SUPPRESSION,
    ".mts": _JS_TS_SUPPRESSION,
    ".cts": _JS_TS_SUPPRESSION,
    ".js": _JS_TS_SUPPRESSION,
    ".jsx": _JS_TS_SUPPRESSION,
    ".mjs": _JS_TS_SUPPRESSION,
    ".cjs": _JS_TS_SUPPRESSION,
    ".py": _PY_SUPPRESSION,
    ".php": _PHP_SUPPRESSION,
    ".rs": _RS_SUPPRESSION,
    ".cs": _CS_SUPPRESSION,
    ".gd": _GD_SUPPRESSION,
    ".go": _GO_SUPPRESSION,
}

# High-confidence secret detectors (output is strictly masked).
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS Access Key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub Token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("OpenAI/Stripe-style API Key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("Private Key Header", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    (
        "Credential Assignment",
        re.compile(
            r"""(?i)\b(?:api_?key|secret_?key|access_?token|private_?key|client_?secret)\b"""
            r"""\s*[:=]\s*["']([^"'\s]{16,})["']"""
        ),
    ),
)

_PLACEHOLDER_MARKERS = (
    "example",
    "placeholder",
    "changeme",
    "your_",
    "your-",
    "dummy",
    "sample",
    "fake",
    "mock",
    "xxxx",
    "0000",
    "redacted",
    "<",
    ">",
)

_TODO_COMMENT_RE = re.compile(r"(?://|#|/\*|\*|--)\s*(?:TODO|FIXME)\s*:")
_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
_EMPTY_EXCEPT_PASS_RE = re.compile(r"\bexcept\b[^:\n]*:\s*pass\b")
_EMPTY_BLOCK_CODE_SUFFIXES = frozenset(_SUPPRESSION_PATTERNS.keys()) | frozenset(
    {".java", ".kt", ".swift", ".c", ".cc", ".cpp", ".h", ".hpp", ".rb"}
)


@dataclass(frozen=True)
class AddedLine:
    file: str
    line: int
    text: str


@dataclass(frozen=True)
class DiffData:
    touched_paths: tuple[str, ...]
    added_lines: tuple[AddedLine, ...]
    created_paths: tuple[str, ...] = ()


def _suffix_of(path: str) -> str:
    idx = path.rfind(".")
    if idx == -1 or idx < path.rfind("/"):
        return ""
    return path[idx:].lower()


def _strip_diff_prefix(raw: str) -> str:
    if raw.startswith("a/") or raw.startswith("b/"):
        return raw[2:]
    return raw


def parse_unified_diff(diff_text: str) -> DiffData:
    """Parse `git diff --unified=0 --find-renames` handling create, rename, delete, and binary hunks."""
    touched: set[str] = set()
    created: set[str] = set()
    non_created: set[str] = set()
    added: list[AddedLine] = []

    current_old: str | None = None
    current_new: str | None = None
    in_hunk = False
    is_new_file = False
    is_symlink_create = False
    is_renamed = False
    is_deleted = False
    is_binary = False
    new_line_no: int | None = None

    def flush_current() -> None:
        if current_old is None and current_new is None:
            return
        if is_new_file and not is_deleted and not is_renamed and not is_symlink_create and current_new is not None:
            created.add(current_new)
        else:
            if current_old is not None:
                non_created.add(current_old)
            if current_new is not None:
                non_created.add(current_new)

    for raw_line in diff_text.splitlines():
        header_match = _DIFF_HEADER_RE.match(raw_line)
        if header_match:
            flush_current()
            current_old = header_match.group(1)
            current_new = header_match.group(2)
            touched.add(current_old)
            touched.add(current_new)
            in_hunk = False
            is_new_file = False
            is_symlink_create = False
            is_renamed = False
            is_deleted = False
            is_binary = False
            new_line_no = None
            continue

        if not in_hunk:
            if raw_line.startswith("new file mode "):
                mode = raw_line[len("new file mode ") :].strip()
                if mode in ("100644", "100755"):
                    is_new_file = True
                else:
                    is_new_file = False
                    is_symlink_create = True
                    if current_new is not None:
                        non_created.add(current_new)
                continue

            if raw_line.startswith("rename from ") or raw_line.startswith("copy from "):
                is_renamed = True
                prefix_len = len("rename from ") if raw_line.startswith("rename from ") else len("copy from ")
                old_path = raw_line[prefix_len:].strip()
                if old_path:
                    current_old = old_path
                    touched.add(old_path)
                    non_created.add(old_path)
                continue

            if raw_line.startswith("rename to ") or raw_line.startswith("copy to "):
                is_renamed = True
                prefix_len = len("rename to ") if raw_line.startswith("rename to ") else len("copy to ")
                new_path = raw_line[prefix_len:].strip()
                if new_path:
                    current_new = new_path
                    touched.add(new_path)
                    non_created.add(new_path)
                continue

            if raw_line.startswith("deleted file mode "):
                is_deleted = True
                new_line_no = None
                if current_old is not None:
                    non_created.add(current_old)
                if current_new is not None:
                    non_created.add(current_new)
                continue

            if raw_line.startswith("Binary files ") and raw_line.endswith(" differ"):
                is_binary = True
                new_line_no = None
                continue

            if raw_line == "GIT binary patch":
                is_binary = True
                new_line_no = None
                continue

            if raw_line.startswith("--- "):
                target = raw_line[4:].strip()
                if target == "/dev/null":
                    if not is_deleted and not is_renamed and not is_symlink_create:
                        is_new_file = True
                else:
                    old_path = _strip_diff_prefix(target)
                    current_old = old_path
                    touched.add(old_path)
                    non_created.add(old_path)
                continue

            if raw_line.startswith("+++ "):
                target = raw_line[4:].strip()
                if target == "/dev/null":
                    is_deleted = True
                    if current_old is not None:
                        non_created.add(current_old)
                    current_new = None
                    new_line_no = None
                else:
                    new_path = _strip_diff_prefix(target)
                    current_new = new_path
                    touched.add(new_path)
                continue

        hunk_match = _HUNK_HEADER_RE.match(raw_line)
        if hunk_match:
            in_hunk = True
            if not is_deleted and not is_binary and current_new is not None:
                new_line_no = int(hunk_match.group(1))
            else:
                new_line_no = None
            continue

        if is_deleted or is_binary or new_line_no is None or current_new is None:
            continue

        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            added.append(AddedLine(file=current_new, line=new_line_no, text=raw_line[1:]))
            new_line_no += 1
        elif raw_line.startswith(" "):
            new_line_no += 1

    flush_current()
    return DiffData(
        touched_paths=tuple(sorted(touched)),
        added_lines=tuple(added),
        created_paths=tuple(sorted(created - non_created)),
    )


def mask_secret(value: str) -> str:
    """Return a non-reversible masked representation of a suspected secret."""
    if len(value) <= 6:
        return "***"
    return f"{value[:2]}***{value[-2:]}"


_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
    r".*?"
    r"(?:-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----|\Z)",
    re.DOTALL,
)


def redact_text_secrets(text: str) -> str:
    """Mask suspected hardcoded secrets inside arbitrary text (F06 helper)."""
    result = _PEM_BLOCK_RE.sub("[REDACTED PRIVATE KEY]", text)
    for label, secret_re in _SECRET_PATTERNS:
        def _replace(match: re.Match[str], _label: str = label) -> str:
            token = match.group(1) if match.lastindex else match.group(0)
            if _label == "Credential Assignment" and _is_placeholder(token):
                return match.group(0)
            masked = mask_secret(token)
            if match.lastindex:
                start, end = match.span(1)
                whole_start = match.start(0)
                return match.group(0)[: start - whole_start] + masked + match.group(0)[end - whole_start :]
            return masked

        result = secret_re.sub(_replace, result)
    return result


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _index_exemptions(raw_exemptions: Any) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(raw_exemptions, list):
        return result
    for item in raw_exemptions:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            result[item["id"]] = item
    return result


def evaluate_manifest_change(base_raw: Any, current_raw: Any) -> list[Finding]:
    """Classify .harness/manifest.json changes into Tier A (blocking) vs Tier B (allowed)."""
    if base_raw is None:
        return []
    if not isinstance(base_raw, dict) or not isinstance(current_raw, dict):
        return [
            make_finding(
                "FLR_PROTECTED_PATH_TOUCHED",
                MANIFEST_REL_PATH,
                1,
                "Unable to verify field-level manifest permissions (non-object base or current manifest)",
                "Stop and ask a human to review the .harness/manifest.json change before proceeding",
            )
        ]

    violations: list[str] = []

    if base_raw.get("schemaVersion") != current_raw.get("schemaVersion"):
        violations.append(
            f"schemaVersion changed ({base_raw.get('schemaVersion')!r} -> {current_raw.get('schemaVersion')!r})"
        )

    if base_raw.get("protectedPaths") != current_raw.get("protectedPaths"):
        violations.append("protectedPaths modified")

    base_gates = base_raw.get("gates") if isinstance(base_raw.get("gates"), dict) else {}
    curr_gates = current_raw.get("gates") if isinstance(current_raw.get("gates"), dict) else {}
    for gate_name, base_gate in base_gates.items():
        if gate_name not in curr_gates:
            violations.append(f"existing gate '{gate_name}' deleted")
            continue
        curr_gate = curr_gates[gate_name]
        if isinstance(base_gate, dict) and isinstance(curr_gate, dict):
            base_stage = base_gate.get("stage", DEFAULT_GATE_STAGE)
            curr_stage = curr_gate.get("stage", DEFAULT_GATE_STAGE)
            if not isinstance(curr_stage, str) or curr_stage not in GATE_STAGE_ORDER:
                violations.append(f"gate '{gate_name}' stage changed to invalid value {curr_stage!r}")
            elif (
                not isinstance(base_stage, str)
                or base_stage not in GATE_STAGE_ORDER
                or GATE_STAGE_ORDER[curr_stage] > GATE_STAGE_ORDER[base_stage]
            ):
                violations.append(f"gate '{gate_name}' stage widened ({base_stage} -> {curr_stage})")
            if base_gate.get("status") == "enabled" and curr_gate.get("status") == "deferred":
                violations.append(f"gate '{gate_name}' downgraded from enabled to deferred")
            elif (
                base_gate.get("status") == "enabled"
                and curr_gate.get("status") == "enabled"
                and base_gate.get("command") != curr_gate.get("command")
            ):
                violations.append(f"enabled gate '{gate_name}' command modified")

    base_ex = _index_exemptions(base_raw.get("exemptions"))
    curr_ex = _index_exemptions(current_raw.get("exemptions"))
    for ex_id, curr_item in curr_ex.items():
        if ex_id not in base_ex:
            violations.append(f"new exemption '{ex_id}' added")
            continue
        base_item = base_ex[ex_id]
        if curr_item.get("rule") != base_item.get("rule"):
            violations.append(f"exemption '{ex_id}' rule changed")
        if curr_item.get("path") != base_item.get("path"):
            violations.append(f"exemption '{ex_id}' path changed")
        base_exp = base_item.get("expires")
        curr_exp = curr_item.get("expires")
        if isinstance(base_exp, str) and isinstance(curr_exp, str):
            try:
                if datetime.date.fromisoformat(curr_exp) > datetime.date.fromisoformat(base_exp):
                    violations.append(f"exemption '{ex_id}' expires extended ({base_exp} -> {curr_exp})")
            except ValueError:
                violations.append(f"exemption '{ex_id}' expires malformed")
        base_max = base_item.get("targetMax")
        curr_max = curr_item.get("targetMax")
        if type(base_max) is int and type(curr_max) is int and curr_max > base_max:
            violations.append(f"exemption '{ex_id}' targetMax widened ({base_max} -> {curr_max})")

    if not violations:
        return []

    return [
        make_finding(
            "FLR_PROTECTED_PATH_TOUCHED",
            MANIFEST_REL_PATH,
            1,
            "Tier-A manifest field change detected: " + "; ".join(violations),
            "Revert Tier-A changes in .harness/manifest.json or stop and obtain explicit human approval",
        )
    ]


def evaluate_floor(
    manifest: Manifest,
    diff: DiffData,
    *,
    base_manifest_raw: Any = None,
    current_manifest_raw: Any = None,
) -> list[Finding]:
    """Run all M1 high-confidence text/diff floor checks."""
    findings: list[Finding] = []
    protected_patterns = manifest.protected_paths
    created_set = set(diff.created_paths)
    manifest_touched = False

    for path in diff.touched_paths:
        if path == MANIFEST_REL_PATH:
            manifest_touched = True
            continue
        matched_patterns = [pat for pat in protected_patterns if protected_path_matches(path, pat)]
        if matched_patterns:
            # Allow brand-new creation of exact single files (e.g., initial CONSTRAINTS.md),
            # but always block any change/creation matching directory prefixes or filename globs.
            if path in created_set and not any(is_protected_pattern_wildcard(pat) for pat in matched_patterns):
                continue
            findings.append(
                make_finding(
                    "FLR_PROTECTED_PATH_TOUCHED",
                    path,
                    1,
                    f"Protected Tier-A file '{path}' was modified",
                    f"Stop and ask a human to approve changes to '{path}' before merging",
                )
            )

    if manifest_touched:
        findings.extend(evaluate_manifest_change(base_manifest_raw, current_manifest_raw))

    for added in diff.added_lines:
        suffix = _suffix_of(added.file)
        sup_pattern = _SUPPRESSION_PATTERNS.get(suffix)
        if sup_pattern is not None and sup_pattern.search(added.text):
            findings.append(
                make_finding(
                    "FLR_SUPPRESSION_ADDED",
                    added.file,
                    added.line,
                    f"Lint/type/coverage suppression comment added in '{added.file}'",
                    "Remove the suppression comment and fix the underlying violation instead",
                )
            )

        for label, secret_re in _SECRET_PATTERNS:
            match = secret_re.search(added.text)
            if not match:
                continue
            token = match.group(1) if match.lastindex else match.group(0)
            if label == "Credential Assignment" and _is_placeholder(token):
                continue
            masked = mask_secret(token)
            findings.append(
                make_finding(
                    "FLR_SECRET_SUSPECT",
                    added.file,
                    added.line,
                    f"Suspected hardcoded secret ({label}: {masked})",
                    "Remove the secret literal, rotate it if real, and load it from environment or a secret store",
                )
            )
            break

        if _TODO_COMMENT_RE.search(added.text):
            findings.append(
                make_finding(
                    "FLR_TODO_ADDED",
                    added.file,
                    added.line,
                    "New TODO/FIXME comment added",
                    "Resolve the item now or link it to a tracked issue/plan task",
                )
            )

        if suffix in _EMPTY_BLOCK_CODE_SUFFIXES and (
            _EMPTY_CATCH_RE.search(added.text) or _EMPTY_EXCEPT_PASS_RE.search(added.text)
        ):
            findings.append(
                make_finding(
                    "FLR_EMPTY_BLOCK_SUSPECT",
                    added.file,
                    added.line,
                    "Suspected empty exception handler added",
                    "Handle, log, or rethrow the error explicitly instead of swallowing it",
                )
            )

    return findings
