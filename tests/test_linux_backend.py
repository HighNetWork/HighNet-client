from __future__ import annotations

import json
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

if sys.platform != "linux":
    pytest.skip("Linux backend tests require Linux", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from highnet_linux.app import _autostart_path, _set_autostart, create_app
from highnet_linux.paths import config_dir, data_dir
from highnet_linux.vm import manager
import highnet_linux.image as linux_image
import highnet_linux.vm as linux_vm
import highnet_linux.rpc as linux_rpc
import highnet_linux.vm as vm_module


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HIGHNET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client(), app


def test_linux_network_service_requires_configuration(monkeypatch):
    monkeypatch.delenv("HIGHNET_NODE_API_URL", raising=False)
    assert linux_vm.DEFAULT_NODE_API_URL == ""
    with pytest.raises(RuntimeError, match="HIGHNET_NODE_API_URL is not configured"):
        linux_image._api_url()


def test_linux_session_and_api_write_authorization(client):
    http, app = client
    token = http.get("/api/session").get_json()["token"]
    assert token == app.config["HIGHNET_GUI_TOKEN"]
    assert http.post("/api/profile", json={"ram_mb": 4096}).status_code == 403
    response = http.post("/api/profile", json={"ram_mb": 4096}, headers={"X-HighNet-GUI-Token": token})
    assert response.status_code == 200
    assert json.loads((data_dir() / "profile.json").read_text())["ram_mb"] == 4096


def test_linux_profile_rejects_malformed_values_without_poisoning_config(client, monkeypatch):
    http, app = client
    token = app.config["HIGHNET_GUI_TOKEN"]
    headers = {"X-HighNet-GUI-Token": token}
    monkeypatch.setattr(linux_vm.rpc, "probe", lambda: {"state": "unavailable", "backends": {}})

    bad_number = http.post("/api/profile", json={"ram_mb": "not-a-number"}, headers=headers)
    bad_shape = http.post("/api/profile", json=["ram_mb", 4096], headers=headers)
    bad_boolean = http.post("/api/profile", json={"gpu_sharing": "false"}, headers=headers)

    assert bad_number.status_code == 400
    assert bad_shape.status_code == 400
    assert bad_boolean.status_code == 400
    assert http.get("/api/config").status_code == 200
    assert not (data_dir() / "profile.json").exists()


def test_linux_config_recovers_from_malformed_saved_profile(client):
    http, _app = client
    profile_path = data_dir() / "profile.json"
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text('{"ram_mb":"bad","cpu_cores":[],"disk_gb":null,"gpu_sharing":"yes","gpu_backend":[]}', encoding="utf-8")

    response = http.get("/api/config")

    assert response.status_code == 200
    last = response.get_json()["last"]
    assert last["ram_mb"] == 2048
    assert last["cpu_cores"] == 2
    assert last["disk_gb"] >= 10
    assert last["gpu_sharing"] is False


def test_linux_start_rejects_malformed_values_before_calling_manager(client, monkeypatch):
    http, app = client
    calls = []
    monkeypatch.setattr(manager, "start", lambda profile: (calls.append(profile) or True, None))
    token = app.config["HIGHNET_GUI_TOKEN"]
    response = http.post("/api/start", json={"ram_mb": "bad"}, headers={"X-HighNet-GUI-Token": token})

    assert response.status_code == 400
    assert calls == []


def test_linux_device_status_distinguishes_guest_api_authorization_failure(client, monkeypatch):
    from urllib.error import HTTPError

    def deny_status_then_miss_root(url, timeout):
        code = 404 if url.endswith("/") else 403
        raise HTTPError(url, code, "denied", {}, None)

    monkeypatch.setattr("highnet_linux.app.urllib.request.urlopen", deny_status_then_miss_root)
    http, _ = client
    response = http.get("/api/device-status")
    assert response.status_code == 200
    assert response.get_json() == {"available": False, "reason": "auth_required"}


def test_linux_api_rejects_non_loopback_origin(client):
    http, app = client
    response = http.post(
        "/api/profile",
        json={},
        headers={"X-HighNet-GUI-Token": app.config["HIGHNET_GUI_TOKEN"], "Origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_linux_config_marks_gpu_sharing_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setenv("HIGHNET_LLAMA_RUNTIME_DIR", str(tmp_path / "missing-runtime"))
    monkeypatch.setenv("HIGHNET_LUPINE_RUNTIME_DIR", str(tmp_path / "missing-lupine"))
    http, _ = client
    config = http.get("/api/config").get_json()
    assert config["gpu_compatibility"]["can_start"] is False
    assert config["linux"]["image_path"].endswith("compute.qcow2")


def test_linux_gpu_profile_is_saved_and_reflected_in_config(client, monkeypatch):
    http, app = client
    monkeypatch.setattr(linux_vm.rpc, "probe", lambda: {
        "state": "candidate", "selected_backend": "CUDA",
        "backends": {
            "cuda": {"state": "candidate", "reason": None, "devices": [{"index": 0, "name": "Test CUDA GPU"}]},
            "vulkan": {"state": "candidate", "reason": None, "devices": [{"index": 0, "name": "Test Vulkan GPU"}]},
        },
    })
    token = app.config["HIGHNET_GUI_TOKEN"]
    response = http.post("/api/profile", json={"gpu_sharing": True, "gpu_backend": "llama"}, headers={"X-HighNet-GUI-Token": token})
    assert response.status_code == 200
    assert json.loads((data_dir() / "profile.json").read_text())["gpu_sharing"] is True
    config = http.get("/api/config").get_json()
    assert config["last"]["gpu_sharing"] is True
    assert config["gpu_compatibility"]["can_start"] is True
    llama = config["gpu_compatibility"]["backends"]["llama"]
    assert llama["selected_backend"] == "CUDA"
    assert llama["devices"][0]["name"] == "Test CUDA GPU"
    assert llama["backends"]["vulkan"]["devices"][0]["name"] == "Test Vulkan GPU"


def test_linux_gpu_profile_persists_lupine_selection(client, monkeypatch):
    http, app = client
    monkeypatch.setattr(linux_vm.rpc, "probe", lambda: {
        "state": "candidate", "selected_backend": "LUPINE",
        "backends": {
            "lupine": {"name": "LUPINE", "state": "candidate", "devices": [{"index": 0, "name": "Test NVIDIA"}]},
            "cuda": {"state": "unavailable", "reason": "not selected", "devices": []},
            "vulkan": {"state": "unavailable", "reason": "not selected", "devices": []},
        },
    })
    response = http.post(
        "/api/profile", json={"gpu_sharing": True, "gpu_backend": "lupine"},
        headers={"X-HighNet-GUI-Token": app.config["HIGHNET_GUI_TOKEN"]},
    )
    assert response.status_code == 200
    config = http.get("/api/config").get_json()
    assert config["last"]["gpu_backend"] == "lupine"
    assert config["gpu_compatibility"]["backends"]["lupine"]["state"] == "candidate"


def test_linux_gpu_profile_rejects_missing_bundled_backend(client, monkeypatch):
    http, app = client
    monkeypatch.setattr(linux_vm.rpc, "probe", lambda: {
        "state": "unavailable", "selected_backend": None,
        "backends": {
            "cuda": {"state": "unavailable", "reason": "CUDA driver unavailable", "devices": []},
            "vulkan": {"state": "unavailable", "reason": "No Vulkan GPU", "devices": []},
        },
    })
    response = http.post(
        "/api/profile", json={"gpu_sharing": True},
        headers={"X-HighNet-GUI-Token": app.config["HIGHNET_GUI_TOKEN"]},
    )
    assert response.status_code == 409
    assert not (data_dir() / "profile.json").exists()


def test_linux_gpu_start_passes_gpu_choice_to_vm_worker(client, monkeypatch):
    completed = threading.Event()
    captured = {}
    monkeypatch.setattr(manager, "qemu_path", staticmethod(lambda: "/usr/bin/qemu-system-x86_64"))
    monkeypatch.setattr(manager, "qemu_img_path", staticmethod(lambda: "/usr/bin/qemu-img"))
    monkeypatch.setattr(manager, "config", lambda: {
        "linux": {"qemu_available": True},
        "limits": {"ram_mb": {"max": 4096}, "cpu_cores": {"max": 4}, "disk_gb": {"max": 100}},
        "disk": {"cur_gb": 73, "resize_supported": False},
        "gpu_compatibility": {"can_start": True, "backends": {"llama": {"state": "candidate", "reason": None}}},
    })
    monkeypatch.setattr(linux_vm, "qcow2_path", lambda: Path("/tmp/compute.qcow2"))
    monkeypatch.setattr(manager, "_launch", lambda ram, cpu, image, disk, gpu=False, gpu_backend="llama": (captured.update(gpu=gpu, gpu_backend=gpu_backend), setattr(manager, "launch_done", True), completed.set()))
    ok, error = manager.start({"gpu_sharing": True, "gpu_backend": "llama", "ram_mb": 2048, "cpu_cores": 2, "disk_gb": 73})
    assert ok and error is None
    assert completed.wait(2)
    assert captured["gpu"] is True
    assert captured["gpu_backend"] == "llama"


def test_linux_gpu_uses_guest_scoped_qemu_forward_to_loopback():
    disabled = manager._netdev(False)
    enabled = manager._netdev(True)
    assert "guestfwd=" not in disabled
    assert "guestfwd=tcp:10.0.2.100:50052-tcp:127.0.0.1:50052" in enabled
    lupine = manager._netdev(True, "lupine")
    assert "guestfwd=tcp:10.0.2.100:14833-tcp:127.0.0.1:14833" in lupine


def test_linux_gpu_status_includes_nvidia_host_metrics(monkeypatch):
    vm_module._GPU_METRICS_CACHE.update(at=0.0, devices=[])
    monkeypatch.setattr(vm_module.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        args[0], 0,
        stdout="NVIDIA Test GPU, 555.42, 8.6, 8192, 1024, 37\n",
        stderr="",
    ))
    result = vm_module.query_host_gpu_metrics()
    assert result == [{
        "name": "NVIDIA Test GPU",
        "driver_version": "555.42",
        "compute_cap": "8.6",
        "memory_total_mib": 8192,
        "memory_used_mib": 1024,
        "utilization_percent": 37,
    }]


def test_linux_rpc_probe_checks_bundled_cuda_then_vulkan(tmp_path, monkeypatch):
    root = tmp_path / "llama-runtime"
    cuda = root / "cuda"
    vulkan = root / "vulkan"
    cuda.mkdir(parents=True)
    vulkan.mkdir(parents=True)
    outputs = {
        cuda / "ggml-rpc-server": "#!/bin/sh\necho 'ggml_cuda_init: found 1 CUDA devices (Total VRAM: 4096 MiB):'\necho '  Device 0: Example NVIDIA, compute capability 8.6, VMM: yes'\n",
        vulkan / "ggml-rpc-server": "#!/bin/sh\necho 'ggml_vulkan: Found 1 Vulkan devices:'\necho 'ggml_vulkan: 0 = Example Vulkan GPU | 4096 MiB'\n",
    }
    backends = {}
    for key, path in (("cuda", cuda / "ggml-rpc-server"), ("vulkan", vulkan / "ggml-rpc-server")):
        path.write_text(outputs[path], encoding="utf-8")
        path.chmod(0o755)
        backends[key] = {
            "directory": key,
            "toolkit": "12.8" if key == "cuda" else None,
            "server_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    (root / "MANIFEST.json").write_text(json.dumps({
        "schema_version": 1,
        "host": {"os": "linux", "architecture": "x86_64"},
        "release": "test",
        "server_executable": {"relative_path": "ggml-rpc-server"},
        "backends": backends,
    }), encoding="utf-8")
    monkeypatch.setenv("HIGHNET_LLAMA_RUNTIME_DIR", str(root))
    monkeypatch.setenv("HIGHNET_LUPINE_RUNTIME_DIR", str(root / "no-lupine"))
    result = linux_rpc.probe()
    assert result["state"] == "candidate"
    assert result["selected_backend"] == "CUDA"
    assert result["backends"]["cuda"]["devices"][0]["name"] == "Example NVIDIA"
    assert result["backends"]["vulkan"]["devices"][0]["name"] == "Example Vulkan GPU"


