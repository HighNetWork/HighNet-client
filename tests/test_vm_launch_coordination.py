import queue
import threading
from contextlib import nullcontext

import gui_server


class _ExistingQemu:
    pid = 9876

    def poll(self):
        return None


def test_gui_start_attaches_to_vm_started_by_scheduler(tmp_path, monkeypatch):
    qemu = _ExistingQemu()
    attached = []
    launched = []

    monkeypatch.setattr(gui_server, "vm_launch_lock", lambda timeout=120: nullcontext())
    monkeypatch.setattr(gui_server, "find_running_qemu", lambda: (qemu, "user-mode NAT"))

    def attach(runtime_dir, existing=None):
        attached.append(existing)
        gui_server._app_state["proc"] = existing[0]
        gui_server._app_state["gpu_sharing"] = False
        gui_server._app_state["launch_done"] = True

    monkeypatch.setattr(gui_server, "_attach_existing", attach)
    monkeypatch.setattr(gui_server, "_start_gpu_services", lambda bundle_dir: (_ for _ in ()).throw(
        AssertionError("must not start a second RPC server")))
    monkeypatch.setattr(gui_server, "launch_vm", lambda *args, **kwargs: launched.append(kwargs))

    previous = gui_server._app_state.copy()
    try:
        gui_server._app_state.update({
            "log_queue": queue.Queue(),
            "launch_done": False,
            "launch_cancel": threading.Event(),
            "proc": None,
            "vm_state": None,
            "rpc_proc": None,
            "rpc_info": None,
            "rpc_control": None,
            "gpu_sharing": False,
        })
        gui_server._launch_worker(
            str(tmp_path), str(tmp_path), str(tmp_path / "disk.qcow2"),
            str(tmp_path / "qemu.exe"),
            {"ram_mb": 4096, "cpu_cores": 4, "disk_gb": 64, "gpu_sharing": True},
        )
        assert attached == [(qemu, "user-mode NAT")]
        assert gui_server._app_state["proc"] is qemu
        assert gui_server._app_state["launch_done"] is True
        assert launched == []
    finally:
        gui_server._app_state.clear()
        gui_server._app_state.update(previous)


def test_gui_start_without_gpu_sharing_uses_default_rpc_transport(tmp_path, monkeypatch):
    qemu = _ExistingQemu()
    launched = []

    monkeypatch.setattr(gui_server, "vm_launch_lock", lambda timeout=120: nullcontext())
    monkeypatch.setattr(gui_server, "find_running_qemu", lambda: (None, None))
    monkeypatch.setattr(gui_server, "resize_qcow2_if_needed", lambda *_args, **_kwargs: None)

    def fake_launch(*_args, **kwargs):
        launched.append(kwargs)
        return qemu, {"mode_text": "user-mode NAT"}

    monkeypatch.setattr(gui_server, "launch_vm", fake_launch)

    previous = gui_server._app_state.copy()
    try:
        gui_server._app_state.update({
            "log_queue": queue.Queue(),
            "launch_done": False,
            "launch_cancel": threading.Event(),
            "proc": None,
            "vm_state": None,
            "rpc_proc": None,
            "rpc_info": None,
            "rpc_control": None,
            "gpu_sharing": False,
        })
        gui_server._launch_worker(
            str(tmp_path), str(tmp_path), str(tmp_path / "disk.qcow2"),
            str(tmp_path / "qemu.exe"),
            {"ram_mb": 2048, "cpu_cores": 2, "disk_gb": 20, "gpu_sharing": False},
        )

        assert launched == [{
            "qemu_args": ["-m", "2048", "-smp", "2"],
            "gpu_sharing": False,
            "gpu_backend": "llama",
        }]
        assert gui_server._app_state["proc"] is qemu
        assert gui_server._app_state["launch_done"] is True
    finally:
        gui_server._app_state.clear()
        gui_server._app_state.update(previous)


def test_tui_does_not_attach_or_start_duplicate_vm(tmp_path, monkeypatch):
    qemu = _ExistingQemu()
    monkeypatch.setattr(gui_server, "vm_launch_lock", lambda timeout=120: nullcontext())
    monkeypatch.setattr(gui_server, "find_running_qemu", lambda: (qemu, "user-mode NAT"))
    monkeypatch.setattr(gui_server, "_attach_existing", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("TUI must report a conflict instead of attaching")
    ))
    monkeypatch.setattr(gui_server, "_start_gpu_services", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("TUI must not start a duplicate GPU RPC server")
    ))
    monkeypatch.setattr(gui_server, "launch_vm", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("TUI must not start a duplicate QEMU VM")
    ))

    previous = gui_server._app_state.copy()
    log_queue = queue.Queue()
    try:
        gui_server._app_state.update({
            "log_queue": log_queue,
            "launch_done": False,
            "launch_cancel": threading.Event(),
            "proc": None,
            "vm_state": None,
            "rpc_proc": None,
            "rpc_info": None,
            "rpc_control": None,
            "gpu_sharing": False,
        })
        gui_server._launch_worker(
            str(tmp_path), str(tmp_path), str(tmp_path / "disk.qcow2"),
            str(tmp_path / "qemu.exe"),
            {"ram_mb": 4096, "cpu_cores": 4, "disk_gb": 64, "gpu_sharing": True, "allow_existing_qemu_attach": False},
        )
        messages = []
        while not log_queue.empty():
            messages.append(log_queue.get_nowait())
        assert any("TUI не подключается" in message for message in messages)
        assert gui_server._app_state["launch_done"] is True
        assert gui_server._app_state["proc"] is None
    finally:
        gui_server._app_state.clear()
        gui_server._app_state.update(previous)
