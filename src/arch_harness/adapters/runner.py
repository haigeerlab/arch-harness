"""Safe subprocess runner with argv/sh boundary, timeout, and process-group cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _terminate_process_group(proc: subprocess.Popen[str]) -> None:
    """Terminate the entire spawned process group via SIGTERM then SIGKILL."""
    pgid = proc.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        proc.poll()
        if not _group_alive(pgid):
            break
        time.sleep(0.05)
    if _group_alive(pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        pass


def run_gate_command(
    command: str | tuple[str, ...],
    cwd: Path,
    timeout_sec: float = 120.0,
) -> tuple[int | None, bool, int, str, str]:
    """Run a gate command in its own process group with hard timeout.

    Returns (exit_code, timed_out, duration_ms, stdout, stderr).
    """
    argv = ["/bin/sh", "-c", command] if isinstance(command, str) else list(command)
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd.resolve()),
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        return 127, False, duration_ms, "", str(exc)

    try:
        stdout, stderr = proc.communicate(timeout=timeout_sec)
        duration_ms = int((time.monotonic() - start) * 1000)
        return proc.returncode, False, duration_ms, stdout, stderr
    except subprocess.TimeoutExpired:
        _terminate_process_group(proc)
        try:
            stdout, stderr = proc.communicate(timeout=1.0)
        except Exception:
            stdout, stderr = "", ""
        duration_ms = int((time.monotonic() - start) * 1000)
        return None, True, duration_ms, stdout, stderr
