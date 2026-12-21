"""Dual-path integration tests for thin Layer-3 `ext-python`."""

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
PURITY = ROOT / "extensions" / "ext-python" / "bin" / "check_py_purity.py"
TOOLCHAIN = ROOT / "extensions" / "ext-python" / "bin" / "check_py_toolchain.py"


def _run_py(script: Path, *args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


class ExtPythonIntegrationTests(unittest.TestCase):
    def test_purity_positive_and_dogfood_self_core(self) -> None:
        self_res = _run_py(PURITY, "--repo", str(ROOT), "--json")
        self.assertEqual(self_res.returncode, 0, msg=self_res.stdout + self_res.stderr)
        self.assertEqual(json.loads(self_res.stdout)["status"], "PASS")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "clean-py"
            core = repo / "src" / "pkg" / "core"
            core.mkdir(parents=True)
            (core / "pure.py").write_text(
                "from pathlib import PurePosixPath\n\n"
                "def norm(p: str) -> str:\n"
                "    try:\n"
                "        return PurePosixPath(p).as_posix()\n"
                "    except ValueError:\n"
                "        pass\n"
                "    return p\n",
                encoding="utf-8",
            )
            res = _run_py(PURITY, "--repo", str(repo), "--json")
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertEqual(json.loads(res.stdout)["status"], "PASS")

    def test_purity_catches_io_boundary_and_empty_except(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "dirty-py"
            core = repo / "src" / "pkg" / "core"
            core.mkdir(parents=True)
            (core / "bad.py").write_text(
                "import os\n"
                "import subprocess\n"
                "from pathlib import Path\n"
                "from ..adapters import store\n\n"
                "def f(x):\n"
                "    open('a.txt')\n"
                "    Path(x).resolve()\n"
                "    try:\n"
                "        return store\n"
                "    except Exception:\n"
                "        pass\n",
                encoding="utf-8",
            )
            res = _run_py(PURITY, "--repo", str(repo), "--json")
            self.assertEqual(res.returncode, 1, msg=res.stdout + res.stderr)
            codes = {f["code"] for f in json.loads(res.stdout)["findings"]}
            self.assertIn("PY_CORE_FORBIDDEN_IMPORT", codes)
            self.assertIn("PY_CORE_IO_CALL", codes)
            self.assertIn("PY_EMPTY_EXCEPT", codes)

    def test_purity_missing_dir_and_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            empty = base / "empty"
            empty.mkdir()
            miss = _run_py(PURITY, "--repo", str(empty), "--json")
            self.assertEqual(miss.returncode, 2)
            skip = _run_py(PURITY, "--repo", str(empty), "--deferred", "--json")
            self.assertEqual(skip.returncode, 77)
            self.assertEqual(json.loads(skip.stdout)["status"], "SKIPPED")

            esc_repo = base / "esc"
            (esc_repo / "src" / "pkg").mkdir(parents=True)
            outside = base / "outside"
            outside.mkdir()
            (outside / "leak.py").write_text("x = 1\n", encoding="utf-8")
            (esc_repo / "src" / "pkg" / "core").symlink_to(outside)
            esc_res = _run_py(PURITY, "--repo", str(esc_repo), "--json")
            self.assertEqual(esc_res.returncode, 2)
            self.assertEqual(json.loads(esc_res.stdout)["findings"][0]["code"], "PY_PATH_INVALID")

            # File-level symlink escape & symlink loop both fail closed with exit 2 JSON
            file_esc = base / "file-esc"
            (file_esc / "src" / "pkg" / "core").mkdir(parents=True)
            secret = base / "secret.py"
            secret.write_text("import os\n", encoding="utf-8")
            (file_esc / "src" / "pkg" / "core" / "link.py").symlink_to(secret)
            file_esc_res = _run_py(PURITY, "--repo", str(file_esc), "--json")
            self.assertEqual(file_esc_res.returncode, 2)
            self.assertEqual(json.loads(file_esc_res.stdout)["findings"][0]["code"], "PY_PATH_INVALID")

            loop_repo = base / "loop-py"
            (loop_repo / "src" / "pkg" / "core").mkdir(parents=True)
            loop_file = loop_repo / "src" / "pkg" / "core" / "loop.py"
            loop_file.symlink_to(loop_file)
            loop_res = _run_py(PURITY, "--repo", str(loop_repo), "--json")
            self.assertEqual(loop_res.returncode, 2)
            self.assertEqual(json.loads(loop_res.stdout)["findings"][0]["code"], "PY_PATH_INVALID")

    def test_toolchain_rejects_flag_injection_and_bad_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "tc-sec"
            repo.mkdir()
            inj = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--target=--help", "--json")
            self.assertEqual(inj.returncode, 2)
            self.assertEqual(json.loads(inj.stdout)["findings"][0]["code"], "PY_PATH_INVALID")
            bad_to = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--timeout", "nan", "--json")
            self.assertEqual(bad_to.returncode, 2)
            self.assertEqual(json.loads(bad_to.stdout)["findings"][0]["code"], "PY_CHECK_INVALID")

    def test_toolchain_missing_tool_and_ruff_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "tc-py"
            repo.mkdir()
            (repo / "mod.py").write_text("import os\n", encoding="utf-8")

            miss = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--json", env_extra={"PATH": ""})
            self.assertEqual(miss.returncode, 2)
            self.assertEqual(json.loads(miss.stdout)["findings"][0]["code"], "PY_TOOL_MISSING")

            skip = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--deferred", "--json", env_extra={"PATH": ""})
            self.assertEqual(skip.returncode, 77)
            self.assertEqual(json.loads(skip.stdout)["status"], "SKIPPED")

            if shutil.which("ruff") is not None:
                bad = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--json")
                self.assertEqual(bad.returncode, 1, msg=bad.stdout + bad.stderr)
                self.assertTrue(any(f["code"].startswith("PY_RUFF_") for f in json.loads(bad.stdout)["findings"]))

                (repo / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")
                good = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "ruff", "--json")
                self.assertEqual(good.returncode, 0, msg=good.stdout + good.stderr)
                self.assertEqual(json.loads(good.stdout)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
