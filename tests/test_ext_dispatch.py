"""Tests for cross-repo Layer-3 extension discovery and `arch-harness ext` CLI."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arch_harness.adapters.ext_registry import discover_extensions, resolve_runtime_argv
from arch_harness.core.ext_rules import parse_extension_manifest

ROOT = Path(__file__).resolve().parent.parent


def _run_cli(*args: str, cwd: Path | None = None, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "arch_harness", *args],
        cwd=str(cwd or ROOT),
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


class ExtDispatchTests(unittest.TestCase):
    def test_parse_extension_manifest_validation(self) -> None:
        valid = {
            "schemaVersion": 1,
            "name": "ext-demo",
            "description": "Demo extension",
            "tools": {"ping": {"runtime": "python", "entry": "bin/ping.py", "description": "Ping"}},
        }
        parsed, errs = parse_extension_manifest(valid, "ext-demo")
        self.assertEqual(errs, [])
        assert parsed is not None
        self.assertEqual(parsed.name, "ext-demo")

        for bad in (
            {**valid, "schemaVersion": True},
            {**valid, "schemaVersion": 2},
            {**valid, "name": "wrong-name"},
            {**valid, "extra": 1},
            {**valid, "tools": {"ping": {"runtime": "ruby", "entry": "bin/ping.rb"}}},
            {**valid, "tools": {"ping": {"runtime": "python", "entry": "../escape.py"}}},
            {**valid, "tools": {"ping": {"runtime": "python", "entry": "/abs/path.py"}}},
        ):
            parsed_bad, bad_errs = parse_extension_manifest(bad, "ext-demo")
            self.assertIsNone(parsed_bad)
            self.assertTrue(all(f.code == "EXT_MANIFEST_INVALID" for f in bad_errs))

    def test_discover_extensions_rejects_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_root = base / "extensions"
            ext_dir = ext_root / "ext-esc"
            ext_dir.mkdir(parents=True)
            outside = base / "outside.py"
            outside.write_text("print('hi')\n", encoding="utf-8")
            (ext_dir / "escape.py").symlink_to(outside)
            (ext_dir / "extension.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "name": "ext-esc",
                        "description": "Escaping ext",
                        "tools": {"run": {"runtime": "python", "entry": "escape.py"}},
                    }
                ),
                encoding="utf-8",
            )
            discovered, findings = discover_extensions(ext_root)
            self.assertEqual(discovered, {})
            self.assertEqual(findings[0].code, "EXT_MANIFEST_INVALID")

    def test_discover_extensions_rejects_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ext_root = Path(tmp) / "extensions"
            ext_dir = ext_root / "ext-bad"
            ext_dir.mkdir(parents=True)
            (ext_dir / "extension.json").write_text("{not-json", encoding="utf-8")
            discovered, findings = discover_extensions(ext_root)
            self.assertEqual(discovered, {})
            self.assertEqual(findings[0].code, "EXT_MANIFEST_INVALID")

    def test_discover_extensions_rejects_dir_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_root = base / "extensions"
            ext_root.mkdir()
            outside = base / "evil_ext"
            outside.mkdir()
            (ext_root / "ext-evil").symlink_to(outside)
            discovered, findings = discover_extensions(ext_root)
            self.assertEqual(discovered, {})
            self.assertEqual(findings[0].code, "EXT_MANIFEST_INVALID")

    def test_resolve_runtime_argv_missing_node(self) -> None:
        with patch("arch_harness.adapters.ext_registry.shutil.which", return_value=None):
            argv, err = resolve_runtime_argv("node", Path("bin/tool.mjs"), ["--json"])
        self.assertIsNone(argv)
        self.assertIsNotNone(err)

    def test_cli_ext_list_path_and_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_cli("ext", "list", "--json", cwd=Path(tmp))
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["status"], "PASS")
            names = [item["name"] for item in payload["extensions"]]
            self.assertEqual(names, ["ext-go", "ext-js-ts", "ext-python"])

            path_txt = _run_cli("ext", "path", "ext-python", "check-py-purity", cwd=Path(tmp))
            self.assertEqual(path_txt.returncode, 0)
            self.assertTrue(path_txt.stdout.strip().endswith("ext-python/bin/check_py_purity.py"))

            path_json = _run_cli("ext", "path", "ext-python", "--json", cwd=Path(tmp))
            self.assertEqual(path_json.returncode, 0)
            self.assertEqual(json.loads(path_json.stdout)["extensions"][0]["name"], "ext-python")

            unk_ext = _run_cli("ext", "path", "ext-nope", "--json", cwd=Path(tmp))
            self.assertEqual(unk_ext.returncode, 2)
            self.assertEqual(json.loads(unk_ext.stdout)["findings"][0]["code"], "EXT_UNKNOWN")

            unk_tool = _run_cli("ext", "run", "ext-python", "no-such-tool", "--", "--json", cwd=Path(tmp))
            self.assertEqual(unk_tool.returncode, 2)
            self.assertEqual(json.loads(unk_tool.stdout)["findings"][0]["code"], "EXT_UNKNOWN")

    def test_cli_ext_run_forwarding_and_gate_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample-py"
            (repo / "src" / "demo" / "core").mkdir(parents=True)
            (repo / "src" / "demo" / "core" / "math_ops.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

            # Both with '--' separator and without '--' separator
            ok_sep = _run_cli("ext", "run", "ext-python", "check-py-purity", "--", "--repo", str(repo), "--json", cwd=Path(tmp))
            self.assertEqual(ok_sep.returncode, 0, msg=ok_sep.stdout + ok_sep.stderr)
            self.assertEqual(json.loads(ok_sep.stdout)["status"], "PASS")

            ok_no_sep = _run_cli("ext", "run", "ext-python", "check-py-purity", "--repo", str(repo), "--json", cwd=Path(tmp))
            self.assertEqual(ok_no_sep.returncode, 0, msg=ok_no_sep.stdout + ok_no_sep.stderr)
            self.assertEqual(json.loads(ok_no_sep.stdout)["status"], "PASS")

            # Exit 77 passthrough when core dir is missing with --deferred
            empty_repo = Path(tmp) / "empty-py"
            empty_repo.mkdir()
            skip_res = _run_cli("ext", "run", "ext-python", "check-py-purity", "--", "--repo", str(empty_repo), "--deferred", "--json", cwd=Path(tmp))
            self.assertEqual(skip_res.returncode, 77, msg=skip_res.stdout + skip_res.stderr)
            self.assertEqual(json.loads(skip_res.stdout)["status"], "SKIPPED")

            # Exit 1 passthrough on real violation
            (repo / "src" / "demo" / "core" / "bad.py").write_text("import os\n", encoding="utf-8")
            fail_res = _run_cli("ext", "run", "ext-python", "check-py-purity", "--", "--repo", str(repo), "--json", cwd=Path(tmp))
            self.assertEqual(fail_res.returncode, 1, msg=fail_res.stdout + fail_res.stderr)
            self.assertEqual(json.loads(fail_res.stdout)["status"], "FAIL")

            # Missing runtime returns EXT_RUNTIME_MISSING (exit 2)
            miss_rt = _run_cli("ext", "run", "ext-js-ts", "check-js-floor", "--", "--json", cwd=Path(tmp), env_extra={"PATH": ""})
            self.assertEqual(miss_rt.returncode, 2, msg=miss_rt.stdout + miss_rt.stderr)
            self.assertEqual(json.loads(miss_rt.stdout)["findings"][0]["code"], "EXT_RUNTIME_MISSING")

            # Verify check-ui-consistency is registered and forwards exit codes 0/1/2
            ext_list_payload = json.loads(_run_cli("ext", "list", "--json", cwd=Path(tmp)).stdout)
            js_entry = next(item for item in ext_list_payload["extensions"] if item["name"] == "ext-js-ts")
            self.assertIn("check-ui-consistency", [t["name"] for t in js_entry["tools"]])
            ui_repo = Path(tmp) / "sample-ui"
            (ui_repo / "src").mkdir(parents=True)
            (ui_repo / "src" / "bad.css").write_text(".a { color: #ff0000; }\n", encoding="utf-8")
            ui_warn = _run_cli("ext", "run", "ext-js-ts", "check-ui-consistency", "--", "--repo", str(ui_repo), "--scan-mode", "full", "--json", cwd=Path(tmp))
            self.assertEqual(ui_warn.returncode, 0, msg=ui_warn.stdout + ui_warn.stderr)
            ui_strict = _run_cli("ext", "run", "ext-js-ts", "check-ui-consistency", "--", "--repo", str(ui_repo), "--scan-mode", "full", "--strict-tokens", "--json", cwd=Path(tmp))
            self.assertEqual(ui_strict.returncode, 1, msg=ui_strict.stdout + ui_strict.stderr)
            ui_bad = _run_cli("ext", "run", "ext-js-ts", "check-ui-consistency", "--", "--repo", str(ui_repo), "--scan-mode", "invalid", "--json", cwd=Path(tmp))
            self.assertEqual(ui_bad.returncode, 2, msg=ui_bad.stdout + ui_bad.stderr)

            # End-to-end inside `arch-harness gate` via shim on PATH
            shim_dir = Path(tmp) / "shim"
            shim_dir.mkdir()
            shim = shim_dir / "arch-harness"
            shim.write_text(f"#!/bin/sh\nPYTHONPATH='{ROOT / 'src'}' exec '{sys.executable}' -m arch_harness \"$@\"\n", encoding="utf-8")
            shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
            (repo / "src" / "demo" / "core" / "bad.py").unlink()
            (repo / ".harness").mkdir()
            (repo / ".harness" / "manifest.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "repoShape": "single",
                        "blueprint": "contract-core",
                        "languages": ["py"],
                        "unitRoots": ["."],
                        "protectedPaths": [],
                        "units": [{"path": ".", "capabilities": ["python-cli"], "ruleKey": "demo"}],
                        "gates": {
                            "py-purity": {
                                "status": "enabled",
                                "command": ["arch-harness", "ext", "run", "ext-python", "check-py-purity", "--", "--repo", "."],
                            }
                        },
                        "exemptions": [],
                    }
                ),
                encoding="utf-8",
            )
            _git_init_and_commit(repo)
            gate_res = _run_cli(
                "gate",
                "--repo",
                str(repo),
                "--json",
                env_extra={"PATH": f"{shim_dir}{os.pathsep}{os.environ.get('PATH', '')}"},
            )
            self.assertEqual(gate_res.returncode, 0, msg=gate_res.stdout + gate_res.stderr)
            self.assertEqual(json.loads(gate_res.stdout)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
