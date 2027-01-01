import io
import subprocess
import sys
from pathlib import Path

import pytest

if sys.platform != "linux":
    pytest.skip("Linux backend tests require Linux", allow_module_level=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "linux"))

from highnet_linux.vm import _spawn_qemu_with_accel_fallback


class _ExitedProcess:
    pid = 123

    def __init__(self, message: bytes):
        self.stderr = io.BytesIO(message)

    def wait(self, timeout=None):
        return 1


class _RunningProcess:
    pid = 456
    stderr = io.BytesIO()

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("qemu", timeout)


def test_hvf_startup_failure_retries_with_tcg(monkeypatch):
    commands = []
    processes = iter([
        _ExitedProcess(b"Could not access HVF; hypervisor entitlement unavailable"),
        _RunningProcess(),
    ])

    def popen(command, **_kwargs):
        commands.append(list(command))
        return next(processes)

    monkeypatch.setattr(subprocess, "Popen", popen)
    process, accel, fell_back = _spawn_qemu_with_accel_fallback(
        ["qemu-system-x86_64", "-accel", "hvf", "-m", "2048"], "hvf",
    )

    assert process.pid == 456
    assert accel == "tcg"
    assert fell_back is True
    assert commands[0][commands[0].index("-accel") + 1] == "hvf"
    assert commands[1][commands[1].index("-accel") + 1] == "tcg"


def test_non_hvf_startup_failure_is_not_retried(monkeypatch):
    commands = []

    def popen(command, **_kwargs):
        commands.append(list(command))
        return _ExitedProcess(b"missing machine type")

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(RuntimeError, match="QEMU exited during startup"):
        _spawn_qemu_with_accel_fallback(
            ["qemu-system-x86_64", "-accel", "tcg"], "tcg",
        )
    assert len(commands) == 1
