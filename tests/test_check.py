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


if __name__ == "__main__":
    unittest.main()
