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

    def test_single_init_derives_rule_key_from_project_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. package.json plain name overrides directory name "round-1"
            r1 = Path(tmp) / "round-1"
            r1.mkdir()
            (r1 / "package.json").write_text('{"name": "Dev_Toolbox"}\n', encoding="utf-8")
            _git_init(r1)
            p1 = _run_cli("init", "--repo", str(r1), "--languages", "ts", "--json")
            self.assertEqual(p1.returncode, 0, msg=p1.stdout + p1.stderr)
            m1 = json.loads((r1 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m1["units"][0]["ruleKey"], "dev-toolbox")

            # 2. Scoped package.json strips @scope/
            r2 = Path(tmp) / "round-2"
            r2.mkdir()
            (r2 / "package.json").write_text('{"name": "@acme/web-portal"}\n', encoding="utf-8")
            _git_init(r2)
            p2 = _run_cli("init", "--repo", str(r2), "--languages", "ts", "--json")
            self.assertEqual(p2.returncode, 0, msg=p2.stdout + p2.stderr)
            m2 = json.loads((r2 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m2["units"][0]["ruleKey"], "web-portal")

            # 3. pyproject.toml reads only [project] section
            r3 = Path(tmp) / "round-3"
            r3.mkdir()
            (r3 / "pyproject.toml").write_text(
                '[tool.other]\nname = "wrong-name"\n\n[project]\nname = "my_service"\n\n[project.urls]\nname = "ignored"\n',
                encoding="utf-8",
            )
            _git_init(r3)
            p3 = _run_cli("init", "--repo", str(r3), "--languages", "py", "--json")
            self.assertEqual(p3.returncode, 0, msg=p3.stdout + p3.stderr)
            m3 = json.loads((r3 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m3["units"][0]["ruleKey"], "my-service")

            # 4. Explicit --rule-key wins over package.json
            r4 = Path(tmp) / "round-4"
            r4.mkdir()
            (r4 / "package.json").write_text('{"name": "from-pkg"}\n', encoding="utf-8")
            _git_init(r4)
            p4 = _run_cli("init", "--repo", str(r4), "--languages", "ts", "--rule-key", "custom-key", "--json")
            self.assertEqual(p4.returncode, 0, msg=p4.stdout + p4.stderr)
            m4 = json.loads((r4 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m4["units"][0]["ruleKey"], "custom-key")

            # 5. Broken JSON and escaping symlink fall back silently to directory name
            outside = Path(tmp) / "outside-pkg.json"
            outside.write_text('{"name": "secret-escape"}\n', encoding="utf-8")
            r5 = Path(tmp) / "fallback-dir"
            r5.mkdir()
            (r5 / "package.json").symlink_to(outside)
            _git_init(r5)
            p5 = _run_cli("init", "--repo", str(r5), "--languages", "ts", "--json")
            self.assertEqual(p5.returncode, 0, msg=p5.stdout + p5.stderr)
            m5 = json.loads((r5 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m5["units"][0]["ruleKey"], "fallback-dir")

            r6 = Path(tmp) / "broken-json-dir"
            r6.mkdir()
            (r6 / "package.json").write_text("{broken", encoding="utf-8")
            _git_init(r6)
            p6 = _run_cli("init", "--repo", str(r6), "--languages", "ts", "--json")
            self.assertEqual(p6.returncode, 0, msg=p6.stdout + p6.stderr)
            m6 = json.loads((r6 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m6["units"][0]["ruleKey"], "broken-json-dir")

            # 6. go.mod module path strips major version suffix and sets default go-core capability
            r7 = Path(tmp) / "round-7"
            r7.mkdir()
            (r7 / "go.mod").write_text("// header comment\nmodule github.com/acme/demo/v2\n\ngo 1.24\n", encoding="utf-8")
            _git_init(r7)
            p7 = _run_cli("init", "--repo", str(r7), "--languages", "go", "--json")
            self.assertEqual(p7.returncode, 0, msg=p7.stdout + p7.stderr)
            m7 = json.loads((r7 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m7["units"][0]["ruleKey"], "demo")
            self.assertEqual(m7["units"][0]["capabilities"], ["go-core"])

            r8 = Path(tmp) / "round-8"
            r8.mkdir()
            (r8 / "go.mod").write_text("module git-hook-runner\n\ngo 1.24\n", encoding="utf-8")
            _git_init(r8)
            p8 = _run_cli("init", "--repo", str(r8), "--languages", "go", "--json")
            self.assertEqual(p8.returncode, 0, msg=p8.stdout + p8.stderr)
            m8 = json.loads((r8 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m8["units"][0]["ruleKey"], "git-hook-runner")
            self.assertEqual(m8["units"][0]["capabilities"], ["go-core"])

            # 7. Malformed go.mod (empty quoted module / invalid UTF-8) and symlink escape fall back to dir name
            r9 = Path(tmp) / "go-empty-mod"
            r9.mkdir()
            (r9 / "go.mod").write_text('module ""\n', encoding="utf-8")
            _git_init(r9)
            p9 = _run_cli("init", "--repo", str(r9), "--languages", "go", "--json")
            self.assertEqual(p9.returncode, 0, msg=p9.stdout + p9.stderr)
            m9 = json.loads((r9 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m9["units"][0]["ruleKey"], "go-empty-mod")

            outside_go = Path(tmp) / "outside.mod"
            outside_go.write_text("module github.com/acme/escaped\n", encoding="utf-8")
            r10 = Path(tmp) / "go-symlink-dir"
            r10.mkdir()
            (r10 / "go.mod").symlink_to(outside_go)
            _git_init(r10)
            p10 = _run_cli("init", "--repo", str(r10), "--languages", "go", "--json")
            self.assertEqual(p10.returncode, 0, msg=p10.stdout + p10.stderr)
            m10 = json.loads((r10 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m10["units"][0]["ruleKey"], "go-symlink-dir")

            r11 = Path(tmp) / "go-bad-utf8"
            r11.mkdir()
            (r11 / "go.mod").write_bytes(b"\xff\xfe\x00module bad")
            _git_init(r11)
            p11 = _run_cli("init", "--repo", str(r11), "--languages", "go", "--json")
            self.assertEqual(p11.returncode, 0, msg=p11.stdout + p11.stderr)
            m11 = json.loads((r11 / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m11["units"][0]["ruleKey"], "go-bad-utf8")

    def test_floor_passes_on_initial_bootstrap_constraints_creation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "bootstrap-repo"
            repo.mkdir()
            (repo / "README.md").write_text("# Bootstrap\n", encoding="utf-8")
            _git_init(repo)
            _git_commit_all(repo, "initial")

            created = _run_cli("init", "--repo", str(repo), "--languages", "py", "--with-docs", "--json")
            self.assertEqual(created.returncode, 0, msg=created.stdout + created.stderr)
            subprocess.run(["git", "-C", str(repo), "add", ".harness/manifest.json", "AGENTS.md", "CONSTRAINTS.md"], check=True, capture_output=True)
            floor_create = _run_cli("floor", "--repo", str(repo), "--json")
            self.assertEqual(floor_create.returncode, 0, msg=floor_create.stdout + floor_create.stderr)
            self.assertEqual(json.loads(floor_create.stdout)["status"], "PASS")

            _git_commit_all(repo, "add harness")
            (repo / "CONSTRAINTS.md").write_text("# Tampered\n", encoding="utf-8")
            floor_tamper = _run_cli("floor", "--repo", str(repo), "--json")
            self.assertEqual(floor_tamper.returncode, 1, msg=floor_tamper.stdout + floor_tamper.stderr)
            payload = json.loads(floor_tamper.stdout)
            self.assertEqual(payload["findings"][0]["code"], "FLR_PROTECTED_PATH_TOUCHED")
            self.assertEqual(payload["findings"][0]["action"], "STOP_AND_ASK_HUMAN")

    def test_init_profiles_lite_standard_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lite_repo = Path(tmp) / "lite-repo"
            lite_repo.mkdir()
            _git_init(lite_repo)
            lite_res = _run_cli("init", "--repo", str(lite_repo), "--languages", "py", "--profile", "lite", "--json")
            self.assertEqual(lite_res.returncode, 0, msg=lite_res.stdout + lite_res.stderr)
            lite_manifest = json.loads((lite_repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(lite_manifest["protectedPaths"], [])
            self.assertEqual(lite_manifest["gates"], {})
            self.assertFalse((lite_repo / "AGENTS.md").exists())
            self.assertFalse((lite_repo / "CONSTRAINTS.md").exists())

            lite_docs_repo = Path(tmp) / "lite-docs-repo"
            lite_docs_repo.mkdir()
            _git_init(lite_docs_repo)
            ld_res = _run_cli(
                "init",
                "--repo",
                str(lite_docs_repo),
                "--languages",
                "py",
                "--profile",
                "lite",
                "--with-docs",
                "--json",
            )
            self.assertEqual(ld_res.returncode, 0, msg=ld_res.stdout + ld_res.stderr)
            ld_manifest = json.loads((lite_docs_repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(ld_manifest["protectedPaths"], ["CONSTRAINTS.md"])
            self.assertTrue((lite_docs_repo / "AGENTS.md").is_file())
            self.assertTrue((lite_docs_repo / "CONSTRAINTS.md").is_file())

            std_repo = Path(tmp) / "std-repo"
            std_repo.mkdir()
            _git_init(std_repo)
            std_res = _run_cli("init", "--repo", str(std_repo), "--languages", "py", "--profile", "standard", "--json")
            self.assertEqual(std_res.returncode, 0, msg=std_res.stdout + std_res.stderr)
            std_manifest = json.loads((std_repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(std_manifest["protectedPaths"], ["CONSTRAINTS.md"])
            self.assertEqual(std_manifest["gates"], {})
            self.assertFalse((std_repo / "AGENTS.md").exists())

            strict_repo = Path(tmp) / "strict-repo"
            strict_repo.mkdir()
            _git_init(strict_repo)
            strict_res = _run_cli(
                "init",
                "--repo",
                str(strict_repo),
                "--languages",
                "py",
                "--profile",
                "strict",
                "--gate",
                f"test={sys.executable} --version",
                "--json",
            )
            self.assertEqual(strict_res.returncode, 0, msg=strict_res.stdout + strict_res.stderr)
            strict_manifest = json.loads((strict_repo / ".harness" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(strict_manifest["protectedPaths"], ["CONSTRAINTS.md"])
            self.assertEqual(strict_manifest["gates"]["test"]["status"], "enabled")
            self.assertEqual(strict_manifest["gates"]["lint"], {"status": "deferred"})
            self.assertEqual(strict_manifest["gates"]["security"], {"status": "deferred"})
            self.assertTrue((strict_repo / "AGENTS.md").is_file())
            self.assertTrue((strict_repo / "CONSTRAINTS.md").is_file())
            strict_map = (strict_repo / "spec" / "CAPABILITY-MAP.md").read_text(encoding="utf-8")
            self.assertIn("## Goal", strict_map)
            self.assertIn("| Module id | Responsibility | Depends on | Milestone | Status |", strict_map)
            self.assertIn("| core-slice | Core vertical slice | — | M1 | PENDING |", strict_map)
            self.assertIn("Build order: core-slice", strict_map)

            strict_existing = Path(tmp) / "strict-existing"
            (strict_existing / "spec").mkdir(parents=True)
            existing_map = "# Existing Map\n| Module ID | Status |\n| --- | --- |\n| M0 | PASS |\n"
            (strict_existing / "spec" / "CAPABILITY-MAP.md").write_text(existing_map, encoding="utf-8")
            _git_init(strict_existing)
            se_res = _run_cli(
                "init",
                "--repo",
                str(strict_existing),
                "--languages",
                "py",
                "--profile",
                "strict",
                "--json",
            )
            self.assertEqual(se_res.returncode, 0, msg=se_res.stdout + se_res.stderr)
            se_status = {item["path"]: item["status"] for item in json.loads(se_res.stdout)["plannedFiles"]}
            self.assertEqual(se_status["spec/CAPABILITY-MAP.md"], "skipped_exists")
            self.assertEqual((strict_existing / "spec" / "CAPABILITY-MAP.md").read_text(encoding="utf-8"), existing_map)

            bad = _run_cli("init", "--repo", str(lite_repo), "--languages", "py", "--profile", "invalid", "--json")
            self.assertEqual(bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
