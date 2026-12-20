"""Architectural invariants: core/ must stay pure and zero-I/O."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent / "src" / "arch_harness" / "core"
FORBIDDEN_IMPORTS = frozenset({"subprocess", "os", "shutil", "socket", "urllib", "http", "pathlib"})
FORBIDDEN_CALL_NAMES = frozenset({"open", "resolve"})


class CorePurityInvariantsTests(unittest.TestCase):
    def test_core_has_no_io_or_adapter_imports(self) -> None:
        py_files = sorted(CORE_DIR.glob("*.py"))
        self.assertGreater(len(py_files), 0)
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{path.name}: forbidden import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{path.name}: forbidden import from {node.module}")
                    self.assertFalse(
                        node.module.startswith("arch_harness.adapters"),
                        f"{path.name}: core must not import adapters",
                    )
                    self.assertFalse(
                        node.module.startswith("arch_harness.cli"),
                        f"{path.name}: core must not import cli",
                    )
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        self.assertNotIn(
                            node.func.id,
                            FORBIDDEN_CALL_NAMES,
                            f"{path.name}: forbidden call {node.func.id}()",
                        )
                    elif isinstance(node.func, ast.Attribute):
                        self.assertNotIn(
                            node.func.attr,
                            FORBIDDEN_CALL_NAMES,
                            f"{path.name}: forbidden method call .{node.func.attr}()",
                        )


if __name__ == "__main__":
    unittest.main()
