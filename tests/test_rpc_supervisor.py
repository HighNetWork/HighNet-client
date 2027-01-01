import json
import threading
import time

import gui_server
import rpc_supervisor


class _FakeRpcProcess:
    pid = 12345

    def poll(self):
        return None


class _FakeAdapter:
    def __init__(self, *args, **kwargs):
        self.bind_host = args[0]
        self.ready = threading.Event()
        self.listener = None
        self.stopped = False

    def serve_forever(self):
        self.ready.set()

    def stop(self):
        self.stopped = True


def _rpc_start_result(proc, backend, devices, return_details=False):
    result = (proc, backend, devices)
    return result + ({"excluded_devices": [], "diagnostics": [], "alternatives": {}},) if return_details else result


def _patch_services(monkeypatch, adapter_box, stopped_rpc):
    monkeypatch.setattr(rpc_supervisor, "gpu_compatibility_report", lambda: ([], []))
    monkeypatch.setattr(
        rpc_supervisor,
        "start_rpc_server",
        lambda bundle_dir, return_details=False: _rpc_start_result(_FakeRpcProcess(), "CUDA", ["Test GPU"], return_details),
    )
    monkeypatch.setattr(rpc_supervisor, "load_or_create_material", lambda *args: (b"x" * 32, "fp"))
    monkeypatch.setattr(rpc_supervisor, "AuthenticatedRpcAdapter", _FakeAdapter)
    monkeypatch.setattr(rpc_supervisor, "stop_rpc_server", lambda proc: stopped_rpc.append(proc))
    original_init = _FakeAdapter.__init__

    def capture_adapter(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        adapter_box.append(self)

    monkeypatch.setattr(_FakeAdapter, "__init__", capture_adapter)


def _wait_for_state(path):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.01)
    raise AssertionError("RPC supervisor did not publish its ready state")


def test_supervisor_stops_services_when_qemu_exits(tmp_path, monkeypatch):
    adapter_box = []
    stopped_rpc = []
    _patch_services(monkeypatch, adapter_box, stopped_rpc)
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: True)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("1234", encoding="ascii")
    state_file = tmp_path / "state.json"

    result = rpc_supervisor.run_supervisor(
        str(tmp_path), "192.168.1.10", str(tmp_path), str(pid_file),
        str(tmp_path / "cancel"), str(state_file),
    )

    assert result == 0
    assert _wait_for_state(state_file)["state"] == "ready"
    assert adapter_box[0].stopped
    assert len(stopped_rpc) == 1


def test_supervisor_stops_services_when_cancelled(tmp_path, monkeypatch):
    adapter_box = []
    stopped_rpc = []
    _patch_services(monkeypatch, adapter_box, stopped_rpc)
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: False)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("1234", encoding="ascii")
    cancel_file = tmp_path / "cancel"
    state_file = tmp_path / "state.json"
    result_box = []

    worker = threading.Thread(target=lambda: result_box.append(rpc_supervisor.run_supervisor(
        str(tmp_path), "192.168.1.10", str(tmp_path), str(pid_file),
        str(cancel_file), str(state_file),
    )))
    worker.start()
    assert _wait_for_state(state_file)["state"] == "ready"
    cancel_file.touch()
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert result_box == [0]
    assert adapter_box[0].stopped
    assert len(stopped_rpc) == 1


