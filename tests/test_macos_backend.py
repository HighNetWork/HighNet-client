from __future__ import annotations

import plistlib
import sys
import threading
import types
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS backend tests require macOS", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from highnet_linux import app, identity, paths, rpc, tui_launcher, vm
from highnet_linux import __main__ as main_module


def test_macos_machine_uuid_uses_ioreg(monkeypatch):
    monkeypatch.setattr(identity.sys, "platform", "darwin")
    monkeypatch.setattr(
        identity.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            stdout='"IOPlatformUUID" = "50E0F4A3-AA74-5652-A041-7E674345D20B"'
        ),
    )

    assert identity._machine_uuid() == str(uuid.UUID("50E0F4A3-AA74-5652-A041-7E674345D20B"))


def test_macos_machine_uuid_fails_closed_when_platform_uuid_is_missing(monkeypatch):
    monkeypatch.setattr(identity.sys, "platform", "darwin")
    monkeypatch.setattr(identity.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout="no UUID"))

    with pytest.raises(RuntimeError, match="Could not read IOPlatformUUID"):
        identity._machine_uuid()


def test_macos_paths_use_application_support(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("HIGHNET_DATA_DIR", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

    assert paths.data_dir() == tmp_path / "Library" / "Application Support" / "HighNet"
    assert paths.config_dir() == paths.data_dir() / "config"


def test_macos_autostart_writes_user_launch_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(app.sys, "platform", "darwin")
    monkeypatch.setattr(app.sys, "frozen", True, raising=False)
    monkeypatch.setattr(app.sys, "executable", str(tmp_path / "HighNet.app" / "Contents" / "MacOS" / "HighNet"))
    monkeypatch.setattr(app.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HIGHNET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config-root"))
    calls = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", fake_run)

    assert app._set_autostart(True) == (True, None)
    unit = tmp_path / "Library" / "LaunchAgents" / "com.highnet.vm.plist"
    payload = plistlib.loads(unit.read_bytes())
    assert payload["Label"] == "com.highnet.vm"
    assert payload["ProgramArguments"] == [
        str(tmp_path / "HighNet.app" / "Contents" / "MacOS" / "highnet-vm"),
        "start",
    ]
    assert payload["EnvironmentVariables"]["HIGHNET_DATA_DIR"] == str(tmp_path / "data")
    assert calls == [
        ["/bin/launchctl", "bootstrap", "gui/501", str(unit)]
    ]
    assert app._autostart_enabled()

    assert app._set_autostart(False) == (True, None)
    assert not unit.exists()
    assert calls[-1] == ["/bin/launchctl", "bootout", "gui/501/com.highnet.vm"]


def test_macos_pid_check_uses_process_command_line(monkeypatch):
    monkeypatch.setattr(vm.sys, "platform", "darwin")
    monkeypatch.setattr(vm.os, "kill", lambda *_args: None)
    monkeypatch.setattr(
        vm.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="qemu-system-x86_64 -name highnet-linux"),
    )

    assert vm.VmManager._pid_alive(4321)


def test_macos_pid_check_rejects_an_unrelated_process(monkeypatch):
    monkeypatch.setattr(vm.sys, "platform", "darwin")
    monkeypatch.setattr(vm.os, "kill", lambda *_args: None)
    monkeypatch.setattr(
        vm.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="python3 other-process.py"),
    )

    assert not vm.VmManager._pid_alive(4321)


def test_bundled_tui_runtime_resolves_from_pyinstaller_resources(monkeypatch, tmp_path):
    monkeypatch.delenv("HIGHNET_TUI_RUNTIME", raising=False)
    monkeypatch.setattr(tui_launcher.sys, "_MEIPASS", str(tmp_path), raising=False)

    assert tui_launcher._tui_runtime() == str(tmp_path / "highnet-tui-runtime")


def test_macos_gui_uses_native_webview_by_default(monkeypatch):
    calls = []
    finished = threading.Event()

    class FakeServer:
        def serve_forever(self):
            calls.append("serve")
            finished.set()

        def shutdown(self):
            calls.append("shutdown")

    fake_webview = types.SimpleNamespace(
        create_window=lambda *args, **kwargs: calls.append(("window", args, kwargs)),
        start=lambda: calls.append("webview-start"),
    )
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(main_module.sys, "platform", "darwin")
    monkeypatch.setattr(main_module.sys, "argv", ["HighNet"])
    monkeypatch.setattr(main_module, "make_server", lambda *args, **kwargs: FakeServer())
    monkeypatch.setattr(main_module, "create_app", lambda **kwargs: object())
    monkeypatch.setattr(main_module, "data_dir", lambda: Path("/tmp/highnet-test"))

    assert main_module.main() == 0
    assert finished.wait(timeout=1)
    assert any(item[0] == "window" for item in calls if isinstance(item, tuple))
    assert "webview-start" in calls
    assert "shutdown" in calls


def test_macos_qemu_is_available_only_when_system_and_image_tools_exist(monkeypatch):
    paths_by_name = {
        "qemu-system-x86_64": "/opt/homebrew/bin/qemu-system-x86_64",
        "qemu-img": "/opt/homebrew/bin/qemu-img",
    }
    monkeypatch.setattr(vm.shutil, "which", lambda name: paths_by_name.get(name))
    monkeypatch.setattr(vm.sys, "platform", "darwin")
    assert vm.VmManager.qemu_available()


def test_macos_qemu_resolves_bundled_tools_from_pyinstaller_resources(monkeypatch, tmp_path):
    monkeypatch.setattr(vm.sys, "platform", "darwin")
    monkeypatch.setattr(vm.sys, "executable", str(tmp_path / "Contents" / "MacOS" / "HighNet"))
    monkeypatch.setattr(vm.sys, "_MEIPASS", str(tmp_path / "Contents" / "Frameworks"), raising=False)
    monkeypatch.setattr(vm.shutil, "which", lambda _name: None)
    qemu = tmp_path / "Contents" / "Frameworks" / "qemu" / "bin"
    qemu.mkdir(parents=True)
    for name in ("qemu-system-x86_64", "qemu-img"):
        tool = qemu / name
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)

    assert vm.VmManager.qemu_path() == str(qemu / "qemu-system-x86_64")
    assert vm.VmManager.qemu_img_path() == str(qemu / "qemu-img")


