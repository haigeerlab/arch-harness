"""End-to-end CLI tests verifying shared preflight, JSON contract, and 0/1/2 exit codes."""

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
VALID_STATUSES = {"PASS", "FAIL", "SKIPPED", "PROTOCOL_ERROR"}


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


class CliE2ETests(unittest.TestCase):
    def test_shared_preflight_missing_and_invalid_manifest_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            for cmd in ("doctor", "floor", "structure", "gate"):
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 2, msg=cmd)
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "PROTOCOL_ERROR")
                self.assertEqual(payload["exitCode"], 2)

            manifest_path = repo / ".harness" / "manifest.json"
            manifest_path.parent.mkdir(parents=True)
            manifest_path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "repoShape": "single",
                        "blueprint": "contract-core",
                        "languages": ["py"],
                        "unitRoots": ["."],
                        "protectedPaths": ["CONSTRAINTS.md"],
                        "units": [{"path": ".", "capabilities": ["py"], "ruleKey": "r"}],
                        "gates": {"broken": {"status": "enabled"}},
                    }
                ),
                encoding="utf-8",
            )
            for cmd in ("doctor", "floor", "structure", "gate"):
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 2, msg=cmd)
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "PROTOCOL_ERROR")
                self.assertIn("PROTO_MANIFEST_INVALID", {f["code"] for f in payload["findings"]})

    def test_php_sample_full_cli_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)

            for cmd, expected_status in [
                ("doctor", "PASS"),
                ("floor", "PASS"),
                ("structure", "PASS"),
                ("gate", "SKIPPED"),
            ]:
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 0, msg=f"{cmd}: {proc.stdout} {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertIn(payload["status"], VALID_STATUSES)
                self.assertEqual(payload["status"], expected_status)
                self.assertEqual(payload["schemaVersion"], 1)

    def test_gate_unknown_only_exits_2_and_enabled_77_exits_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["gates"]["fake_na"] = {
                "status": "enabled",
                "command": [sys.executable, "-c", "raise SystemExit(77)"],
            }
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            _git_init_and_commit(repo)

            proc_unknown = _run_cli("gate", "--repo", str(repo), "--only", "nope", "--json")
            self.assertEqual(proc_unknown.returncode, 2)
            self.assertEqual(json.loads(proc_unknown.stdout)["findings"][0]["code"], "GAT_UNKNOWN_GATE")

            proc_na = _run_cli("gate", "--repo", str(repo), "--only", "fake_na", "--json")
            self.assertEqual(proc_na.returncode, 1)
            payload_na = json.loads(proc_na.stdout)
            self.assertEqual(payload_na["status"], "FAIL")
            self.assertEqual(payload_na["findings"][0]["code"], "GAT_UNEXPECTED_NA")

    def test_non_finite_timeout_and_invalid_utf8_manifest_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)

            for bad_timeout in ("nan", "inf", "-1", "0"):
                proc = _run_cli("gate", "--repo", str(repo), "--timeout", bad_timeout, "--json")
                self.assertEqual(proc.returncode, 2, msg=bad_timeout)
                self.assertEqual(json.loads(proc.stdout)["status"], "PROTOCOL_ERROR")

            (repo / ".harness" / "manifest.json").write_bytes(b"\xff\xfe\x00\x80")
            for cmd in ("doctor", "floor", "structure", "gate"):
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 2, msg=cmd)
                self.assertEqual(json.loads(proc.stdout)["status"], "PROTOCOL_ERROR")

    def test_doctor_text_includes_security_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURES / "php_sample", repo, dirs_exist_ok=True)
            _git_init_and_commit(repo)
            proc = _run_cli("doctor", "--repo", str(repo))
            self.assertEqual(proc.returncode, 0)
            self.assertIn("unreviewed external PRs", proc.stdout)


if __name__ == "__main__":
    unittest.main()