def test_linux_rpc_probe_rejects_modified_bundled_binary(tmp_path, monkeypatch):
    root = tmp_path / "llama-runtime"
    backend = root / "cuda"
    backend.mkdir(parents=True)
    server = backend / "ggml-rpc-server"
    server.write_text("#!/bin/sh\necho 'ggml_cuda_init: found 1 CUDA devices'\necho 'Device 0: Example NVIDIA, compute capability 8.6'\n", encoding="utf-8")
    server.chmod(0o755)
    (root / "MANIFEST.json").write_text(json.dumps({
        "schema_version": 1,
        "host": {"os": "linux", "architecture": "x86_64"},
        "server_executable": {"relative_path": "ggml-rpc-server"},
        "backends": {"cuda": {"directory": "cuda", "server_sha256": "0" * 64}},
    }), encoding="utf-8")
    monkeypatch.setenv("HIGHNET_LLAMA_RUNTIME_DIR", str(root))
    monkeypatch.setenv("HIGHNET_LUPINE_RUNTIME_DIR", str(root / "no-lupine"))
    result = linux_rpc.probe()
    assert result["state"] == "unavailable"
    assert "SHA-256" in result["backends"]["cuda"]["reason"]


def test_linux_rpc_probe_detects_bundled_lupine(tmp_path, monkeypatch):
    root = tmp_path / "lupine-runtime"
    root.mkdir()
    server = root / "lupine_driver_server"
    server.write_bytes(b"pinned linux lupine test server")
    server.chmod(0o755)
    (root / "MANIFEST.json").write_text(json.dumps({
        "schema_version": 1,
        "release": "test-pr615",
        "host": {"os": "linux", "architecture": "x86_64"},
        "server_executable": {
            "relative_path": "lupine_driver_server",
            "sha256": hashlib.sha256(server.read_bytes()).hexdigest(),
        },
    }), encoding="utf-8")
    monkeypatch.setenv("HIGHNET_LUPINE_RUNTIME_DIR", str(root))
    monkeypatch.setattr(linux_rpc.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        args[0], 0, stdout="0, NVIDIA Example, 560.94, 8.6, 8192\n", stderr="",
    ))
    result = linux_rpc.probe()
    assert result["backends"]["lupine"]["state"] == "candidate"
    assert result["selected_backend"] == "LUPINE"
    assert result["backends"]["lupine"]["devices"][0]["compute_capability"] == "8.6"


