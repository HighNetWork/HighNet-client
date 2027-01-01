import os
import subprocess
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import start_vm


def _tui_bundle(tmp_path):
    bundle = tmp_path / "bundle"
    (bundle / "tui").mkdir(parents=True)
    (bundle / "qemu").mkdir()
    (bundle / "qemu" / "qemu-system-x86_64.exe").write_bytes(b"fixture")
    (bundle / "tui" / "highnet-tui-runtime.exe").write_bytes(b"fixture")
    return bundle


class _FreeSocket:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def connect_ex(self, _address):
        return 1


class _OccupiedSocket(_FreeSocket):
    def connect_ex(self, _address):
        return 0


class _ApiResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps({"token": "test"}).encode()


def test_tui_reports_existing_vm_conflict_without_starting_api(tmp_path, monkeypatch):
    bundle = _tui_bundle(tmp_path)
    console_streams = (start_vm.sys.stdin, start_vm.sys.stdout, start_vm.sys.stderr)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (SimpleNamespace(pid=4321, poll=lambda: None), "user NAT"))
    monkeypatch.setattr(start_vm, "_qemu_runtime_owner", lambda _pid: "gui")
    run_server = []
    monkeypatch.setattr(start_vm, "is_admin", lambda: True)
    monkeypatch.setattr(start_vm, "get_gui_static_dir", lambda: str(tmp_path / "dist"))
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: (run_server.append((a, k)) or SimpleNamespace(wait=lambda: 0)))
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18765")
    import gui_server
    monkeypatch.setattr(gui_server, "run_server", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not start API for another VM")))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert len(run_server) == 1
    assert "VM already running in another HighNet session" in run_server[0][1]["env"]["HIGHNET_TUI_STARTUP_ERROR"]
    assert "creationflags" not in run_server[0][1]
    assert run_server[0][1]["stdin"] is console_streams[0]
    assert run_server[0][1]["stdout"] is console_streams[1]
    assert run_server[0][1]["stderr"] is console_streams[2]


def test_tui_reconnects_to_its_own_orphaned_vm_without_starting_duplicate_services(tmp_path, monkeypatch):
    bundle = _tui_bundle(tmp_path)
    existing_qemu = SimpleNamespace(pid=9876, poll=lambda: None)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (existing_qemu, "user NAT"))
    monkeypatch.setattr(start_vm, "_qemu_runtime_owner", lambda pid: "tui" if pid == 9876 else "unknown")
    monkeypatch.setattr(start_vm, "get_gui_static_dir", lambda: str(tmp_path / "frontend"))
    monkeypatch.setattr(start_vm.socket, "socket", lambda *a, **k: _FreeSocket())
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18768")
    import gui_server
    api_calls = []
    monkeypatch.setattr(gui_server, "run_server", lambda **kwargs: (api_calls.append(kwargs) or "http://127.0.0.1:18768", object()))
    monkeypatch.setattr(start_vm.urllib.request, "urlopen", lambda *a, **k: _ApiResponse())
    launches = []
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: (launches.append((a, k)) or SimpleNamespace(wait=lambda: 0)))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert api_calls == [{"host": "127.0.0.1", "port": 18768, "static_dir": str(tmp_path / "frontend"), "allow_existing_qemu_attach": True}]
    assert launches[0][1]["env"]["HIGHNET_API_URL"] == "http://127.0.0.1:18768"
    assert "HIGHNET_TUI_STARTUP_ERROR" not in launches[0][1]["env"]


def test_tui_reuses_only_its_own_api_for_the_same_running_qemu(tmp_path, monkeypatch):
    bundle = _tui_bundle(tmp_path)
    existing_qemu = SimpleNamespace(pid=9877, poll=lambda: None)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (existing_qemu, "user NAT"))
    monkeypatch.setattr(start_vm, "_qemu_runtime_owner", lambda _pid: "tui")
    monkeypatch.setattr(start_vm, "_api_listener_is_tui_owned", lambda _port: True)
    monkeypatch.setattr(start_vm, "_api_reports_running_pid", lambda _url, pid: pid == 9877)
    monkeypatch.setattr(start_vm.socket, "socket", lambda *a, **k: _OccupiedSocket())
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18769")
    import gui_server
    monkeypatch.setattr(gui_server, "run_server", lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("must reuse the same TUI API, not start a duplicate listener")
    ))
    monkeypatch.setattr(start_vm.urllib.request, "urlopen", lambda *a, **k: _ApiResponse())
    launches = []
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: (launches.append((a, k)) or SimpleNamespace(wait=lambda: 0)))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert launches[0][1]["env"]["HIGHNET_API_URL"] == "http://127.0.0.1:18769"
    assert "HIGHNET_TUI_STARTUP_ERROR" not in launches[0][1]["env"]


def test_tui_starts_api_without_existing_gui_or_qemu(tmp_path, monkeypatch):
    bundle = _tui_bundle(tmp_path)
    console_streams = (start_vm.sys.stdin, start_vm.sys.stdout, start_vm.sys.stderr)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (None, None))
    monkeypatch.setattr(start_vm, "get_gui_static_dir", lambda: str(tmp_path / "frontend"))
    monkeypatch.setattr(start_vm.socket, "socket", lambda *a, **k: _FreeSocket())
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18766")
    import gui_server
    api_calls = []
    monkeypatch.setattr(gui_server, "run_server", lambda **kwargs: (api_calls.append(kwargs) or "http://127.0.0.1:18766", object()))
    monkeypatch.setattr(start_vm.urllib.request, "urlopen", lambda *a, **k: _ApiResponse())
    child = SimpleNamespace(wait=lambda: 0)
    launch_calls = []
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: (launch_calls.append((a, k)) or child))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert api_calls == [{"host": "127.0.0.1", "port": 18766, "static_dir": str(tmp_path / "frontend"), "allow_existing_qemu_attach": False}]
    assert launch_calls[0][0][0] == [str(bundle / "tui" / "highnet-tui-runtime.exe")]
    assert launch_calls[0][1]["env"]["HIGHNET_API_URL"] == "http://127.0.0.1:18766"
    assert launch_calls[0][1]["stdin"] is console_streams[0]
    assert launch_calls[0][1]["stdout"] is console_streams[1]
    assert launch_calls[0][1]["stderr"] is console_streams[2]
    assert "HIGHNET_TUI_STARTUP_ERROR" not in launch_calls[0][1]["env"]


