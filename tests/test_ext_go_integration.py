"""Dual-path integration tests for thin Layer-3 `ext-go`."""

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
PURITY = ROOT / "extensions" / "ext-go" / "bin" / "check_go_purity.py"
TOOLCHAIN = ROOT / "extensions" / "ext-go" / "bin" / "check_go_toolchain.py"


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


class ExtGoIntegrationTests(unittest.TestCase):
    def test_missing_go_toolchain_strict_and_deferred(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "go-app"
            (repo / "internal" / "core").mkdir(parents=True)
            (repo / "internal" / "core" / "calc.go").write_text("package core\n", encoding="utf-8")

            miss_p = _run_py(PURITY, "--repo", str(repo), "--json", env_extra={"PATH": ""})
            self.assertEqual(miss_p.returncode, 2)
            self.assertEqual(json.loads(miss_p.stdout)["findings"][0]["code"], "GO_TOOL_MISSING")

            skip_p = _run_py(PURITY, "--repo", str(repo), "--deferred", "--json", env_extra={"PATH": ""})
            self.assertEqual(skip_p.returncode, 77)
            self.assertEqual(json.loads(skip_p.stdout)["status"], "SKIPPED")

            miss_t = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "vet", "--json", env_extra={"PATH": ""})
            self.assertEqual(miss_t.returncode, 2)
            self.assertEqual(json.loads(miss_t.stdout)["findings"][0]["code"], "GO_TOOL_MISSING")

            skip_t = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "vet", "--deferred", "--json", env_extra={"PATH": ""})
            self.assertEqual(skip_t.returncode, 77)
            self.assertEqual(json.loads(skip_t.stdout)["status"], "SKIPPED")

    def test_go_purity_and_toolchain_live(self) -> None:
        if shutil.which("go") is None or shutil.which("gofmt") is None:
            self.skipTest("go/gofmt not installed")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "go-sample"
            core = repo / "internal" / "core"
            core.mkdir(parents=True)
            (repo / "go.mod").write_text("module example.com/sample\n\ngo 1.21\n", encoding="utf-8")
            (core / "calc.go").write_text("package core\n\nfunc Add(a, b int) int {\n\treturn a + b\n}\n", encoding="utf-8")
            (core / "calc_test.go").write_text(
                'package core\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(1, 2) != 3 {\n\t\tt.Fatal("bad")\n\t}\n}\n',
                encoding="utf-8",
            )

            ok_p = _run_py(PURITY, "--repo", str(repo), "--json")
            self.assertEqual(ok_p.returncode, 0, msg=ok_p.stdout + ok_p.stderr)
            self.assertEqual(json.loads(ok_p.stdout)["status"], "PASS")

            ok_t = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "gofmt,vet,test-race", "--json")
            self.assertEqual(ok_t.returncode, 0, msg=ok_t.stdout + ok_t.stderr)
            self.assertEqual(json.loads(ok_t.stdout)["status"], "PASS")

            # Inject forbidden imports + empty err branch + bad formatting
            (core / "bad.go").write_text(
                'package core\n\nimport (\n\t"example.com/sample/internal/adapters"\n\t"os/exec"\n)\n\n'
                "func Bad(err error) {\n\t_ = exec.Command\n\t_ = adapters.Ping\n\tif err != nil {}\n}\n",
                encoding="utf-8",
            )
            bad_p = _run_py(PURITY, "--repo", str(repo), "--json")
            self.assertEqual(bad_p.returncode, 1, msg=bad_p.stdout + bad_p.stderr)
            codes = {f["code"] for f in json.loads(bad_p.stdout)["findings"]}
            self.assertIn("GO_CORE_FORBIDDEN_IMPORT", codes)
            self.assertIn("GO_EMPTY_ERR_BRANCH", codes)

            (core / "bad.go").write_text("package core\nfunc   Unfmt()  int{return 1}\n", encoding="utf-8")
            bad_fmt = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "gofmt", "--json")
            self.assertEqual(bad_fmt.returncode, 1, msg=bad_fmt.stdout + bad_fmt.stderr)
            self.assertEqual(json.loads(bad_fmt.stdout)["findings"][0]["code"], "GO_UNFORMATTED")

            # Flag injection and file-level symlink escape must fail closed with exit 2
            inj = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "test-race", "--target=-exec=/bin/echo", "--json")
            self.assertEqual(inj.returncode, 2, msg=inj.stdout + inj.stderr)
            self.assertEqual(json.loads(inj.stdout)["findings"][0]["code"], "GO_PATH_INVALID")

            bad_to = _run_py(TOOLCHAIN, "--repo", str(repo), "--checks", "vet", "--timeout", "-1", "--json")
            self.assertEqual(bad_to.returncode, 2)
            self.assertEqual(json.loads(bad_to.stdout)["findings"][0]["code"], "GO_CHECK_INVALID")

            outside = Path(tmp) / "outside.go"
            outside.write_text('package core\nimport "os"\nvar _ = os.Args\n', encoding="utf-8")
            (core / "link.go").symlink_to(outside)
            esc = _run_py(PURITY, "--repo", str(repo), "--json")
            self.assertEqual(esc.returncode, 2, msg=esc.stdout + esc.stderr)
            self.assertEqual(json.loads(esc.stdout)["findings"][0]["code"], "GO_PATH_INVALID")


if __name__ == "__main__":
    unittest.main()
