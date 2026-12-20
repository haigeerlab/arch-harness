"""M4 acceptance tests: <10-minute fresh repo onboarding and zero broken public doc links."""

from __future__ import annotations

import json
import os
import posixpath
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from arch_harness.adapters.fs_scan import safe_resolve_within
from arch_harness.core.structure_rules import extract_markdown_links

ROOT = Path(__file__).resolve().parent.parent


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


def _git_init_and_commit(repo: Path, message: str = "init") -> None:
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", message], check=True, capture_output=True)


class M4OnboardingAndDocsTests(unittest.TestCase):
    def test_fresh_repo_onboards_well_under_ten_minutes(self) -> None:
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "fresh-python-app"
            repo.mkdir()
            (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "import unittest\n"
                "from app import add\n"
                "class AppTest(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n",
                encoding="utf-8",
            )
            _git_init_and_commit(repo)

            gate_cmd = f"test={sys.executable} -m unittest discover -s ."
            dry = _run_cli(
                "init",
                "--repo",
                str(repo),
                "--shape",
                "single",
                "--blueprint",
                "contract-core",
                "--languages",
                "py",
                "--gate",
                gate_cmd,
                "--with-docs",
                "--dry-run",
                "--json",
            )
            self.assertEqual(dry.returncode, 0, msg=dry.stdout + dry.stderr)
            self.assertEqual(json.loads(dry.stdout)["status"], "PASS")
            self.assertFalse((repo / ".harness" / "manifest.json").exists())

            created = _run_cli(
                "init",
                "--repo",
                str(repo),
                "--shape",
                "single",
                "--blueprint",
                "contract-core",
                "--languages",
                "py",
                "--gate",
                gate_cmd,
                "--with-docs",
                "--json",
            )
            self.assertEqual(created.returncode, 0, msg=created.stdout + created.stderr)
            self.assertEqual(json.loads(created.stdout)["status"], "PASS")

            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "chore: adopt arch-harness"], check=True, capture_output=True)

            for cmd in ("doctor", "structure", "floor", "gate", "check", "evolve"):
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 0, msg=f"{cmd}: {proc.stdout} {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["schemaVersion"], 1)
                self.assertEqual(payload["status"], "PASS")

        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 60.0, f"Fresh repo onboarding took too long: {elapsed:.2f}s")

    def test_all_public_docs_have_no_broken_relative_links(self) -> None:
        required_docs = [
            ROOT / "README.md",
            ROOT / "AGENTS.md",
            ROOT / "CONTRIBUTING.md",
            ROOT / "docs" / "QUICKSTART.md",
            ROOT / "docs" / "EXTENSION-GUIDE.md",
            ROOT / "extensions" / "EXTENSION-PORT.md",
            ROOT / "extensions" / "ext-js-ts" / "README.md",
        ]
        for req in required_docs:
            self.assertTrue(req.is_file(), f"Required public doc is missing: {req.relative_to(ROOT)}")
        doc_paths = sorted({*required_docs, *(ROOT / "docs").glob("*.md")})
        broken: list[str] = []
        for doc_path in doc_paths:
            text = doc_path.read_text(encoding="utf-8")
            rel_dir = doc_path.parent.relative_to(ROOT).as_posix()
            for line_no, target in extract_markdown_links(text):
                if target.startswith("/"):
                    broken.append(f"{doc_path.relative_to(ROOT)}:{line_no} -> {target} (absolute path)")
                    continue
                joined = target if rel_dir == "." else f"{rel_dir}/{target}"
                normalized = posixpath.normpath(joined)
                resolved = safe_resolve_within(ROOT, normalized)
                if resolved is None or not resolved.exists():
                    broken.append(f"{doc_path.relative_to(ROOT)}:{line_no} -> {target} (resolved: {normalized})")
        self.assertEqual(broken, [], f"Broken or escaping relative links found: {broken}")


if __name__ == "__main__":
    unittest.main()
