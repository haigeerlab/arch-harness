"""Dual-path tests for strictly read-only `arch-harness evolve` proposals."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "arch_harness", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def _git_init_and_commit(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)


class EvolveTests(unittest.TestCase):
    def test_evolve_maps_required_findings_read_only_and_escalates_unknown_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "workspace_sample", repo, dirs_exist_ok=True)
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["units"].append({"path": "packages/ghost", "capabilities": ["pure-ts"], "ruleKey": "ghost"})
            data["gates"]["later"] = {"status": "deferred", "enableAtModule": "core"}
            data["exemptions"] = [
                {
                    "id": "EX-MET",
                    "rule": "max-lines",
                    "path": "small.txt",
                    "targetMax": 50,
                    "expires": "2027-06-01",
                    "reason": "already shrunk",
                },
                {
                    "id": "EX-MISS",
                    "rule": "max-lines",
                    "path": "missing.txt",
                    "targetMax": 50,
                    "expires": "2027-06-01",
                    "reason": "file moved",
                },
                {
                    "id": "EX-UNK",
                    "rule": "custom-rule",
                    "path": "small.txt",
                    "expires": "2027-06-01",
                    "reason": "unknown rule",
                },
            ]
            (repo / "small.txt").write_text("line1\nline2\n", encoding="utf-8")
            (repo / "packages" / "unreg").mkdir(parents=True)
            (repo / "spec").mkdir(parents=True, exist_ok=True)
            (repo / "spec" / "CAPABILITY-MAP.md").write_text(
                "| Module | Status |\n|---|---|\n| core | PASS |\n",
                encoding="utf-8",
            )
            manifest_text = json.dumps(data, indent=2)
            manifest_path.write_text(manifest_text, encoding="utf-8")
            _git_init_and_commit(repo)

            proc = _run_cli("evolve", "--repo", str(repo), "--today", "2026-12-20", "--json")
            self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")

            by_kind: dict[str, list[dict]] = {}
            for prop in payload["proposals"]:
                by_kind.setdefault(prop["kind"], []).append(prop)

            self.assertIn("register_unit", by_kind)
            self.assertIn("remove_ghost_unit", by_kind)
            self.assertIn("promote_gate", by_kind)
            self.assertIn("remove_stale_exemption", by_kind)
            self.assertIn("verify_missing_exemption_target", by_kind)
            unk = by_kind["escalate_unknown_exemption_rule"][0]
            self.assertEqual(unk["tier"], "A")
            self.assertEqual(unk["action"], "STOP_AND_ASK_HUMAN")
            self.assertIsNone(unk["suggestedSnippet"])

            # Strictly read-only: manifest must remain untouched byte-for-byte.
            self.assertEqual(manifest_path.read_text(encoding="utf-8"), manifest_text)

    def test_evolve_advisory_warnings_stay_pass_and_no_duplicate_on_exceeded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["exemptions"] = [
                {
                    "id": "EX-SOON",
                    "rule": "max-lines",
                    "path": "big.php",
                    "targetMax": 10,
                    "expires": "2026-12-30",
                    "reason": "still above target",
                }
            ]
            (repo / "big.php").write_text("\n".join(f"$v{i} = {i};" for i in range(25)) + "\n", encoding="utf-8")
            (repo / "AGENTS.md").write_text("\n".join(f"line {i}" for i in range(85)) + "\n", encoding="utf-8")
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            _git_init_and_commit(repo)

            proc = _run_cli(
                "evolve",
                "--repo",
                str(repo),
                "--today",
                "2026-12-20",
                "--expiring-within",
                "14",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "PASS")
            kinds = {item["kind"] for item in payload["proposals"]}
            self.assertIn("exemption_expiring_soon", kinds)
            self.assertIn("doc_budget_pressure", kinds)
            self.assertTrue(all(item["priority"] == "advisory" for item in payload["proposals"]))

            # Once AGENTS.md exceeds budget, pressure warning must not duplicate trim_docs.
            (repo / "AGENTS.md").write_text("\n".join(f"line {i}" for i in range(105)) + "\n", encoding="utf-8")
            proc_over = _run_cli("evolve", "--repo", str(repo), "--today", "2026-12-20", "--json")
            self.assertEqual(proc_over.returncode, 1)
            over_kinds = [item["kind"] for item in json.loads(proc_over.stdout)["proposals"]]
            self.assertIn("trim_docs", over_kinds)
            self.assertNotIn("doc_budget_pressure", over_kinds)

    def test_evolve_negative_expiring_within_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)

            proc = _run_cli("evolve", "--repo", str(repo), "--expiring-within", "-1", "--json")
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["status"], "PROTOCOL_ERROR")


if __name__ == "__main__":
    unittest.main()
