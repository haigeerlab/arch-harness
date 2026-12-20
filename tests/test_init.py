"""Dual-path tests for `arch-harness init` (pure rules, safe writes, and CLI)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from arch_harness.adapters.fs_write import (
    _DIR_FLAGS,
    _write_exclusive_under_root_fd,
    is_safe_write_target,
    write_init_files,
)
from arch_harness.core.init_rules import parse_deferred_gate_flag, parse_gate_flag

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


def _git_init(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)


def _git_commit_all(repo: Path, msg: str = "init") -> None:
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", msg], check=True, capture_output=True)


class InitTests(unittest.TestCase):
    def test_parse_gate_and_deferred_flags(self) -> None:
        parsed_argv, err_argv = parse_gate_flag("test=python3 -m unittest discover")
        self.assertIsNone(err_argv)
        self.assertEqual(parsed_argv, ("test", ["python3", "-m", "unittest", "discover"]))

        parsed_sh, err_sh = parse_gate_flag("pipe=echo ok | cat")
        self.assertIsNone(err_sh)
        self.assertEqual(parsed_sh, ("pipe", "echo ok | cat"))

        _, err_quote = parse_gate_flag('bad=echo "unterminated')
        self.assertIsNotNone(err_quote)

        parsed_no_eq, err_no_eq = parse_gate_flag("invalid_spec")
        self.assertIsNone(parsed_no_eq)
        self.assertIsNotNone(err_no_eq)

        self.assertEqual(parse_deferred_gate_flag("size"), (("size", None), None))
        self.assertEqual(parse_deferred_gate_flag("a11y=shell"), (("a11y", "shell"), None))
        self.assertIsNotNone(parse_deferred_gate_flag("bad=")[1])

    def test_single_init_dry_run_then_create_and_pass_full_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample-py"
            repo.mkdir()
            (repo / "README.md").write_text("# Sample\n", encoding="utf-8")
            _git_init(repo)
            _git_commit_all(repo)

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
                f"ok={sys.executable} --version",
                "--gate",
                f"shell={sys.executable} -c 'print(1)'",
                "--deferred-gate",
                "perf=m2",
                "--with-docs",
                "--dry-run",
                "--json",
            )
            self.assertEqual(dry.returncode, 0, msg=dry.stdout + dry.stderr)
            dry_payload = json.loads(dry.stdout)
            self.assertEqual(dry_payload["status"], "PASS")
            self.assertFalse((repo / ".harness" / "manifest.json").exists())
            self.assertFalse((repo / "AGENTS.md").exists())
            self.assertFalse((repo / "CONSTRAINTS.md").exists())
            self.assertEqual(
                {item["status"] for item in dry_payload["plannedFiles"]},
                {"planned"},
            )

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
                f"ok={sys.executable} --version",
                "--gate",
                f"shell={sys.executable} -c 'print(1)'",
                "--deferred-gate",
                "perf=m2",
                "--with-docs",
                "--json",
            )
            self.assertEqual(created.returncode, 0, msg=created.stdout + created.stderr)
            created_payload = json.loads(created.stdout)
            self.assertEqual(created_payload["status"], "PASS")
            manifest_data = json.loads((repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest_data["gates"]["ok"]["command"], [sys.executable, "--version"])
            self.assertEqual(manifest_data["gates"]["shell"]["command"], f"{sys.executable} -c 'print(1)'")
            self.assertEqual(manifest_data["gates"]["perf"], {"status": "deferred", "enableAtModule": "m2"})

            _git_commit_all(repo, "add harness")
            for cmd in ("doctor", "structure", "floor", "gate", "check"):
                proc = _run_cli(cmd, "--repo", str(repo), "--json")
                self.assertEqual(proc.returncode, 0, msg=f"{cmd}: {proc.stdout} {proc.stderr}")
                self.assertEqual(json.loads(proc.stdout)["status"], "PASS")

    def test_refuses_overwrite_even_on_dry_run_and_skips_existing_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "dup-repo"
            repo.mkdir()
            (repo / "AGENTS.md").write_text("# Existing AGENTS\n", encoding="utf-8")
            _git_init(repo)

            first = _run_cli(
                "init",
                "--repo",
                str(repo),
                "--languages",
                "py",
                "--with-docs",
                "--json",
            )
            self.assertEqual(first.returncode, 0, msg=first.stdout + first.stderr)
            first_payload = json.loads(first.stdout)
            status_map = {item["path"]: item["status"] for item in first_payload["plannedFiles"]}
            self.assertEqual(status_map[".harness/manifest.json"], "created")
            self.assertEqual(status_map["AGENTS.md"], "skipped_exists")
            self.assertEqual(status_map["CONSTRAINTS.md"], "created")
            self.assertEqual((repo / "AGENTS.md").read_text(encoding="utf-8"), "# Existing AGENTS\n")

            for extra in ([], ["--dry-run"]):
                second = _run_cli("init", "--repo", str(repo), "--languages", "py", *extra, "--json")
                self.assertEqual(second.returncode, 1, msg=second.stdout + second.stderr)
                payload = json.loads(second.stdout)
                self.assertEqual(payload["status"], "FAIL")
                self.assertEqual(payload["findings"][0]["code"], "INIT_TARGET_EXISTS")

    def test_workspace_discovery_and_empty_workspace_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_ws = Path(tmp) / "empty-ws"
            empty_ws.mkdir()
            _git_init(empty_ws)
            bad = _run_cli("init", "--repo", str(empty_ws), "--shape", "workspace", "--languages", "ts", "--json")
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(json.loads(bad.stdout)["status"], "PROTOCOL_ERROR")

            ws = Path(tmp) / "real-ws"
            (ws / "packages" / "core").mkdir(parents=True)
            (ws / "apps" / "core").mkdir(parents=True)
            _git_init(ws)
            ok = _run_cli("init", "--repo", str(ws), "--shape", "workspace", "--languages", "ts", "--json")
            self.assertEqual(ok.returncode, 0, msg=ok.stdout + ok.stderr)
            manifest = json.loads((ws / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            paths = [u["path"] for u in manifest["units"]]
            keys = [u["ruleKey"] for u in manifest["units"]]
            self.assertEqual(paths, ["apps/core", "packages/core"])
            self.assertEqual(len(set(keys)), 2)

    def test_symlink_escape_rejected_before_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git_init(repo)
            (repo / ".harness").symlink_to(outside)

            target, err = is_safe_write_target(repo, ".harness/manifest.json")
            self.assertIsNone(target)
            self.assertIsNotNone(err)

            proc = _run_cli("init", "--repo", str(repo), "--languages", "py", "--json")
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["findings"][0]["code"], "INIT_WRITE_FAILED")
            self.assertFalse((outside / "manifest.json").exists())

    def test_dry_run_rejects_unsafe_doc_symlink_and_write_blocks_symlink_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            repo = Path(tmp) / "repo-doc-link"
            repo.mkdir()
            _git_init(repo)
            (repo / "AGENTS.md").symlink_to(outside / "AGENTS.md")

            dry = _run_cli("init", "--repo", str(repo), "--languages", "py", "--with-docs", "--dry-run", "--json")
            self.assertEqual(dry.returncode, 1, msg=dry.stdout + dry.stderr)
            dry_payload = json.loads(dry.stdout)
            self.assertEqual(dry_payload["status"], "FAIL")
            self.assertEqual(dry_payload["findings"][0]["code"], "INIT_WRITE_FAILED")
            self.assertFalse((repo / ".harness" / "manifest.json").exists())

            repo2 = Path(tmp) / "repo-direct-write"
            repo2.mkdir()
            (repo2 / ".harness").symlink_to(outside)
            written, err = write_init_files(repo2, [(".harness/manifest.json", "{}\n")])
            self.assertEqual(written, [])
            self.assertIsNotNone(err)
            assert err is not None
            self.assertEqual(err.code, "INIT_WRITE_FAILED")
            self.assertFalse((outside / "manifest.json").exists())

            root_fd = os.open(repo2.resolve(), _DIR_FLAGS)
            try:
                with self.assertRaises(OSError):
                    _write_exclusive_under_root_fd(root_fd, ".harness/manifest.json", "{}\n")
            finally:
                os.close(root_fd)
            self.assertFalse((outside / "manifest.json").exists())

    def test_symlink_loop_repo_path_exits_2_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loop_a = Path(tmp) / "loop_a"
            loop_b = Path(tmp) / "loop_b"
            loop_a.symlink_to(loop_b)
            loop_b.symlink_to(loop_a)

            for cmd in ("doctor", "init"):
                extra = ["--languages", "py"] if cmd == "init" else []
                proc = _run_cli(cmd, "--repo", str(loop_a), *extra, "--json")
                self.assertEqual(proc.returncode, 2, msg=f"{cmd}: {proc.stdout} {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "PROTOCOL_ERROR")
                self.assertEqual(payload["findings"][0]["code"], "PROTO_GIT_MISSING")

    def test_init_rejects_bad_gate_quotes_and_single_unit_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "bad-args"
            repo.mkdir()
            _git_init(repo)

            bad_quote = _run_cli(
                "init",
                "--repo",
                str(repo),
                "--languages",
                "py",
                "--gate",
                'broken=echo "oops',
                "--json",
            )
            self.assertEqual(bad_quote.returncode, 2)
            self.assertEqual(json.loads(bad_quote.stdout)["status"], "PROTOCOL_ERROR")

            bad_roots = _run_cli(
                "init",
                "--repo",
                str(repo),
                "--shape",
                "single",
                "--unit-roots",
                "packages/*",
                "--languages",
                "py",
                "--json",
            )
            self.assertEqual(bad_roots.returncode, 2)
            self.assertEqual(json.loads(bad_roots.stdout)["status"], "PROTOCOL_ERROR")


if __name__ == "__main__":
    unittest.main()