def test_linux_start_schedules_first_image_download(client, monkeypatch):
    completed = threading.Event()
    captured = {}
    monkeypatch.setattr(manager, "qemu_available", lambda: True)
    def fake_launch(ram, cpu, image, disk, gpu_sharing=False, gpu_backend="llama"):
        captured.update(ram=ram, cpu=cpu, image=image, disk=disk)
        manager.launch_done = True
        completed.set()
    monkeypatch.setattr(manager, "_launch", fake_launch)
    http, app = client
    token = app.config["HIGHNET_GUI_TOKEN"]
    response = http.post("/api/start", json={"ram_mb": 2048}, headers={"X-HighNet-GUI-Token": token})
    assert response.status_code == 200
    assert completed.wait(2)
    assert captured["image"].name == "compute.qcow2"


def test_linux_identity_directory_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    directory = config_dir()
    directory.mkdir(parents=True, mode=0o700)
    os.chmod(directory, 0o700)
    assert directory.stat().st_mode & 0o077 == 0


def test_linux_autostart_uses_systemd_user_unit_directory(client):
    _http, _app = client
    unit = _autostart_path()
    assert unit.parent.name == "user"
    assert unit.parent.parent.name == "systemd"
    assert unit.name == "highnet-vm.service"


def test_linux_autostart_writes_and_removes_user_unit(client, monkeypatch):
    calls = []

    def fake_systemctl(command, **_kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("highnet_linux.app.subprocess.run", fake_systemctl)
    _http, _app = client
    unit = _autostart_path()
    marker = config_dir() / "autostart-enabled"

    assert _set_autostart(True) == (True, None)
    assert unit.is_file()
    assert unit.parent.stat().st_mode & 0o077 == 0
    assert marker.stat().st_mode & 0o077 == 0
    content = unit.read_text(encoding="utf-8")
    assert "Environment=HIGHNET_DATA_DIR=" in content
    assert "EnvironmentFile=-/etc/highnet/highnet.env" in content
    assert "ExecStart=/usr/bin/highnet-vm start" in content
    assert calls == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "highnet-vm.service"],
    ]

    assert _set_autostart(False) == (True, None)
    assert not unit.exists()
    assert not marker.exists()
    assert calls[-1] == ["systemctl", "--user", "disable", "--now", "highnet-vm.service"]


