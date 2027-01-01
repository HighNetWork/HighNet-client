import pytest
from types import SimpleNamespace
import hashlib
from pathlib import Path
from unittest.mock import Mock

import lupine_rpc


def test_gtx_1050_ti_selects_cuda_118_native_windows_server():
    build = lupine_rpc.select_server_build([{
        "name": "NVIDIA GeForce GTX 1050 Ti",
        "driver_version": "560.94",
        "compute_cap": "6.1",
        "memory_mib": "4096",
    }])

    assert build["cuda"] == "11.8.0"
    assert build["source_commit"] == lupine_rpc.LUPINE_SOURCE_COMMIT
    assert build["relative_path"].endswith("lupine_driver_server.exe")
    assert build["exe_sha256"] == lupine_rpc._SERVER_CUDA_11_8["exe_sha256"]


def test_project_bundles_the_pinned_pr615_server_binary():
    project_root = Path(__file__).resolve().parents[1]
    server = project_root / lupine_rpc._SERVER_CUDA_11_8["relative_path"]
    assert server.is_file()
    assert lupine_rpc._sha256_file(server) == lupine_rpc._SERVER_CUDA_11_8["exe_sha256"]
    spec = (project_root / "start_vm.spec").read_text(encoding="utf-8")
    assert "('lupine-runtime', 'lupine-runtime')" in spec


def test_old_nvidia_driver_is_rejected_with_actionable_message():
    with pytest.raises(RuntimeError, match="522.06 or newer"):
        lupine_rpc.select_server_build([{
            "name": "NVIDIA GeForce GTX 1050 Ti",
            "driver_version": "510.47",
            "compute_cap": "6.1",
            "memory_mib": "4096",
        }])


def test_unsupported_compute_capability_is_not_silently_misconfigured():
    with pytest.raises(RuntimeError, match="needs a newer LUPINE server build"):
        lupine_rpc.select_server_build([{
            "name": "Future GPU",
            "driver_version": "600.10",
            "compute_cap": "12.0",
            "memory_mib": "32768",
        }])


def test_compatible_gpu_partition_keeps_supported_card_when_secondary_card_is_too_new():
    compatible, excluded = lupine_rpc.partition_server_devices([
        {"index": "0", "name": "GTX 1050 Ti", "driver_version": "560.94", "compute_cap": "6.1", "memory_mib": "4096"},
        {"index": "1", "name": "Future RTX", "driver_version": "600.10", "compute_cap": "12.0", "memory_mib": "32768"},
    ])

    assert [device["index"] for device in compatible] == ["0"]
    assert excluded[0]["name"] == "Future RTX"
    assert "needs a newer LUPINE server build" in excluded[0]["reason"]


def test_compatible_gpu_partition_reports_old_driver_per_device():
    compatible, excluded = lupine_rpc.partition_server_devices([
        {"index": "0", "name": "Old NVIDIA", "driver_version": "510.47", "compute_cap": "6.1", "memory_mib": "4096"},
        {"index": "1", "name": "GTX 1050 Ti", "driver_version": "560.94", "compute_cap": "6.1", "memory_mib": "4096"},
    ])

    assert [device["index"] for device in compatible] == ["1"]
    assert excluded[0]["name"] == "Old NVIDIA"
    assert "522.06 or newer" in excluded[0]["reason"]


def test_lupine_host_endpoint_uses_qemu_usernet_host_alias():
    assert lupine_rpc.LUPINE_GUEST_HOST == "10.0.2.2"
    assert lupine_rpc.LUPINE_PORT == 14833
    client = lupine_rpc.guest_client_manifest()
    assert client["source_commit"] == lupine_rpc.LUPINE_SOURCE_COMMIT
    assert client["relative_path"].endswith(".zip")
    assert len(client["sha256"]) == 64
    project_root = Path(__file__).resolve().parents[1]
    client_zip = project_root / client["relative_path"]
    assert client_zip.is_file()
    assert lupine_rpc._sha256_file(client_zip) == client["sha256"]
    spec = (project_root / "start_vm.spec").read_text(encoding="utf-8")
    assert client["relative_path"] in spec