def test_tui_suppresses_backend_access_logs_on_the_terminal(tmp_path, monkeypatch, capsys):
    bundle = _tui_bundle(tmp_path)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (None, None))
    monkeypatch.setattr(start_vm, "get_gui_static_dir", lambda: str(tmp_path / "frontend"))
    monkeypatch.setattr(start_vm.socket, "socket", lambda *a, **k: _FreeSocket())
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18770")
    import gui_server
    def noisy_server(**kwargs):
        print("127.0.0.1 GET /api/status 200")
        return "http://127.0.0.1:18770", object()
    monkeypatch.setattr(gui_server, "run_server", noisy_server)
    monkeypatch.setattr(start_vm.urllib.request, "urlopen", lambda *a, **k: _ApiResponse())
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: SimpleNamespace(wait=lambda: 0))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert "127.0.0.1 GET /api/status 200" not in capsys.readouterr().out


def test_tui_reports_api_port_conflict_without_starting_a_second_api(tmp_path, monkeypatch):
    bundle = _tui_bundle(tmp_path)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: str(bundle))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (None, None))
    monkeypatch.setattr(start_vm.socket, "socket", lambda *a, **k: _OccupiedSocket())
    monkeypatch.setitem(os.environ, "HIGHNET_GUI_PORT", "18767")
    import gui_server
    monkeypatch.setattr(gui_server, "run_server", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("must not create a second API listener on an occupied port")
    ))
    launches = []
    monkeypatch.setattr(start_vm.subprocess, "Popen", lambda *a, **k: (launches.append((a, k)) or SimpleNamespace(wait=lambda: 0)))

    result = start_vm.run_opentui_tui()

    assert result == 0
    assert "API port 18767 is already occupied" in launches[0][1]["env"]["HIGHNET_TUI_STARTUP_ERROR"]


def test_single_file_build_has_separate_gui_and_tui_variants():
    root = Path(__file__).resolve().parents[1]
    build = (root / "packaging" / "build-single.ps1").read_text(encoding="utf-8")
    tui_manifest = (root / "packaging" / "HighNetTuiBootstrapper.manifest").read_text(encoding="utf-8")
    gui_spec = (root / "start_vm.spec").read_text(encoding="utf-8")
    tui_spec = (root / "start_vm_tui.spec").read_text(encoding="utf-8")
    bootstrapper = (root / "packaging" / "HighNetBootstrapper.cs").read_text(encoding="utf-8")
    entrypoint = (root / "start_vm.py").read_text(encoding="utf-8")
    tui_render = (root / "tui" / "src" / "main.ts").read_text(encoding="utf-8")

    assert "[ValidateSet('GUI', 'TUI')]" in build
    assert "HighNetTUI.exe" in build and "HighNet.exe" in build
    assert "activeTuiPackage" in build and "requested output path" in build
    assert "runtime-tui" in build
    assert "HIGHNET_TUI_RUNTIME" in build
    assert "if (this.disposed || !this.dashboard) return" in tui_render
    assert "start_vm.py" in gui_spec and "start_vm.py" in tui_spec
    assert "HIGHNET_TUI_RUNTIME" in tui_spec and "tui_runtime" in tui_spec
    assert "@@DEFAULT_LAUNCH_ARGUMENT@@" in bootstrapper
    assert "@@RUNTIME_DIRECTORY_NAME@@" in bootstrapper
    assert "HIGHNET_RUNTIME_ROOT" in bootstrapper
    assert "IsTuiBuild" in bootstrapper
    assert "FindActiveHighNetRuntime" in bootstrapper
    assert "CreateHardLinkW" in bootstrapper
    assert "BuildTuiSessionRuntime" in bootstrapper
    assert "TryRunConflictTui" in bootstrapper
    assert "ExtractConflictTuiRuntime" in bootstrapper
    assert "_internal/tui/highnet-tui-runtime.exe" in bootstrapper
    assert "TUI will not attach to or replace a runtime" in bootstrapper
    assert 'RuntimeDirectoryName + "-session-" + buildId' in bootstrapper
    assert bootstrapper.index("string activeRuntime = FindActiveHighNetRuntime(out activeIsTui") < bootstrapper.index("ExtractPayload(")
    assert "HIGHNET_TUI_STARTUP_ERROR" in bootstrapper
    assert "bootstrapTarget = if ($Variant -eq 'TUI') { '/target:exe' }" in build
    assert "HighNetTuiBootstrapper.manifest" in build
    assert 'requestedExecutionLevel level="asInvoker"' in tui_manifest
    assert "console=True" in tui_spec
    assert "CREATE_NEW_CONSOLE" not in entrypoint
    assert "--highnet-tui" in build and "--highnet-tui" in entrypoint
    assert "same_tui_session = False" in entrypoint
    assert "allow_existing_qemu_attach=same_tui_session" in entrypoint
