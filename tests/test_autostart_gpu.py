import os

import gui_server
import start_vm


def test_headless_autostart_uses_saved_gpu_sharing_profile(tmp_path, monkeypatch):
    runtime_dir = str(tmp_path / "runtime")
    bundle_dir = str(tmp_path / "bundle")
    os.makedirs(runtime_dir)
    pid_file = str(tmp_path / "qemu.pid")
    control = {"pid_file": pid_file}
    started = {}
    stopped = []

    class _LaunchLock:
        def acquire(self):
            return self

        def release(self):
            pass

    class _QemuProcess:
        pid = 4321

        def __init__(self):
            self.exited = False

        def wait(self):
            self.exited = True

        def poll(self):
            return 0 if self.exited else None

    qemu = _QemuProcess()
    monkeypatch.setattr(start_vm, "NO_GUI", False)
    monkeypatch.setattr(start_vm, "vm_launch_lock", lambda timeout=120: _LaunchLock())
    monkeypatch.setattr(start_vm, "is_admin", lambda: True)
    monkeypatch.setattr(start_vm, "get_runtime_dir", lambda: runtime_dir)
    monkeypatch.setattr(start_vm, "get_bundle_dir", lambda: bundle_dir)
    monkeypatch.setattr(start_vm, "ensure_qcow2", lambda directory: str(tmp_path / "disk.qcow2"))
    monkeypatch.setattr(start_vm, "find_running_qemu", lambda: (None, ""))
    monkeypatch.setattr(start_vm, "load_last_profile", lambda directory: {
        "ram_mb": 4096,
        "cpu_cores": 4,
        "disk_gb": 64,
        "gpu_sharing": True,
        "gpu_backend": "lupine",
    })
    monkeypatch.setattr(start_vm, "resize_qcow2_if_needed", lambda *args: None)
    monkeypatch.setattr(start_vm.os.path, "isfile", lambda path: path.endswith("qemu-system-x86_64.exe"))

    def fake_start_gpu_services(actual_bundle_dir, actual_backend):
        assert actual_bundle_dir == bundle_dir
        assert actual_backend == "auto"
        return object(), {"backend": "CUDA", "devices": ["Test GPU"]}, control

    def fake_launch_vm(*args, **kwargs):
        started.update(kwargs)
        return qemu, {}

    monkeypatch.setattr(gui_server, "_start_gpu_services", fake_start_gpu_services)
    monkeypatch.setattr(gui_server, "_stop_gpu_supervisor", lambda actual_control: stopped.append(actual_control))
    monkeypatch.setattr(start_vm, "launch_vm", fake_launch_vm)
    monkeypatch.setattr(start_vm.sys, "argv", ["start_vm.py", "--no-gui"])

    start_vm.main()

    assert started["gpu_sharing"] is True
    assert started["gpu_backend"] == "auto"
    assert open(pid_file, encoding="ascii").read() == "4321"
    assert stopped == [control]
