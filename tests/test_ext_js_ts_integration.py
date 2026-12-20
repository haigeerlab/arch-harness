"""Cross-layer M1 <-> M2 integration tests for extensions/ext-js-ts."""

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
EXT_DIR = ROOT / "extensions" / "ext-js-ts"
EXAMPLES_DIR = EXT_DIR / "examples"


def _git_init_and_commit(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)


def _run_harness(*args: str) -> subprocess.CompletedProcess[str]:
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


class ExtJsTsIntegrationTests(unittest.TestCase):
    def test_node_extension_unit_suite_passes(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node executable not available")
        proc = subprocess.run(
            ["node", "--test", str(EXT_DIR / "tests" / "ext_js_ts.test.mjs")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"{proc.stdout}\n{proc.stderr}")

    def test_core_harness_drives_single_and_workspace_examples(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node executable not available")
        for sample_name in ("single-cli", "workspace-mix"):
            with self.subTest(sample=sample_name), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                shutil.copytree(EXAMPLES_DIR / sample_name, repo, dirs_exist_ok=True)
                # Copy extension scripts into tools/ext-js-ts so manifest commands stay repo-relative.
                shutil.copytree(EXT_DIR / "bin", repo / "tools" / "ext-js-ts" / "bin")
                shutil.copytree(EXT_DIR / "lib", repo / "tools" / "ext-js-ts" / "lib")
                shutil.copy2(EXT_DIR / "capabilities.json", repo / "tools" / "ext-js-ts" / "capabilities.json")
                _git_init_and_commit(repo)

                for cmd in ("doctor", "structure", "floor", "gate"):
                    proc = _run_harness(cmd, "--repo", str(repo), "--json")
                    self.assertEqual(proc.returncode, 0, msg=f"{sample_name}/{cmd}: {proc.stdout}\n{proc.stderr}")
                    payload = json.loads(proc.stdout)
                    self.assertEqual(payload["status"], "PASS", msg=f"{sample_name}/{cmd}: {payload}")

    def test_deferred_77_becomes_fail_when_promoted_to_enabled(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node executable not available")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(EXAMPLES_DIR / "workspace-mix", repo, dirs_exist_ok=True)
            shutil.copytree(EXT_DIR / "bin", repo / "tools" / "ext-js-ts" / "bin")
            shutil.copytree(EXT_DIR / "lib", repo / "tools" / "ext-js-ts" / "lib")
            shutil.copy2(EXT_DIR / "capabilities.json", repo / "tools" / "ext-js-ts" / "capabilities.json")
            _git_init_and_commit(repo)

            deferred_proc = _run_harness("gate", "--repo", str(repo), "--only", "optional-cov", "--json")
            self.assertEqual(deferred_proc.returncode, 0, msg=deferred_proc.stdout)
            self.assertEqual(json.loads(deferred_proc.stdout)["status"], "SKIPPED")

            manifest_path = repo / ".harness" / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["gates"]["optional-cov"]["status"] = "enabled"
            manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

            enabled_proc = _run_harness("gate", "--repo", str(repo), "--only", "optional-cov", "--json")
            self.assertEqual(enabled_proc.returncode, 1, msg=enabled_proc.stdout)
            payload = json.loads(enabled_proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["findings"][0]["code"], "GAT_UNEXPECTED_NA")


if __name__ == "__main__":
    unittest.main()
