"""Tests for core.gate_policy and adapters.runner including process-group timeout cleanup."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from arch_harness.adapters.runner import run_gate_command
from arch_harness.core.gate_policy import GateRunInput, evaluate_gates, select_gates_for_stage
from arch_harness.core.manifest import GateSpec


class GateTests(unittest.TestCase):
    def test_evaluate_gates_matrix(self) -> None:
        status, code, skipped, records, findings = evaluate_gates(
            [
                GateRunInput("g1", "deferred", False, None, False),
                GateRunInput("g2", "deferred", True, 77, False),
            ]
        )
        self.assertEqual((status, code, skipped), ("SKIPPED", 0, 2))
        self.assertEqual(findings, [])
        self.assertEqual([r["status"] for r in records], ["SKIPPED", "SKIPPED"])

        status, code, skipped, _, findings = evaluate_gates(
            [
                GateRunInput("ok", "enabled", True, 0, False),
                GateRunInput("na_err", "enabled", True, 77, False),
            ]
        )
        self.assertEqual((status, code, skipped), ("FAIL", 1, 0))
        self.assertEqual([f.code for f in findings], ["GAT_UNEXPECTED_NA"])

        status, code, _, _, findings = evaluate_gates(
            [
                GateRunInput("bad", "enabled", True, 3, False),
                GateRunInput("slow", "enabled", True, None, True),
            ]
        )
        self.assertEqual((status, code), ("FAIL", 1))
        self.assertEqual({f.code for f in findings}, {"GAT_CMD_FAILED", "GAT_CMD_TIMEOUT"})

    def test_select_gates_for_stage_cumulative_and_unverified(self) -> None:
        gates = {
            "unit": GateSpec("unit", "enabled", None, ("echo", "u"), stage="module"),
            "int": GateSpec("int", "enabled", None, ("echo", "i"), stage="milestone"),
            "e2e": GateSpec("e2e", "enabled", None, ("echo", "e"), stage="final"),
        }
        all_sel, all_notes = select_gates_for_stage(gates, None)
        self.assertEqual([g.name for g in all_sel], ["unit", "int", "e2e"])
        self.assertEqual(all_notes, [])

        mod_sel, mod_notes = select_gates_for_stage(gates, "module")
        self.assertEqual([g.name for g in mod_sel], ["unit"])
        self.assertEqual(len(mod_notes), 2)
        self.assertTrue(any("int" in n and "milestone" in n for n in mod_notes))
        self.assertTrue(any("e2e" in n and "final" in n for n in mod_notes))

        ms_sel, ms_notes = select_gates_for_stage(gates, "milestone")
        self.assertEqual([g.name for g in ms_sel], ["unit", "int"])
        self.assertEqual(len(ms_notes), 1)
        self.assertIn("e2e", ms_notes[0])

        fin_sel, fin_notes = select_gates_for_stage(gates, "final")
        self.assertEqual([g.name for g in fin_sel], ["unit", "int", "e2e"])
        self.assertEqual(fin_notes, [])

    def test_runner_argv_and_shell_string(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            code, timed_out, _, out, _ = run_gate_command(
                (sys.executable, "-c", "print('argv-ok')"),
                cwd=cwd,
                timeout_sec=10.0,
            )
            self.assertEqual((code, timed_out), (0, False))
            self.assertIn("argv-ok", out)

            code, timed_out, _, out, _ = run_gate_command(
                "echo shell-ok",
                cwd=cwd,
                timeout_sec=10.0,
            )
            self.assertEqual((code, timed_out), (0, False))
            self.assertIn("shell-ok", out)

    def test_runner_timeout_kills_process_group_when_parent_exits_on_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            pid_file = cwd / "grandchild.pid"
            script = (
                f"{sys.executable} -c 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)' & "
                f"echo $! > {pid_file}; "
                "sleep 30"
            )
            code, timed_out, _, _, _ = run_gate_command(script, cwd=cwd, timeout_sec=0.8)
            self.assertIsNone(code)
            self.assertTrue(timed_out)
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            alive = True
            for _ in range(20):
                try:
                    os.kill(child_pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    alive = False
                    break
            self.assertFalse(alive, f"SIGTERM-ignoring grandchild PID {child_pid} survived group SIGKILL")

    def test_runner_timeout_kills_process_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            pid_file = cwd / "child.pid"
            script = (
                f"{sys.executable} -c 'import time; time.sleep(30)' & "
                f"echo $! > {pid_file}; "
                "wait"
            )
            code, timed_out, _, _, _ = run_gate_command(script, cwd=cwd, timeout_sec=0.8)
            self.assertIsNone(code)
            self.assertTrue(timed_out)
            self.assertTrue(pid_file.is_file())
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            # Give the OS a brief moment to reap the killed child process.
            alive = True
            for _ in range(20):
                try:
                    os.kill(child_pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    alive = False
                    break
            self.assertFalse(alive, f"Grandchild PID {child_pid} survived timeout killpg")


    def test_output_tail_included_only_on_failure_and_redacted_in_cli(self) -> None:
        _, _, _, records, _ = evaluate_gates(
            [
                GateRunInput("ok", "enabled", True, 0, False, output_tail="should omit"),
                GateRunInput("skip", "deferred", True, 77, False, output_tail="should omit"),
                GateRunInput("bad", "enabled", True, 1, False, output_tail="AssertionError: fail"),
                GateRunInput("slow", "enabled", True, None, True, output_tail="timeout tail"),
            ]
        )
        by_name = {r["name"]: r for r in records}
        self.assertNotIn("outputTail", by_name["ok"])
        self.assertNotIn("outputTail", by_name["skip"])
        self.assertEqual(by_name["bad"]["outputTail"], "AssertionError: fail")
        self.assertEqual(by_name["slow"]["outputTail"], "timeout tail")

        from arch_harness.cli.main import _build_gate_output_tail

        fake_tok = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz1234"
        boundary_secret = "ghp_" + "BoundaryTailLeakCheck1234567890"
        # Place secret with word boundaries so it spans across the 2048-char truncation boundary.
        tail = _build_gate_output_tail(
            ("p" * 20) + " " + boundary_secret + " " + ("x" * 2025),
            f"err={fake_tok}",
            max_chars=2048,
        )
        assert tail is not None
        self.assertTrue(tail.startswith("..."))
        self.assertLessEqual(len(tail), 2048)
        self.assertNotIn(fake_tok, tail)
        self.assertNotIn("BoundaryTailLeakCheck1234567890", tail)
        self.assertIn("***", tail)


if __name__ == "__main__":
    unittest.main()
