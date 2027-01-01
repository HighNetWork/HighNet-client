from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from highnet_linux import identity


def test_macos_machine_uuid_uses_ioreg(monkeypatch):
    calls = []
    monkeypatch.setattr(identity.sys, "platform", "darwin")
    monkeypatch.setattr(identity.shutil, "which", lambda name: "/usr/sbin/ioreg")

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            stdout='+-o Root <class IORegistryEntry>\n  "IOPlatformUUID" = '
            '"01234567-89ab-cdef-0123-456789abcdef"\n'
        )

    monkeypatch.setattr(identity.subprocess, "run", fake_run)

    assert identity._machine_uuid() == "01234567-89ab-cdef-0123-456789abcdef"
    assert calls == [
        (
            ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            {"check": True, "capture_output": True, "text": True, "timeout": 10},
        )
    ]


def test_macos_machine_uuid_rejects_malformed_ioreg_output(monkeypatch):
    monkeypatch.setattr(identity.sys, "platform", "darwin")
    monkeypatch.setattr(identity.shutil, "which", lambda _name: "/usr/sbin/ioreg")
    monkeypatch.setattr(
        identity.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout='"IOPlatformUUID" = "not-a-uuid"'),
    )

    with pytest.raises(RuntimeError, match="invalid IOPlatformUUID"):
        identity._machine_uuid()


def test_macos_machine_uuid_reports_ioreg_failure(monkeypatch):
    monkeypatch.setattr(identity.sys, "platform", "darwin")
    monkeypatch.setattr(identity.shutil, "which", lambda _name: "/usr/sbin/ioreg")

    def fail(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "ioreg")

    monkeypatch.setattr(identity.subprocess, "run", fail)

    with pytest.raises(RuntimeError, match="Could not read the macOS platform UUID"):
        identity._machine_uuid()