def test_server_binary_is_taken_from_bundle_and_sha256_verified(tmp_path, monkeypatch):
    monkeypatch.setattr(lupine_rpc, "host_gpu_info", lambda: (["Test GPU"], [{
        "name": "Test GPU", "driver_version": "560.94", "compute_cap": "6.1",
        "memory_mib": "4096",
    }]))
    expected_path = tmp_path / lupine_rpc._SERVER_CUDA_11_8["relative_path"]
    expected_path.parent.mkdir(parents=True)
    expected_path.write_bytes(b"fixture server binary")
    expected_hash = hashlib.sha256(expected_path.read_bytes()).hexdigest()
    monkeypatch.setitem(lupine_rpc._SERVER_CUDA_11_8, "exe_sha256", expected_hash)

    path, build, devices = lupine_rpc.ensure_server_binary(str(tmp_path))

    assert path == expected_path
    assert build["source_commit"] == lupine_rpc.LUPINE_SOURCE_COMMIT
    assert devices == ["Test GPU"]


def test_server_binary_hash_mismatch_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(lupine_rpc, "host_gpu_info", lambda: (["Test GPU"], [{
        "name": "Test GPU", "driver_version": "560.94", "compute_cap": "6.1",
        "memory_mib": "4096",
    }]))
    path = tmp_path / lupine_rpc._SERVER_CUDA_11_8["relative_path"]
    path.parent.mkdir(parents=True)
    path.write_bytes(b"tampered server")

    with pytest.raises(RuntimeError, match="SHA-256"):
        lupine_rpc.ensure_server_binary(str(tmp_path))


def test_lupine_server_exposes_only_compatible_nvidia_devices(tmp_path, monkeypatch):
    server_path = tmp_path / "lupine_driver_server.exe"
    server_path.write_bytes(b"fixture")
    compatible = {"index": "2", "name": "Supported NVIDIA", "driver_version": "560.94", "compute_cap": "6.1", "memory_mib": "4096"}
    excluded = {"index": "5", "name": "Future NVIDIA", "driver_version": "600.10", "compute_cap": "12.0", "memory_mib": "16384"}
    monkeypatch.setattr(lupine_rpc, "ensure_server_binary", lambda *_: (server_path, lupine_rpc._SERVER_CUDA_11_8, [compatible["name"]]))
    monkeypatch.setattr(lupine_rpc, "host_gpu_info", lambda: ([compatible["name"], excluded["name"]], [compatible, excluded]))
    monkeypatch.setattr(lupine_rpc, "_ensure_firewall_rule", lambda *args: None)
    class _Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
    monkeypatch.setattr(lupine_rpc.socket, "create_connection", Mock(
        side_effect=[OSError("port closed"), _Connection()]
    ))
    process = SimpleNamespace(pid=321, poll=lambda: None)
    popen = SimpleNamespace()
    monkeypatch.setattr(lupine_rpc.subprocess, "Popen", lambda *args, **kwargs: (setattr(popen, "args", args), setattr(popen, "kwargs", kwargs), process)[-1])

    actual, _backend, devices = lupine_rpc.start_server(bundle_dir=tmp_path)

    assert actual is process
    assert devices == [compatible["name"]]
    assert popen.kwargs["env"]["CUDA_VISIBLE_DEVICES"] == "2"


def test_firewall_rule_is_scoped_to_slirp_guest_and_loopback(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(lupine_rpc.os, "name", "nt")

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="LUPINE_FIREWALL_OK", stderr="")

    monkeypatch.setattr(lupine_rpc.subprocess, "run", fake_run)
    lupine_rpc._ensure_firewall_rule(tmp_path / "lupine_driver_server.exe", 14833)

    command = calls[0][-1]
    assert "10.0.2.15" in command
    assert "127.0.0.1" in command
    assert "-LocalPort 14833" in command
    assert "-Action Allow" in command


def test_host_gpu_metrics_parse_reported_vram_and_utilization(monkeypatch):
    monkeypatch.setattr(lupine_rpc.time, "monotonic", lambda: 10.0)
    monkeypatch.setattr(lupine_rpc.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0,
        stdout="NVIDIA GeForce GTX 1050 Ti, 560.94, 6.1, 4096, 1024, 37\n",
    ))
    lupine_rpc._GPU_METRICS_CACHE.update(at=0, devices=[])

    info = lupine_rpc.query_host_gpu_metrics()

    assert info == [{
        "name": "NVIDIA GeForce GTX 1050 Ti",
        "driver_version": "560.94",
        "compute_cap": "6.1",
        "memory_total_mib": 4096,
        "memory_used_mib": 1024,
        "utilization_percent": 37,
    }]


def test_lupine_client_count_uses_server_owned_established_sockets(monkeypatch):
    monkeypatch.setattr(lupine_rpc.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0,
        stdout="2\n",
    ))

    assert lupine_rpc.count_client_connections(1234, 14833) == 2
