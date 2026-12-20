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
        self.assertEqual(diff.created_paths, ())
        self.assertEqual([(a.file, a.line, a.text) for a in diff.added_lines], [
            ("src/app.py", 5, "alpha = 1"),
            ("src/app.py", 6, "beta = 2"),
        ])

    def test_parse_unified_diff_created_paths_excludes_rename_and_delete(self) -> None:
        sample = "\n".join(
            [
                "diff --git a/CONSTRAINTS.md b/CONSTRAINTS.md",
                "new file mode 100644",
                "index 0000000..1111111",
                "--- /dev/null",
                "+++ b/CONSTRAINTS.md",
                "@@ -0,0 +1 @@",
                "+# CONSTRAINTS",
                "diff --git a/EMPTY.md b/EMPTY.md",
                "new file mode 100644",
                "index 0000000..e69de29",
                "diff --git a/draft.md b/POLICIES.md",
                "similarity index 100%",
                "rename from draft.md",
                "rename to POLICIES.md",
                "diff --git a/old_constraints.md b/old_constraints.md",
                "deleted file mode 100644",
                "--- a/old_constraints.md",
                "+++ /dev/null",
            ]
        )
        diff = parse_unified_diff(sample)
        self.assertEqual(diff.created_paths, ("CONSTRAINTS.md", "EMPTY.md"))

    def test_real_repo_new_constraints_vs_modify_rename_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_temp_repo(repo)
            (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
            (repo / "draft.md").write_text("draft\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            # Newly added protected file before first commit enters created_paths.
            (repo / "CONSTRAINTS.md").write_text("# Constraints\n", encoding="utf-8")
            _git(repo, "add", "CONSTRAINTS.md")
            diff_create, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_create.created_paths)

            # Once committed, editing, renaming, or deleting CONSTRAINTS.md must NOT enter created_paths.
            _git(repo, "commit", "-m", "add constraints")
            (repo / "CONSTRAINTS.md").write_text("# Modified\n", encoding="utf-8")
            diff_mod, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_mod.touched_paths)
            self.assertNotIn("CONSTRAINTS.md", diff_mod.created_paths)

            _git(repo, "checkout", "--", "CONSTRAINTS.md")
            _git(repo, "rm", "CONSTRAINTS.md")
            _git(repo, "mv", "draft.md", "CONSTRAINTS.md")
            diff_ren, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_ren.touched_paths)
            self.assertNotIn("CONSTRAINTS.md", diff_ren.created_paths)

            _git(repo, "reset", "--hard", "HEAD")
            _git(repo, "rm", "CONSTRAINTS.md")
            diff_del, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_del.touched_paths)
            self.assertNotIn("CONSTRAINTS.md", diff_del.created_paths)

            # Typechange (file -> symlink) must NOT bypass protected-path blocking.
            _git(repo, "reset", "--hard", "HEAD")
            (repo / "CONSTRAINTS.md").unlink()
            (repo / "CONSTRAINTS.md").symlink_to("draft.md")
            diff_sym, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_sym.touched_paths)
            self.assertNotIn("CONSTRAINTS.md", diff_sym.created_paths)

            # Removing a '-- /dev/null' line inside a hunk must NOT spoof file creation.
            _git(repo, "reset", "--hard", "HEAD")
            (repo / "CONSTRAINTS.md").write_text("# Constraints\n-- /dev/null\n", encoding="utf-8")
            _git(repo, "add", "CONSTRAINTS.md")
            _git(repo, "commit", "-m", "add devnull line")
            (repo / "CONSTRAINTS.md").write_text("# Tampered\n", encoding="utf-8")
            diff_spoof, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertIn("CONSTRAINTS.md", diff_spoof.touched_paths)
            self.assertNotIn("CONSTRAINTS.md", diff_spoof.created_paths)

            # Adding '++ /dev/null' inside a hunk must NOT terminate added-line scanning.
            _git(repo, "reset", "--hard", "HEAD")
            (repo / "src.py").write_text("ok = 1\n", encoding="utf-8")
            _git(repo, "add", "src.py")
            _git(repo, "commit", "-m", "add src")
            py_sup = "bad = 1  # " + "no" + "qa"
            (repo / "src.py").write_text(f"ok = 1\n++ /dev/null\n{py_sup}\n", encoding="utf-8")
            diff_hunk, _, _, err = collect_git_diff(repo, "HEAD")
            self.assertIsNone(err)
            self.assertTrue(any(a.file == "src.py" and a.text == py_sup for a in diff_hunk.added_lines))

    def test_symlink_creation_and_spoofed_hunk_headers_excluded_from_created(self) -> None:
        sample = "\n".join(
            [
                "diff --git a/CONSTRAINTS.md b/CONSTRAINTS.md",
                "new file mode 120000",
                "index 0000000..1111111",
                "--- /dev/null",
                "+++ b/CONSTRAINTS.md",
                "@@ -0,0 +1 @@",
                "+other.md",
            ]
        )
        diff = parse_unified_diff(sample)
        self.assertEqual(diff.created_paths, ())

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