def test_linux_luks_unlock_reuses_monitor_and_sends_both_enter_keys(monkeypatch):
    class Monitor:
        def __init__(self):
            self.connections = 0
            self.commands = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _timeout):
            pass

        def connect(self, _path):
            self.connections += 1

        def recv(self, _size):
            return b"(qemu)"

        def sendall(self, value):
            self.commands.append(value.decode("ascii").strip())

    monitor = Monitor()
    monkeypatch.setattr(linux_vm.socket, "socket", lambda *_args, **_kwargs: monitor)
    monkeypatch.setattr(linux_vm.time, "sleep", lambda _delay: None)

    linux_vm.VmManager._send_password(Path("/tmp/qemu-monitor.sock"), bytearray(b"Ab2!"))

    assert monitor.connections == 1
    assert monitor.commands == [
        "sendkey shift-a",
        "sendkey b",
        "sendkey 2",
        "sendkey shift-1",
        "sendkey ret",
        "sendkey kp_enter",
    ]


def test_linux_image_download_checks_manifest_hash(tmp_path, monkeypatch):
    payload = b"verified qcow fixture"
    manifest = json.dumps({"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}).encode()
    responses = [manifest, payload]

    class Response:
        def __init__(self, value):
            self.value = value
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def read(self, _size=-1):
            value, self.value = self.value, b""
            return value

    monkeypatch.setenv("HIGHNET_QCOW2_PATH", str(tmp_path / "data" / "compute.qcow2"))
    monkeypatch.setenv("HIGHNET_NODE_API_URL", "https://node.example")
    monkeypatch.setattr(linux_image, "load_or_issue_certificate", lambda *_args, **_kwargs: {"device_id": "test"})
    monkeypatch.setattr(linux_image, "sign_device_request", lambda *_args: {})
    monkeypatch.setattr(linux_image.urllib.request, "urlopen", lambda *_args, **_kwargs: Response(responses.pop(0)))
    target = linux_image.ensure_image()
    assert target.read_bytes() == payload
    assert target.stat().st_mode & 0o077 == 0


def test_linux_image_download_rejects_bad_hash(tmp_path, monkeypatch):
    payload = b"bad image"
    manifest = json.dumps({"size": len(payload), "sha256": "0" * 64, "image": "/v1/image"}).encode()
    responses = [manifest, payload]

    class Response:
        def __init__(self, value):
            self.value = value
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def read(self, _size=-1):
            value, self.value = self.value, b""
            return value

    target = tmp_path / "data" / "compute.qcow2"
    monkeypatch.setenv("HIGHNET_QCOW2_PATH", str(target))
    monkeypatch.setenv("HIGHNET_NODE_API_URL", "https://node.example")
    monkeypatch.setattr(linux_image, "load_or_issue_certificate", lambda *_args, **_kwargs: {"device_id": "test"})
    monkeypatch.setattr(linux_image, "sign_device_request", lambda *_args: {})
    monkeypatch.setattr(linux_image.urllib.request, "urlopen", lambda *_args, **_kwargs: Response(responses.pop(0)))
    with pytest.raises(RuntimeError, match="failed size or SHA-256"):
        linux_image.ensure_image()
    assert not target.exists()
