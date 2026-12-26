"""Dual-path tests for `arch-harness check` aggregation and preflight validation."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from arch_harness.core.check_policy import StepOutcome, aggregate_check
from arch_harness.core.gate_policy import select_gates_for_stage
from arch_harness.core.manifest import MANIFEST_REL_PATH, parse_manifest
from arch_harness.core.report import make_finding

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


class CheckTests(unittest.TestCase):
    def test_repo_full_check_delegates_lint_and_test_once(self) -> None:
        config = (ROOT / ".github/autopilot.yml").read_text(encoding="utf-8")
        full = [line.split(":", 1)[1].strip().strip('"') for line in config.splitlines() if line.startswith("  full:")]
        self.assertEqual(full, ["PYTHONPATH=src python3 -m arch_harness check --json"])

        manifest, errors = parse_manifest(json.loads((ROOT / MANIFEST_REL_PATH).read_text(encoding="utf-8")))
        self.assertIsNotNone(manifest, errors)
        selected, _ = select_gates_for_stage(manifest.gates, stage=None)
        self.assertLessEqual({"lint", "test"}, {gate.name for gate in selected if gate.status == "enabled"})

    def test_aggregate_priority_protocol_over_fail_over_pass(self) -> None:
        pass_rep = aggregate_check(
            [
                StepOutcome(step="doctor", status="PASS", exit_code=0),
                StepOutcome(step="gate", status="SKIPPED", exit_code=0, skipped=2),
            ]
        )
        self.assertEqual(pass_rep.status, "PASS")
        self.assertEqual(pass_rep.exit_code, 0)
        self.assertEqual(pass_rep.summary["skipped"], 2)

        fail_rep = aggregate_check(
            [
                StepOutcome(step="doctor", status="PASS", exit_code=0),
                StepOutcome(
                    step="floor",
                    status="FAIL",
                    exit_code=1,
                    findings=(make_finding("FLR_SUPPRESSION_ADDED", "a.py", 1, "sup", "fix"),),
                ),
            ]
        )
        self.assertEqual(fail_rep.status, "FAIL")
        self.assertEqual(fail_rep.exit_code, 1)

        proto_rep = aggregate_check(
            [
                StepOutcome(step="structure", status="FAIL", exit_code=1),
                StepOutcome(step="gate", status="PROTOCOL_ERROR", exit_code=2),
            ]
        )
        self.assertEqual(proto_rep.status, "PROTOCOL_ERROR")
        self.assertEqual(proto_rep.exit_code, 2)

    def test_check_cli_pass_with_deferred_gate_and_skip_gates_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)

            proc = _run_cli("check", "--repo", str(repo), "--json")
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "PASS")
            self.assertEqual([s["step"] for s in payload["steps"]], ["doctor", "structure", "floor", "gate"])
            self.assertEqual(payload["steps"][-1]["status"], "SKIPPED")

            skipped = _run_cli("check", "--repo", str(repo), "--skip-gates", "--json")
            self.assertEqual(skipped.returncode, 0, msg=skipped.stdout + skipped.stderr)
            sp = json.loads(skipped.stdout)
            self.assertIn("gates skipped via --skip-gates", sp["unverified"])

    def test_check_cli_aggregates_floor_and_gate_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["gates"]["fail_gate"] = {
                "status": "enabled",
                "command": [sys.executable, "-c", "raise SystemExit(1)"],
            }
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            _git_init_and_commit(repo)
            (repo / "src" / "bad.py").parent.mkdir(parents=True, exist_ok=True)
            suppression_line = "x = 1  # " + "noqa\n"
            (repo / "src" / "bad.py").write_text(suppression_line, encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "src/bad.py"], check=True, capture_output=True)

            proc = _run_cli("check", "--repo", str(repo), "--json")
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            codes = {item["code"] for item in payload["findings"]}
            self.assertIn("FLR_SUPPRESSION_ADDED", codes)
            self.assertIn("GAT_CMD_FAILED", codes)

    def test_check_cli_invalid_arguments_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)

            cases = [
                ("--today", "2026-13-45"),
                ("--timeout", "nan"),
                ("--timeout", "0"),
                ("--only", "missing"),
                ("--base", "no-such-ref"),
            ]
            for flag, value in cases:
                proc = _run_cli("check", "--repo", str(repo), flag, value, "--json")
                self.assertEqual(proc.returncode, 2, msg=f"{flag}={value}: {proc.stdout}")
                self.assertEqual(json.loads(proc.stdout)["status"], "PROTOCOL_ERROR")

            conflict = _run_cli("check", "--repo", str(repo), "--skip-gates", "--only", "test", "--json")
            self.assertEqual(conflict.returncode, 2)
            self.assertEqual(json.loads(conflict.stdout)["status"], "PROTOCOL_ERROR")

            bad_stage = _run_cli("check", "--repo", str(repo), "--stage", "nightly", "--json")
            self.assertEqual(bad_stage.returncode, 2)
            self.assertEqual(json.loads(bad_stage.stdout)["status"], "PROTOCOL_ERROR")

            stage_only = _run_cli("check", "--repo", str(repo), "--stage", "module", "--only", "test", "--json")
            self.assertEqual(stage_only.returncode, 2)
            self.assertEqual(json.loads(stage_only.stdout)["status"], "PROTOCOL_ERROR")

            ev_bad = _run_cli("check", "--repo", str(repo), "--verify-evidence", "--json")
            self.assertEqual(ev_bad.returncode, 2)
            self.assertEqual(json.loads(ev_bad.stdout)["status"], "PROTOCOL_ERROR")

            gate_bad_stage = _run_cli("gate", "--repo", str(repo), "--stage", "nightly", "--json")
            self.assertEqual(gate_bad_stage.returncode, 2)
            self.assertEqual(json.loads(gate_bad_stage.stdout)["status"], "PROTOCOL_ERROR")

    def test_check_skips_test_plan_without_recognized_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)
            plan = repo / "docs" / "TEST-PLAN.md"
            plan.parent.mkdir(exist_ok=True)
            cases = (
                ("milestone", None, "absent"),
                ("milestone", "  \n", "0 recognized entries"),
                ("final", "# Test plan\nRun integration tests.", "0 recognized entries"),
                ("final", "| ID | Status |\n| --- | --- |\n| FEAT-01 | FAIL |", "0 recognized entries"),
            )
            for stage, content, reason in cases:
                with self.subTest(stage=stage, content=content):
                    if content is not None:
                        plan.write_text(content, encoding="utf-8")
                    args = ("check", "--repo", str(repo), "--stage", stage, "--verify-evidence")
                    proc = _run_cli(*args, "--json")
                    self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
                    report = json.loads(proc.stdout)
                    self.assertEqual(report["status"], "PASS")
                    step = next(item for item in report["steps"] if item["step"] == "test-plan")
                    self.assertEqual((step["status"], step["exitCode"]), ("SKIPPED", 0))
                    note = next(item for item in report["unverified"] if "TEST-PLAN.md" in item)
                    self.assertIn(reason, note)
                    plain = _run_cli(*args)
                    self.assertEqual(plain.returncode, 0)
                    self.assertIn("step test-plan: SKIPPED", plain.stdout)
                    self.assertIn(f"[unverified] {note}", plain.stdout)

    def test_check_cli_stage_filtering_and_test_plan_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["gates"] = {
                "unit": {"status": "enabled", "stage": "module", "command": [sys.executable, "-c", "pass"]},
                "int": {"status": "enabled", "stage": "milestone", "command": [sys.executable, "-c", "pass"]},
                "e2e": {"status": "enabled", "stage": "final", "command": [sys.executable, "-c", "pass"]},
            }
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            (repo / "spec").mkdir(exist_ok=True)
            (repo / "spec" / "CAPABILITY-MAP.md").write_text(
                "# Map\n\n## Goal\n\nDemo.\n\n"
                "| Module id | Responsibility | Depends on | Milestone | Status |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| core-slice | Core | — | M1 | PASS |\n"
                "| billing | Billing | core-slice | M2 | PENDING |\n\n"
                "Build order: core-slice → billing\n",
                encoding="utf-8",
            )
            (repo / "docs").mkdir(exist_ok=True)
            (repo / "docs" / "TEST-PLAN.md").write_text(
                "# Test Plan\n\n"
                "| 编号 | 模块 | 测试引用 | 状态 |\n"
                "| --- | --- | --- | --- |\n"
                "| `FN-01` | `core-slice` | `tests/core.py` | `PASS` |\n"
                "| `FN-02` | `billing` | `-` | `PENDING` |\n\n"
                "| 场景 ID | 核心用户场景 | 模块 | 必需证据 | 状态 | 证据路径 | 备注 |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| `S1` | 主链路 | `core-slice` | `截图` | `PASS` | `.harness/evidence/s1.png` | `-` |\n",
                encoding="utf-8",
            )
            _git_init_and_commit(repo)

            # Default check (no --stage) runs all gates and ignores TEST-PLAN
            default_res = _run_cli("check", "--repo", str(repo), "--json")
            self.assertEqual(default_res.returncode, 0, msg=default_res.stdout)
            dp = json.loads(default_res.stdout)
            self.assertEqual([s["step"] for s in dp["steps"]], ["doctor", "structure", "floor", "gate"])
            self.assertEqual([g["name"] for g in dp["gates"]], ["unit", "int", "e2e"])

            # --stage module skips higher gates and records them in unverified
            mod_res = _run_cli("check", "--repo", str(repo), "--stage", "module", "--json")
            self.assertEqual(mod_res.returncode, 0, msg=mod_res.stdout)
            mp = json.loads(mod_res.stdout)
            self.assertEqual([g["name"] for g in mp["gates"]], ["unit"])
            self.assertEqual(len(mp["unverified"]), 2)

            # --stage milestone passes without media file on disk (CI-safe), skipping unstarted billing PENDING
            ms_res = _run_cli("check", "--repo", str(repo), "--stage", "milestone", "--json")
            self.assertEqual(ms_res.returncode, 0, msg=ms_res.stdout)
            msp = json.loads(ms_res.stdout)
            self.assertEqual([g["name"] for g in msp["gates"]], ["unit", "int"])
            self.assertTrue(any("PENDING" in u for u in msp["unverified"]))
            self.assertTrue(any("--verify-evidence" in u for u in msp["unverified"]))

            # --verify-evidence catches missing media file
            ms_ev_fail = _run_cli("check", "--repo", str(repo), "--stage", "milestone", "--verify-evidence", "--json")
            self.assertEqual(ms_ev_fail.returncode, 1)
            self.assertIn("TP_EVIDENCE_MISSING", {f["code"] for f in json.loads(ms_ev_fail.stdout)["findings"]})

            # Adding non-empty ignored evidence file makes --verify-evidence pass
            ev_file = repo / ".harness" / "evidence" / "s1.png"
            ev_file.parent.mkdir(parents=True, exist_ok=True)
            ev_file.write_bytes(b"PNG-DATA")
            ms_ev_ok = _run_cli("check", "--repo", str(repo), "--stage", "milestone", "--verify-evidence", "--json")
            self.assertEqual(ms_ev_ok.returncode, 0, msg=ms_ev_ok.stdout)

            # --stage final blocks remaining PENDING entries across whole plan
            fin_res = _run_cli("check", "--repo", str(repo), "--stage", "final", "--json")
            self.assertEqual(fin_res.returncode, 1)
            self.assertIn("TP_ENTRY_UNRESOLVED", {f["code"] for f in json.loads(fin_res.stdout)["findings"]})


if __name__ == "__main__":
    unittest.main()