def test_gui_reattaches_rpc_session_for_running_qemu(tmp_path, monkeypatch):
    import gui_server

    session = tmp_path / "HighNet" / "rpc-sessions" / "active"
    session.mkdir(parents=True)
    (session / "qemu.pid").write_text("4567", encoding="ascii")
    (session / "state.json").write_text(json.dumps({
        "state": "ready",
        "backend": "CUDA",
        "devices": ["Test GPU"],
        "bind_host": "192.168.1.10",
    }), encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    qemu = _FakeRpcProcess()
    qemu.pid = 4567
    monkeypatch.setattr(gui_server, "find_running_qemu", lambda: (qemu, "user-mode NAT"))

    class _LiveSupervisor:
        def __init__(self, control, rpc_info):
            self.control = control
            self.rpc_info = rpc_info

        def poll(self):
            return None

    monkeypatch.setattr(gui_server, "_AttachedRpcSupervisor", _LiveSupervisor)
    previous = gui_server._app_state.copy()
    try:
        gui_server._app_state.update({
            "proc": None,
            "vm_state": None,
            "rpc_proc": None,
            "rpc_info": None,
            "rpc_control": None,
            "gpu_sharing": False,
            "launch_done": False,
        })
        gui_server._attach_existing(str(tmp_path))
        assert gui_server._app_state["proc"] is qemu
        assert gui_server._app_state["gpu_sharing"] is True
        assert gui_server._app_state["rpc_info"]["devices"] == ["Test GPU"]
        assert gui_server._app_state["rpc_control"]["proc"].rpc_info["bind_host"] == "192.168.1.10"
    finally:
        gui_server._app_state.clear()
        gui_server._app_state.update(previous)


def test_status_retries_rpc_attachment_when_qemu_is_already_running(tmp_path, monkeypatch):
    class _LiveProcess:
        pid = 7890

        def poll(self):
            return None

    qemu = _LiveProcess()
    supervisor = _LiveProcess()
    previous = gui_server._app_state.copy()
    attempts = []

    def attach(runtime_dir, existing):
        attempts.append((runtime_dir, existing[0].pid))
        gui_server._app_state.update({
            "proc": qemu,
            "vm_state": {"mode_text": "user-mode NAT"},
            "rpc_proc": supervisor,
            "rpc_info": {"state": "ready", "transport": "lupine", "backend": "LUPINE", "devices": ["Test GPU"]},
            "rpc_control": {},
            "gpu_sharing": True,
        })

    try:
        gui_server._app_state.update({
            "proc": qemu,
            "vm_state": {"mode_text": "user-mode NAT"},
            "rpc_proc": None,
            "rpc_info": None,
            "rpc_control": None,
            "gpu_sharing": False,
            "launch_done": True,
            "launch_log": [],
        })
        monkeypatch.setattr(gui_server, "get_runtime_dir", lambda: str(tmp_path))
        monkeypatch.setattr(gui_server, "_attach_existing", attach)
        monkeypatch.setattr(gui_server, "query_host_gpu_metrics", lambda: [])
        app = gui_server.create_app(static_dir=str(tmp_path), gui_token="test")
        response = app.test_client().get("/api/status")

        assert response.status_code == 200
        assert response.get_json()["gpu_sharing"] is True
        assert response.get_json()["gpu_backend"] == "LUPINE"
        assert response.get_json()["gpu_services"]["lupine"]["state"] == "ready"
        assert response.get_json()["gpu_services"]["llama"]["state"] == "unavailable"
        assert attempts == [(str(tmp_path), qemu.pid)]
    finally:
        gui_server._app_state.clear()
        gui_server._app_state.update(previous)


def test_lupine_supervisor_owns_native_server_until_qemu_exits(tmp_path, monkeypatch):
    stopped = []
    server = _FakeRpcProcess()
    start_calls = []
    monkeypatch.setattr(
        rpc_supervisor,
        "start_lupine_server",
        lambda **kwargs: (
            start_calls.append(kwargs)
            or (server, "LUPINE PR #615 CUDA 11.8.0", ["NVIDIA GeForce GTX 1050 Ti"])
        ),
    )
    monkeypatch.setattr(rpc_supervisor, "gpu_compatibility_report", lambda: ([], []))
    monkeypatch.setattr(rpc_supervisor, "stop_lupine_server", lambda proc: stopped.append(proc))
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: True)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("5432", encoding="ascii")
    state_file = tmp_path / "state.json"

    result = rpc_supervisor.run_supervisor(
        str(tmp_path), "", "", str(pid_file), str(tmp_path / "cancel"),
        str(state_file), backend="lupine",
    )

    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert result == 0
    assert state["state"] == "ready"
    assert state["transport"] == "lupine"
    assert state["client_address"] == "10.0.2.2:14833"
    assert start_calls == [{"bundle_dir": str(tmp_path)}]
    assert stopped == [server]


