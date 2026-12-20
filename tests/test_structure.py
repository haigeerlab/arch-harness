"""Tests for core.structure_rules, adapters.fs_scan symlink defense, and pure PHP fixture."""

from __future__ import annotations

import datetime
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from arch_harness.adapters.fs_scan import safe_resolve_within, scan_structure
from arch_harness.core.manifest import parse_manifest
from arch_harness.core.structure_rules import count_effective_lines, evaluate_structure

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _load_manifest(repo: Path):
    data = json.loads((repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
    manifest, errors = parse_manifest(data)
    assert manifest is not None and not errors, errors
    return manifest


class StructureTests(unittest.TestCase):
    def test_count_effective_lines_skips_blanks_and_single_line_comments(self) -> None:
        sample = "\n".join(
            [
                "",
                "  // slash comment",
                "# hash comment",
                "-- sql comment",
                "code_line_1()",
                "   ",
                "code_line_2()",
            ]
        )
        self.assertEqual(count_effective_lines(sample), 2)

    def test_pure_php_fixture_passes_zero_js_coupling(self) -> None:
        php_repo = FIXTURES / "php_sample"
        manifest = _load_manifest(php_repo)
        snapshot = scan_structure(php_repo, manifest)
        findings = evaluate_structure(manifest, snapshot, today=datetime.date(2026, 12, 20))
        self.assertEqual(findings, [])

    def test_single_repo_skips_subdirectory_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            (repo / "extra_dir").mkdir()
            manifest = _load_manifest(repo)
            snapshot = scan_structure(repo, manifest)
            self.assertEqual(snapshot.discovered_units, ())
            self.assertEqual(evaluate_structure(manifest, snapshot, today=datetime.date(2026, 12, 20)), [])

    def test_workspace_unregistered_ghost_cache_exclusion_and_gate_promotion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "workspace_sample", repo, dirs_exist_ok=True)
            # Should be flagged as unregistered
            (repo / "packages" / "extra").mkdir()
            # Should be ignored (hidden & cache dir)
            (repo / "packages" / ".hidden").mkdir()
            (repo / "packages" / "node_modules").mkdir()
            # Remove registered unit to trigger ghost unit
            shutil.rmtree(repo / "apps" / "cli")
            # Mark module PASS in spec/CAPABILITY-MAP.md to trigger gate promotion
            (repo / "spec").mkdir()
            (repo / "spec" / "CAPABILITY-MAP.md").write_text(
                "| Module | Status |\n|---|---|\n| `cli` | PASS |\n",
                encoding="utf-8",
            )
            manifest = _load_manifest(repo)
            snapshot = scan_structure(repo, manifest)
            findings = evaluate_structure(manifest, snapshot, today=datetime.date(2026, 12, 20))
            codes = {f.code for f in findings}
            self.assertIn("STR_UNIT_UNREGISTERED", codes)
            self.assertIn("STR_GHOST_UNIT", codes)
            self.assertIn("STR_GATE_PROMOTION_REQUIRED", codes)
            self.assertNotIn("packages/.hidden", {f.file for f in findings})
            self.assertNotIn("packages/node_modules", {f.file for f in findings})

    def test_doc_budgets_and_broken_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            (repo / "AGENTS.md").write_text(
                "\n".join(["[broken](./missing.md)"] + [f"line {i}" for i in range(105)]),
                encoding="utf-8",
            )
            (repo / "CONSTRAINTS.md").write_text(
                "\n".join(f"- F{i:02d} rule {i}" for i in range(1, 17)),
                encoding="utf-8",
            )
            manifest = _load_manifest(repo)
            snapshot = scan_structure(repo, manifest)
            findings = evaluate_structure(manifest, snapshot, today=datetime.date(2026, 12, 20))
            codes = {f.code for f in findings}
            self.assertIn("STR_DOC_BUDGET_EXCEEDED", codes)
            self.assertIn("STR_DOC_LINK_BROKEN", codes)
            budget_msgs = [f.message for f in findings if f.code == "STR_DOC_BUDGET_EXCEEDED"]
            self.assertTrue(any("AGENTS.md" in m for m in budget_msgs))
            self.assertTrue(any("16 rules" in m for m in budget_msgs))

    def test_exemptions_expired_target_met_missing_and_unknown_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "workspace_sample", repo, dirs_exist_ok=True)
            (repo / "packages" / "core" / "small.py").write_text("# comment\nx = 1\ny = 2\n", encoding="utf-8")
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["exemptions"] = [
                {
                    "id": "EX-EXP",
                    "rule": "max-lines",
                    "path": "packages/core/small.py",
                    "targetMax": 1,
                    "expires": "2026-12-01",
                    "reason": "Expired test",
                },
                {
                    "id": "EX-MET",
                    "rule": "max-lines",
                    "path": "packages/core/small.py",
                    "targetMax": 5,
                    "expires": "2027-06-01",
                    "reason": "Already under limit",
                },
                {
                    "id": "EX-MISS",
                    "rule": "max-lines",
                    "path": "packages/core/deleted.py",
                    "targetMax": 5,
                    "expires": "2027-06-01",
                    "reason": "Deleted file",
                },
                {
                    "id": "EX-UNK",
                    "rule": "unknown-rule",
                    "path": "packages/core/small.py",
                    "expires": "2027-06-01",
                    "reason": "Fail closed check",
                },
            ]
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            manifest = _load_manifest(repo)
            snapshot = scan_structure(repo, manifest)
            findings = evaluate_structure(manifest, snapshot, today=datetime.date(2026, 12, 20))
            by_code = {f.code: f for f in findings}
            self.assertIn("STR_EXEMPTION_EXPIRED", by_code)
            self.assertIn("STR_EXEMPTION_TARGET_MET", by_code)
            self.assertIn("STR_EXEMPTION_TARGET_MISSING", by_code)
            self.assertIn("STR_EXEMPTION_RULE_UNKNOWN", by_code)
            self.assertEqual(by_code["STR_EXEMPTION_RULE_UNKNOWN"].tier, "A")
            self.assertEqual(by_code["STR_EXEMPTION_RULE_UNKNOWN"].action, "STOP_AND_ASK_HUMAN")
            self.assertNotIn("EX-MISS", by_code["STR_EXEMPTION_TARGET_MET"].message)

    def test_parse_passed_modules_uses_status_column_only(self) -> None:
        from arch_harness.core.structure_rules import parse_passed_modules

        table = "\n".join(
            [
                "| Module | Status | Notes |",
                "|---|---|---|",
                "| `alpha` | IN_PROGRESS | Waiting for beta to PASS |",
                "| `beta` | PASS | Done |",
                "| `gamma` | PENDING | N/A |",
            ]
        )
        self.assertEqual(parse_passed_modules(table), frozenset({"beta"}))

    def test_parse_passed_modules_handles_index_column_and_chinese_headers(self) -> None:
        from arch_harness.core.structure_rules import parse_passed_modules

        table = "\n".join(
            [
                "| # | 模块 ID | 职责 | 当前状态 |",
                "|---|---|---|---|",
                "| 1 | `day0-scaffold` | 骨架与硬轨 | `PASS` |",
                "| 2 | `web-shell` | 访客端 | `FAIL` |",
            ]
        )
        self.assertEqual(parse_passed_modules(table), frozenset({"day0-scaffold"}))

    def test_symlink_escape_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_root, tempfile.TemporaryDirectory() as outside:
            repo = Path(tmp_root)
            outside_file = Path(outside) / "secret.txt"
            outside_file.write_text("secret\n", encoding="utf-8")
            link = repo / "escape.txt"
            link.symlink_to(outside_file)
            self.assertIsNone(safe_resolve_within(repo, "escape.txt"))


if __name__ == "__main__":
    unittest.main()
