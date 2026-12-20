"""Tests for git_diff adapter and parse_unified_diff boundary cases."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from arch_harness.adapters.git_diff import collect_git_diff, resolve_default_base
from arch_harness.core.floor_rules import parse_unified_diff


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _init_temp_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")


class GitDiffTests(unittest.TestCase):
    def test_parse_unified_diff_rename_delete_binary(self) -> None:
        sample = "\n".join(
            [
                "diff --git a/old_name.txt b/new_name.txt",
                "similarity index 100%",
                "rename from old_name.txt",
                "rename to new_name.txt",
                "diff --git a/CONSTRAINTS.md b/CONSTRAINTS.md",
                "deleted file mode 100644",
                "--- a/CONSTRAINTS.md",
                "+++ /dev/null",
                "@@ -1,2 +0,0 @@",
                "-line 1",
                "-line 2",
                "diff --git a/assets/logo.png b/assets/logo.png",
                "Binary files a/assets/logo.png and b/assets/logo.png differ",
                "diff --git a/src/app.py b/src/app.py",
                "--- a/src/app.py",
                "+++ b/src/app.py",
                "@@ -1,0 +5,2 @@",
                "+alpha = 1",
                "+beta = 2",
            ]
        )
        diff = parse_unified_diff(sample)
        self.assertIn("old_name.txt", diff.touched_paths)
        self.assertIn("new_name.txt", diff.touched_paths)
        self.assertIn("CONSTRAINTS.md", diff.touched_paths)
        self.assertIn("assets/logo.png", diff.touched_paths)
        self.assertEqual([(a.file, a.line, a.text) for a in diff.added_lines], [
            ("src/app.py", 5, "alpha = 1"),
            ("src/app.py", 6, "beta = 2"),
        ])

    def test_real_repo_rename_delete_binary_and_default_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_temp_repo(repo)
            (repo / "old.txt").write_text("hello\n", encoding="utf-8")
            (repo / "drop.txt").write_text("bye\n", encoding="utf-8")
            (repo / "bin.dat").write_bytes(b"\x00\x01\x02\x03")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            base_on_main, err = resolve_default_base(repo, None)
            self.assertIsNone(err)
            self.assertEqual(base_on_main, "HEAD")

            _git(repo, "checkout", "-b", "feat")
            base_on_feat, err = resolve_default_base(repo, None)
            self.assertIsNone(err)
            self.assertEqual(base_on_feat, "main")

            bad_base, bad_err = resolve_default_base(repo, "nonexistent-ref")
            self.assertIsNone(bad_base)
            self.assertIsNotNone(bad_err)

            _git(repo, "mv", "old.txt", "new.txt")
            _git(repo, "rm", "drop.txt")
            (repo / "bin.dat").write_bytes(b"\x00\x01\xff\xfe")
            (repo / "src.py").write_text("value = 42\n", encoding="utf-8")
            _git(repo, "add", "src.py")

            diff_data, _, _, diff_err = collect_git_diff(repo, "main")
            self.assertIsNone(diff_err)
            self.assertIn("old.txt", diff_data.touched_paths)
            self.assertIn("new.txt", diff_data.touched_paths)
            self.assertIn("drop.txt", diff_data.touched_paths)
            self.assertIn("bin.dat", diff_data.touched_paths)
            self.assertTrue(any(a.file == "src.py" and a.text == "value = 42" for a in diff_data.added_lines))


if __name__ == "__main__":
    unittest.main()