def test_both_backends_start_and_stop_with_qemu(tmp_path, monkeypatch):
    lupine = _FakeRpcProcess()
    llama = _FakeRpcProcess()
    lupine.pid = 111
    llama.pid = 222
    stopped_lupine = []
    stopped_llama = []
    adapters = []
    monkeypatch.setattr(rpc_supervisor, "start_lupine_server", lambda **kwargs: (lupine, "LUPINE", ["GPU"]))
    _patch_services(monkeypatch, adapters, stopped_llama)
    monkeypatch.setattr(rpc_supervisor, "start_rpc_server", lambda bundle_dir, return_details=False: _rpc_start_result(llama, "CUDA", ["GPU"], return_details))
    monkeypatch.setattr(rpc_supervisor, "stop_lupine_server", lambda proc: stopped_lupine.append(proc))
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: True)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("5432", encoding="ascii")
    state_file = tmp_path / "state.json"

    result = rpc_supervisor.run_supervisor(
        str(tmp_path), "127.0.0.1", str(tmp_path), str(pid_file),
        str(tmp_path / "cancel"), str(state_file), backend="both",
    )

    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert result == 0
    assert state["transport"] == "lupine+llama"
    assert state["services"]["lupine"]["server_pid"] == lupine.pid
    assert state["services"]["llama"]["server_pid"] == llama.pid
    assert stopped_lupine == [lupine]
    assert stopped_llama == [llama]
    assert adapters[0].stopped


def test_auto_supervisor_keeps_llama_when_lupine_is_unsupported(tmp_path, monkeypatch):
    adapters = []
    stopped_llama = []
    _patch_services(monkeypatch, adapters, stopped_llama)
    monkeypatch.setattr(rpc_supervisor, "gpu_compatibility_report", lambda: (_ for _ in ()).throw(
        RuntimeError("no NVIDIA GPU compatible with LUPINE")
    ))
    vulkan_proc = _FakeRpcProcess()
    monkeypatch.setattr(rpc_supervisor, "start_rpc_server", lambda bundle_dir, return_details=False: _rpc_start_result(vulkan_proc, "Vulkan", ["AMD Vulkan GPU"], return_details))
    monkeypatch.setattr(rpc_supervisor, "start_lupine_server", lambda **kwargs: (_ for _ in ()).throw(
        RuntimeError("no NVIDIA GPU compatible with LUPINE")
    ))
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: True)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("5432", encoding="ascii")
    state_file = tmp_path / "state.json"

    result = rpc_supervisor.run_supervisor(
        str(tmp_path), "127.0.0.1", str(tmp_path), str(pid_file),
        str(tmp_path / "cancel"), str(state_file), backend="auto",
    )

    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert result == 0
    assert state["state"] == "partial"
    assert state["transport"] == "llama"
    assert state["services"]["lupine"]["state"] == "unavailable"
    assert state["services"]["llama"]["state"] == "ready"
    assert state["services"]["llama"]["backend"] == "llama.cpp RPC (Vulkan)"
    assert state["services"]["llama"]["devices"] == ["AMD Vulkan GPU"]
    assert adapters[0].stopped
    assert len(stopped_llama) == 1


def test_auto_supervisor_keeps_lupine_when_llama_fails(tmp_path, monkeypatch):
    lupine = _FakeRpcProcess()
    stopped_lupine = []
    monkeypatch.setattr(rpc_supervisor, "start_lupine_server", lambda **kwargs: (lupine, "LUPINE", ["Supported GPU"]))
    monkeypatch.setattr(rpc_supervisor, "gpu_compatibility_report", lambda: ([], []))
    monkeypatch.setattr(rpc_supervisor, "start_rpc_server", lambda bundle_dir, return_details=False: (_ for _ in ()).throw(
        RuntimeError("no compatible llama CUDA/Vulkan device")
    ))
    monkeypatch.setattr(rpc_supervisor, "stop_lupine_server", lambda proc: stopped_lupine.append(proc))
    monkeypatch.setattr(rpc_supervisor, "_open_process_wait_handle", lambda pid: object())
    monkeypatch.setattr(rpc_supervisor, "_close_handle", lambda handle: None)
    monkeypatch.setattr(rpc_supervisor, "_qemu_has_exited", lambda handle, pid: True)
    pid_file = tmp_path / "qemu.pid"
    pid_file.write_text("5432", encoding="ascii")
    state_file = tmp_path / "state.json"

    result = rpc_supervisor.run_supervisor(
        str(tmp_path), "127.0.0.1", str(tmp_path), str(pid_file),
        str(tmp_path / "cancel"), str(state_file), backend="auto",
    )

    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert result == 0
    assert state["state"] == "partial"
    assert state["transport"] == "lupine"
    assert state["services"]["lupine"]["state"] == "ready"
    assert state["services"]["llama"]["state"] == "unavailable"
    assert stopped_lupine == [lupine]
