"""Unit tests for pure zero-I/O core.test_plan_rules."""

from __future__ import annotations

from pathlib import Path
import unittest

from arch_harness.core.test_plan_rules import (
    EvidenceFileState,
    collect_referenced_evidence_paths,
    evaluate_test_plan,
    parse_test_plan_entries,
)


class TestPlanRulesTests(unittest.TestCase):
    def test_skips_fenced_code_blocks_and_non_entry_tables(self) -> None:
        doc = """# TEST-PLAN

| 类别 | 条目 | 说明 |
| --- | --- | --- |
| `In-Scope` | Core | Yes |

```markdown
| 编号 | 测试引用 | 状态 |
| --- | --- | --- |
| `FN-99` | `-` | `FAIL` |
```

| 编号 | 模块 | 测试引用 | 状态 |
| --- | --- | --- | --- |
| `FN-01` | `core` | `tests/test_core.py` | `PASS` |
"""
        entries = parse_test_plan_entries(doc)
        self.assertEqual([e.entry_id for e in entries], ["FN-01"])
        findings, unverified = evaluate_test_plan(doc, stage="final")
        self.assertEqual(findings, [])
        self.assertEqual(unverified, [])

    def test_milestone_vs_final_pending_and_passed_module_blocking(self) -> None:
        doc = """# TEST-PLAN

| 编号 | 模块 | 测试引用 | 状态 |
| --- | --- | --- | --- |
| `FN-01` | `m1-core` | `tests/m1.py` | `PASS` |
| `SC-01` | `m1-core` | `-` | `PENDING` |
| `IX-01` | `m2-extra` | `-` | `PENDING` |
| `SEC-01` | `m2-extra` | `tests/sec.py` | `FAIL` |
| `REL-01` | `m2-extra` | `tests/rel.py` | `BLOCKED` |
"""
        findings, unverified = evaluate_test_plan(
            doc,
            stage="milestone",
            passed_modules=frozenset({"m1-core"}),
        )
        summary = [(f.code, f.message) for f in findings]
        self.assertEqual(len(summary), 3)
        self.assertTrue(any("SC-01" in m and "m1-core" in m for _, m in summary))
        self.assertTrue(any("SEC-01" in m for _, m in summary))
        self.assertTrue(any("REL-01" in m for _, m in summary))
        self.assertFalse(any("IX-01" in m for _, m in summary))
        self.assertTrue(any("1 PENDING" in u for u in unverified))

        final_findings, _ = evaluate_test_plan(doc, stage="final", passed_modules=frozenset({"m1-core"}))
        self.assertEqual(len(final_findings), 4)
        self.assertTrue(any("IX-01" in f.message for f in final_findings))

    def test_reference_and_na_reason_enforcement(self) -> None:
        doc = """# TEST-PLAN

| 编号 | 模块 | 测试引用 | 状态 | 备注 |
| --- | --- | --- | --- | --- |
| `FN-01` | `core` | `-` | `PASS` | `-` |
| `FN-02` | `core` | `<tests/...>` | `PASS` | `-` |
| `SC-01` | `core` | `N/A` | `N/A` | `TBD` |
| `SC-02` | `core` | `N/A` | `N/A` | `Offline app has no auth flow` |
| `TP-01` | `core` | `tests/tp.py` | `WEIRD` | `-` |
"""
        findings, _ = evaluate_test_plan(doc, stage="final")
        by_line_code = [(f.code, f.message) for f in findings]
        self.assertTrue(any(c == "TP_REFERENCE_MISSING" and "FN-01" in m for c, m in by_line_code))
        self.assertTrue(any(c == "TP_REFERENCE_MISSING" and "FN-02" in m for c, m in by_line_code))
        self.assertTrue(any(c == "TP_REFERENCE_MISSING" and "SC-01" in m for c, m in by_line_code))
        self.assertFalse(any("SC-02" in m for _, m in by_line_code))
        self.assertTrue(any(c == "TP_ENTRY_UNRESOLVED" and "TP-01" in m for c, m in by_line_code))

    def test_media_evidence_opt_in_and_escape_rejection(self) -> None:
        doc = """# TEST-PLAN

| 场景 ID | 核心用户场景 | 模块 | 必需证据 | 状态 | 证据路径 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `S1` | 首屏 | `web` | `截图` | `PASS` | `.harness/evidence/s1.png` | `-` |
| `S2` | 动效 | `web` | `录屏` | `PASS` | `../outside.mp4` | `-` |
| `S3` | 纯CLI | `cli` | `清单` | `PASS` | `-` | `-` |
| `S4` | 空文件 | `web` | `截图` | `PASS` | `.harness/evidence/empty.png` | `-` |
| `S5` | 无媒体说明 | `cli` | `清单（无截图、无需录屏）` | `PASS` | `-` | `-` |
"""
        paths = collect_referenced_evidence_paths(doc)
        self.assertEqual(paths, (".harness/evidence/s1.png", "../outside.mp4", ".harness/evidence/empty.png"))

        # Default (verify_evidence=False) never blocks on gitignored media files
        default_findings, default_unverified = evaluate_test_plan(doc, stage="final", verify_evidence=False)
        self.assertEqual(default_findings, [])
        self.assertTrue(any("3 media evidence" in u for u in default_unverified))

        states = {
            ".harness/evidence/s1.png": EvidenceFileState(".harness/evidence/s1.png", True, 128, False),
            "../outside.mp4": EvidenceFileState("../outside.mp4", False, 0, True),
            ".harness/evidence/empty.png": EvidenceFileState(".harness/evidence/empty.png", True, 0, False),
        }
        ev_findings, _ = evaluate_test_plan(doc, stage="final", verify_evidence=True, evidence_states=states)
        self.assertEqual([f.code for f in ev_findings], ["TP_EVIDENCE_MISSING", "TP_EVIDENCE_MISSING"])
        self.assertTrue(any("S2" in f.message for f in ev_findings))
        self.assertTrue(any("S4" in f.message for f in ev_findings))

    def test_bundled_templates_parse_cleanly_without_leakage(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        l1_text = (repo_root / "src/arch_harness/templates/TEST-PLAN.template.md").read_text(encoding="utf-8")
        l1_entries = parse_test_plan_entries(l1_text)
        self.assertEqual([e.entry_id for e in l1_entries], ["FN-01", "SC-01", "IX-01", "S1", "S2"])

        fe_text = (repo_root / "extensions/ext-js-ts/templates/TEST-PLAN.template.md").read_text(encoding="utf-8")
        fe_entries = parse_test_plan_entries(fe_text)
        self.assertEqual(
            [e.entry_id for e in fe_entries],
            [
                "FN-01",
                "SC-01",
                "IX-01",
                "TP-01",
                "TP-02",
                "TP-03",
                "TP-04",
                "TP-05",
                "TP-COMPAT-01",
                "S1",
                "S2",
                "S3",
                "S4",
                "SEC-01",
                "SEC-02",
                "SEC-03",
                "REL-01",
                "REL-02",
                "REL-03",
            ],
        )


if __name__ == "__main__":
    unittest.main()