def _write_metal_rpc_fixture(tmp_path):
    import hashlib
    import json

    root = tmp_path / "metal-runtime"
    server = root / "bin" / "ggml-rpc-server"
    library = root / "lib" / "libggml-metal.1.dylib"
    server.parent.mkdir(parents=True)
    library.parent.mkdir(parents=True)
    server.write_bytes(b"mock pinned RPC server")
    server.chmod(0o755)
    library.write_bytes(b"mock Metal library")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "release": "b13070",
        "host": {"os": "darwin", "architecture": rpc.platform.machine()},
        "server_executable": {"relative_path": "bin/ggml-rpc-server", "sha256": digest(server)},
        "libraries": [{"relative_path": "lib/libggml-metal.1.dylib", "sha256": digest(library)}],
    }
    (root / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_macos_metal_runtime_root_finds_pyinstaller_frameworks_payload(tmp_path, monkeypatch):
    monkeypatch.delenv("HIGHNET_METAL_RUNTIME_DIR", raising=False)
    contents = tmp_path / "HighNet.app" / "Contents"
    module = contents / "Frameworks" / "highnet_linux" / "rpc.py"
    module.parent.mkdir(parents=True)
    module.write_text("# fixture", encoding="utf-8")
    expected = contents / "Frameworks" / "metal-runtime"
    expected.mkdir(parents=True)
    (expected / "MANIFEST.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rpc, "__file__", str(module))

    assert rpc.metal_runtime_root() == expected


def test_macos_metal_probe_selects_only_metal_gpu(tmp_path, monkeypatch):
    root = _write_metal_rpc_fixture(tmp_path)
    monkeypatch.setenv("HIGHNET_METAL_RUNTIME_DIR", str(root))
    seen = []

    def fake_run(command, **_kwargs):
        seen.append(command)
        return SimpleNamespace(
            returncode=1,
            stdout=(
                "available devices:\n"
                "  MTL0: Intel(R) Iris(TM) Plus Graphics 640 (1536 MiB, 1531 MiB free)\n"
                "  CPU: Intel CPU (8192 MiB, 8192 MiB free)\n"
            ),
        )

    monkeypatch.setattr(rpc.subprocess, "run", fake_run)
    report = rpc._probe_metal()

    assert report["state"] == "candidate"
    assert report["devices"][0]["index"] == "MTL0"
    assert report["devices"][0]["name"] == "Intel(R) Iris(TM) Plus Graphics 640"
    assert seen[0][1:5] == ["--device", "HIGHNET_DEVICE_PROBE_INVALID", "--port", str(rpc.RPC_PORT)]


def test_macos_metal_probe_has_clean_no_device_fallback(tmp_path, monkeypatch):
    root = _write_metal_rpc_fixture(tmp_path)
    monkeypatch.setenv("HIGHNET_METAL_RUNTIME_DIR", str(root))
    monkeypatch.setattr(rpc.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout="No devices found\n  CPU: Intel CPU\n"))

    report = rpc._probe_metal()

    assert report["state"] == "unavailable"
    assert report["devices"] == []
    assert report["reason"] == "No usable Metal GPU was detected on this Mac."


def test_macos_metal_rpc_start_binds_loopback_and_selects_device(tmp_path, monkeypatch):
    server = tmp_path / "ggml-rpc-server"
    server.write_bytes(b"mock")
    report = {
        "backends": {
            "metal": {
                "name": "Metal",
                "state": "candidate",
                "devices": [{"index": "MTL0", "name": "Iris"}],
                "server_path": str(server),
                "backend_dir": str(tmp_path),
            }
        }
    }
    monkeypatch.setattr(rpc, "probe", lambda: report)
    monkeypatch.setattr(rpc.sys, "platform", "darwin")

    class Listener:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def connect_ex(self, _address):
            return 111

    class Connection:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False

    class Process:
        def __init__(self, command, **kwargs):
            self.command = command
            self.kwargs = kwargs
        def poll(self):
            return None

    monkeypatch.setattr(rpc.socket, "socket", lambda *_args: Listener())
    monkeypatch.setattr(rpc.socket, "create_connection", lambda *_args, **_kwargs: Connection())
    monkeypatch.setattr(rpc.subprocess, "Popen", Process)

    proc, name, devices = rpc.start(backend="llama")

    assert name == "Metal"
    assert devices[0]["index"] == "MTL0"
    assert proc.command == [str(server), "--host", "127.0.0.1", "--port", "50052", "--device", "MTL0"]
