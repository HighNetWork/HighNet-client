import os
import tempfile
import json
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch

import llama_rpc


class _ListeningProcess:
    pid = 12345

    def poll(self):
        return None


class _ExitedProcess:
    pid = 12344
    returncode = 1

    def poll(self):
        return self.returncode


class _SocketProbe:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def connect_ex(self, _address):
        return 1


class LlamaRpcTests(unittest.TestCase):
    def _candidate(self, backend, path, devices, indices, **extra):
        return {
            "name": backend,
            "state": "candidate",
            "server_path": str(path),
            "devices": devices,
            "device_indices": indices,
            "excluded_devices": [],
            "diagnostics": [],
            **extra,
        }

    def _fixture_server(self, directory):
        path = Path(directory) / "ggml-rpc-server.exe"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture server")
        return path

    def test_manifest_pins_release_driver_ranges_and_server_executable(self):
        root = Path(__file__).resolve().parents[1]
        manifest = llama_rpc._load_manifest(root)
        server_hashes = set()
        for backend in ("cuda", "vulkan"):
            spec = manifest["backends"][backend]
            path = root / "llama-runtime" / spec["directory"] / manifest["server_executable"]["relative_path"]
            self.assertTrue(path.is_file())
            self.assertEqual(llama_rpc._sha256_file(path), manifest["server_executable"]["sha256"])
            server_hashes.add(llama_rpc._sha256_file(path))
        self.assertEqual(manifest["release"], "b13070")
        self.assertEqual(manifest["backends"]["cuda"]["toolkit"], "12.4")
        self.assertEqual(manifest["backends"]["cuda"]["compute_capability"], {"min": 5.0, "max": 9.0})
        self.assertEqual(manifest["backends"]["cuda"]["windows_driver_min_minor_compat"], "528.33")
        self.assertEqual(len(server_hashes), 1)

    def test_backend_selection_prefers_cuda_then_falls_back_to_vulkan(self):
        manifest = {"release": "fixture", "backends": {"cuda": {}, "vulkan": {}}}
        cuda = {"state": "candidate", "devices": [{"index": 0, "name": "NVIDIA"}], "server_path": "cuda.exe", "device_indices": [0]}
        vulkan = {"state": "candidate", "devices": [{"index": 1, "name": "AMD"}], "server_path": "vulkan.exe", "device_indices": [1]}
        with (
            patch.object(llama_rpc, "_load_manifest", return_value=manifest),
            patch.object(llama_rpc, "_probe_backend", side_effect=[cuda, vulkan]),
        ):
            report = llama_rpc.probe_gpu_backends("unused")
        self.assertEqual(report["selected_backend"], "CUDA")

        cuda_unavailable = {"state": "unavailable", "reason": "unsupported compute capability", "devices": [], "excluded_devices": []}
        with (
            patch.object(llama_rpc, "_load_manifest", return_value=manifest),
            patch.object(llama_rpc, "_probe_backend", side_effect=[cuda_unavailable, vulkan]),
        ):
            report = llama_rpc.probe_gpu_backends("unused")
        self.assertEqual(report["selected_backend"], "VULKAN")

        with (
            patch.object(llama_rpc, "_load_manifest", return_value=manifest),
            patch.object(llama_rpc, "_probe_backend", side_effect=[cuda_unavailable, {"state": "unavailable", "reason": "no Vulkan driver", "devices": [], "excluded_devices": []}]),
        ):
            report = llama_rpc.probe_gpu_backends("unused")
        self.assertEqual(report["state"], "unavailable")
        self.assertIsNone(report["selected_backend"])

    def test_amd_and_intel_only_probe_selects_vulkan_not_cuda(self):
        manifest = {"release": "fixture", "backends": {"cuda": {}, "vulkan": {}}}
        cuda = {"state": "unavailable", "reason": "No CUDA-capable NVIDIA device detected."}
        vulkan = {
            "state": "candidate",
            "devices": [{"index": 0, "name": "AMD Radeon (AMD)"}, {"index": 1, "name": "Intel Arc (Intel)"}],
            "device_indices": [0, 1],
        }
        with (
            patch.object(llama_rpc, "_load_manifest", return_value=manifest),
            patch.object(llama_rpc, "_probe_backend", side_effect=[cuda, vulkan]),
        ):
            report = llama_rpc.probe_gpu_backends("unused")
        self.assertEqual(report["selected_backend"], "VULKAN")
        self.assertEqual([gpu["name"] for gpu in report["backends"]["vulkan"]["devices"]], ["AMD Radeon (AMD)", "Intel Arc (Intel)"])

    def test_cuda_probe_filters_mixed_gpu_generations_and_old_driver_independently(self):
        with tempfile.TemporaryDirectory() as bundle_dir:
            manifest = json.loads((Path(__file__).resolve().parents[1] / "llama-runtime" / "MANIFEST.json").read_text(encoding="utf-8"))
            server = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "cuda")
            manifest["server_executable"]["sha256"] = hashlib.sha256(server.read_bytes()).hexdigest()
            for name in manifest["backends"]["cuda"]["required_files"]:
                (server.parent / name).write_bytes(b"fixture dependency")
            output = (
                "ggml_cuda_init: found 4 CUDA devices (Total VRAM: 28672 MiB)\n"
                "Device 0: Future RTX, compute capability 12.0, VMM: yes\n"
                "Device 1: Old GTX, compute capability 6.1, VMM: yes\n"
                "Device 2: RTX 3080, compute capability 8.6, VMM: yes\n"
                "Device 3: Older-driver RTX, compute capability 8.6, VMM: yes\n"
            )
            nvidia_smi = (
                "0, Future RTX, 560.94, 12.0, 24576\n"
                "1, Old GTX, 510.47, 6.1, 4096\n"
                "2, RTX 3080, 560.94, 8.6, 10240\n"
                "3, Older-driver RTX, 540.10, 8.6, 8192\n"
            )
            with patch.object(llama_rpc.subprocess, "run", side_effect=[
                type("Result", (), {"stdout": output, "returncode": 1})(),
                type("Result", (), {"stdout": nvidia_smi, "returncode": 0})(),
            ]):
                report = llama_rpc._probe_backend(bundle_dir, "cuda", manifest["backends"]["cuda"], manifest)

        self.assertEqual(report["state"], "candidate")
        self.assertEqual([device["index"] for device in report["devices"]], [2, 3])
        self.assertIn("minor-version compatibility", report["devices"][1]["warning"])
        self.assertEqual([device["index"] for device in report["excluded_devices"]], [0, 1])
        self.assertIn("outside this CUDA 12.4 bundle range", report["excluded_devices"][0]["reason"])
        self.assertIn("below the CUDA minor-compatibility floor", report["excluded_devices"][1]["reason"])

    def test_vulkan_probe_reports_amd_and_intel_adapters(self):
        with tempfile.TemporaryDirectory() as bundle_dir:
            manifest = json.loads((Path(__file__).resolve().parents[1] / "llama-runtime" / "MANIFEST.json").read_text(encoding="utf-8"))
            server = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "vulkan")
            manifest["server_executable"]["sha256"] = hashlib.sha256(server.read_bytes()).hexdigest()
            for name in manifest["backends"]["vulkan"]["required_files"]:
                (server.parent / name).write_bytes(b"fixture dependency")
            output = (
                "ggml_vulkan: Found 2 Vulkan devices:\n"
                "ggml_vulkan: 0 = AMD Radeon RX (AMD) | uma: 0 | fp16: 1\n"
                "ggml_vulkan: 1 = Intel Arc (Intel) | uma: 1 | fp16: 1\n"
            )
            with patch.object(llama_rpc.subprocess, "run", return_value=type("Result", (), {"stdout": output, "returncode": 1})()):
                report = llama_rpc._probe_backend(bundle_dir, "vulkan", manifest["backends"]["vulkan"], manifest)

        self.assertEqual(report["state"], "candidate")
        self.assertEqual([device["name"] for device in report["devices"]], ["AMD Radeon RX (AMD)", "Intel Arc (Intel)"])
        self.assertEqual(report["device_indices"], [0, 1])

    def test_rpc_server_starts_cuda_with_only_eligible_ordinals(self):
        with tempfile.TemporaryDirectory() as bundle_dir:
            server_path = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "cuda")
            report = {
                "state": "candidate", "selected_backend": "CUDA",
                "backends": {
                    "cuda": self._candidate("CUDA", server_path, [{"name": "Supported GPU"}], [2]),
                    "vulkan": {"state": "candidate", "devices": [{"name": "Other GPU"}], "device_indices": [0]},
                },
            }

            with (
                patch.object(llama_rpc, "probe_gpu_backends", return_value=report),
                patch.object(llama_rpc.socket, "socket", return_value=_SocketProbe()),
                patch.object(
                    llama_rpc.socket,
                    "create_connection",
                    return_value=_SocketProbe(),
                ),
                patch.object(llama_rpc.subprocess, "Popen", return_value=_ListeningProcess()) as popen,
            ):
                proc, backend, devices = llama_rpc.start_rpc_server(bundle_dir, port=50053)

            self.assertEqual(proc.pid, 12345)
            self.assertEqual(backend, "CUDA")
            self.assertEqual(devices, ["Supported GPU"])
            self.assertEqual(
                popen.call_args.args[0],
                [str(server_path), "--host", "127.0.0.1", "--port", "50053"],
            )
            self.assertEqual(popen.call_args.kwargs["env"]["CUDA_VISIBLE_DEVICES"], "2")

    def test_amd_intel_vulkan_start_uses_only_vulkan_devices(self):
        with tempfile.TemporaryDirectory() as bundle_dir:
            vulkan_path = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "vulkan")
            report = {
                "state": "candidate", "selected_backend": "VULKAN",
                "backends": {
                    "cuda": {"state": "unavailable", "reason": "No NVIDIA CUDA device detected."},
                    "vulkan": self._candidate("Vulkan", vulkan_path, [
                        {"name": "AMD Radeon (AMD)"}, {"name": "Intel Arc (Intel)"},
                    ], [0, 1]),
                },
            }
            with (
                patch.object(llama_rpc, "probe_gpu_backends", return_value=report),
                patch.object(llama_rpc.socket, "socket", return_value=_SocketProbe()),
                patch.object(llama_rpc.socket, "create_connection", return_value=_SocketProbe()),
                patch.object(llama_rpc.subprocess, "Popen", return_value=_ListeningProcess()) as popen,
            ):
                proc, backend, devices = llama_rpc.start_rpc_server(bundle_dir)

            self.assertEqual(proc.pid, 12345)
            self.assertEqual(backend, "Vulkan")
            self.assertEqual(devices, ["AMD Radeon (AMD)", "Intel Arc (Intel)"])
            self.assertEqual(popen.call_args.args[0][-2:], ["--device", "0,1"])
            self.assertNotIn("CUDA_VISIBLE_DEVICES", popen.call_args.kwargs["env"])

    def test_vulkan_fallback_is_tried_if_cuda_server_exits_during_startup(self):
        with tempfile.TemporaryDirectory() as bundle_dir:
            cuda_path = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "cuda")
            vulkan_path = self._fixture_server(Path(bundle_dir) / "llama-runtime" / "vulkan")
            report = {
                "state": "candidate", "selected_backend": "CUDA",
                "backends": {
                    "cuda": self._candidate("CUDA", cuda_path, [{"name": "NVIDIA"}], [0]),
                    "vulkan": self._candidate("Vulkan", vulkan_path, [{"name": "AMD Vulkan GPU"}], [1]),
                },
            }

            with (
                patch.object(llama_rpc, "probe_gpu_backends", return_value=report),
                patch.object(llama_rpc.socket, "socket", return_value=_SocketProbe()),
                patch.object(llama_rpc.socket, "create_connection", return_value=_SocketProbe()),
                patch.object(llama_rpc.subprocess, "Popen", side_effect=[_ExitedProcess(), _ListeningProcess()]) as popen,
            ):
                proc, backend, devices, details = llama_rpc.start_rpc_server(bundle_dir, return_details=True)

            self.assertEqual(proc.pid, 12345)
            self.assertEqual(backend, "Vulkan")
            self.assertEqual(devices, ["AMD Vulkan GPU"])
            self.assertEqual(popen.call_count, 2)
            self.assertEqual(details["selected_backend"], "Vulkan")
            self.assertEqual(popen.call_args.args[0][-2:], ["--device", "1"])


if __name__ == "__main__":
    unittest.main()
