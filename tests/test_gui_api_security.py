import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

import gui_server


class GuiApiSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = gui_server.create_app(gui_token="test-gui-capability")
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def test_api_does_not_grant_cross_origin_access(self):
        response = self.client.get(
            "/api/session",
            headers={
                "Host": "127.0.0.1:8765",
                "Origin": "https://attacker.example",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_api_rejects_dns_rebinding_host(self):
        response = self.client.get(
            "/api/session",
            headers={"Host": "attacker.example", "Origin": "http://attacker.example"},
        )
        self.assertEqual(response.status_code, 403)

    def test_mutation_requires_per_run_capability(self):
        with patch.object(gui_server, "get_runtime_dir", return_value=self.temp.name):
            denied = self.client.post(
                "/api/language",
                headers={"Host": "127.0.0.1:8765"},
                json={"language": "en"},
            )
            self.assertEqual(denied.status_code, 403)

            session = self.client.get(
                "/api/session", headers={"Host": "127.0.0.1:8765"}
            )
            self.assertEqual(session.status_code, 200)
            token = session.get_json()["token"]
            self.assertEqual(token, "test-gui-capability")

            allowed = self.client.post(
                "/api/language",
                headers={
                    "Host": "127.0.0.1:8765",
                    "X-HighNet-GUI-Token": token,
                },
                json={"language": "en"},
            )
            self.assertEqual(allowed.status_code, 200)
            saved = Path(self.temp.name) / ".highnet_ui_preferences.json"
            self.assertTrue(saved.is_file())

    def test_status_exposes_each_partially_available_gpu_backend(self):
        state_path = Path(self.temp.name) / "state.json"
        state_path.write_text(json.dumps({
            "state": "partial",
            "transport": "llama",
            "backend": "llama.cpp RPC (Vulkan)",
            "client_address": "127.0.0.1:50054",
            "services": {
                "lupine": {"state": "unavailable", "error": "No compatible NVIDIA GPU"},
                "llama": {"state": "ready", "backend": "llama.cpp RPC (Vulkan)", "devices": ["AMD Vulkan GPU"]},
            },
        }), encoding="utf-8")

        class _RunningProcess:
            pid = 1234
            def poll(self): return None

        previous = gui_server._app_state.copy()
        try:
            gui_server._app_state.update({
                "proc": _RunningProcess(),
                "vm_state": {"mode_text": "test"},
                "rpc_proc": _RunningProcess(),
                "rpc_info": {"state": "partial", "transport": "llama"},
                "rpc_control": {"state_file": str(state_path)},
                "gpu_sharing": True,
                "launch_done": True,
            })
            with patch.object(gui_server, "query_host_gpu_metrics", return_value=[]):
                response = self.client.get("/api/status", headers={"Host": "127.0.0.1:8765"})
            payload = response.get_json()
            self.assertTrue(payload["gpu_sharing"])
            self.assertEqual(payload["gpu_services"]["lupine"]["state"], "unavailable")
            self.assertEqual(payload["gpu_services"]["llama"]["devices"], ["AMD Vulkan GPU"])
        finally:
            gui_server._app_state.clear()
            gui_server._app_state.update(previous)

    def test_device_status_distinguishes_guest_api_authorization_failure(self):
        with patch.object(
            gui_server,
            "fetch_vm_device_status_json",
            side_effect=PermissionError("guest status API rejected the request"),
        ):
            response = self.client.get("/api/device-status", headers={"Host": "127.0.0.1:8765"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"available": False, "reason": "auth_required"})

    def test_config_exposes_gpu_preflight_results(self):
        compatibility = {
            "state": "candidate", "can_start": True,
            "backends": {
                "lupine": {"state": "unavailable", "reason": "No compatible NVIDIA GPU"},
                "llama": {"state": "candidate", "selected_backend": "Vulkan", "devices": ["AMD test adapter"]},
            },
        }
        disk_limits = {
            "cur_gb": 50, "max_gb": 100, "allocated_gb": 50, "over_budget": False,
            "resize_supported": True, "free_gb_host": 100,
        }
        with (
            patch.object(gui_server, "get_runtime_dir", return_value=self.temp.name),
            patch.object(gui_server, "get_bundle_dir", return_value=self.temp.name),
            patch.object(gui_server, "ensure_qcow2", return_value=str(Path(self.temp.name) / "disk.qcow2")),
            patch.object(gui_server, "_get_disk_limits", return_value=disk_limits),
            patch.object(gui_server, "get_host_memory_mb", return_value=(8192, 4096)),
            patch.object(gui_server, "load_last_profile", return_value={}),
            patch.object(gui_server, "_gpu_compatibility_report", return_value=compatibility),
        ):
            response = self.client.get("/api/config", headers={"Host": "127.0.0.1:8765"})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["gpu_compatibility"]["can_start"])
        self.assertEqual(payload["gpu_compatibility"]["backends"]["llama"]["selected_backend"], "Vulkan")
        self.assertEqual(payload["gpu_compatibility"]["backends"]["lupine"]["state"], "unavailable")

    def test_over_budget_disk_keeps_current_virtual_size_in_config(self):
        compatibility = {"state": "candidate", "can_start": True, "backends": {}}
        disk_limits = {
            "cur_gb": 73,
            "max_gb": 11,
            "allocated_gb": 9,
            "over_budget": True,
            "resize_supported": True,
            "free_gb_host": 2.1,
        }
        with (
            patch.object(gui_server, "get_runtime_dir", return_value=self.temp.name),
            patch.object(gui_server, "get_bundle_dir", return_value=self.temp.name),
            patch.object(gui_server, "ensure_qcow2", return_value=str(Path(self.temp.name) / "disk.qcow2")),
            patch.object(gui_server, "_get_disk_limits", return_value=disk_limits),
            patch.object(gui_server, "get_host_memory_mb", return_value=(8192, 4096)),
            patch.object(gui_server, "load_last_profile", return_value={"disk_gb": 64}),
            patch.object(gui_server, "_gpu_compatibility_report", return_value=compatibility),
        ):
            response = self.client.get("/api/config", headers={"Host": "127.0.0.1:8765"})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["disk"]["cur_gb"], 73)
        self.assertTrue(payload["disk"]["over_budget"])
        self.assertEqual(payload["limits"]["disk_gb"]["max"], 11)
        self.assertEqual(payload["last"]["disk_gb"], 73)

    def test_start_with_over_budget_disk_preserves_current_size_without_launching_vm(self):
        disk_limits = {
            "cur_gb": 73,
            "max_gb": 11,
            "allocated_gb": 9,
            "over_budget": True,
            "resize_supported": True,
            "free_gb_host": 2.1,
        }

        class _DeferredThread:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs
                self.started = False

            def start(self):
                self.started = True

        workers = []

        def defer_thread(*args, **kwargs):
            worker = _DeferredThread(*args, **kwargs)
            workers.append(worker)
            return worker

        previous = gui_server._app_state.copy()
        gui_server._app_state.update({"proc": None, "launch_done": True, "launch_cancel": None})
        try:
            with (
                patch.object(gui_server, "get_runtime_dir", return_value=self.temp.name),
                patch.object(gui_server, "get_bundle_dir", return_value=self.temp.name),
                patch.object(gui_server, "ensure_qcow2", return_value=str(Path(self.temp.name) / "disk.qcow2")),
                patch.object(gui_server, "_get_disk_limits", return_value=disk_limits),
                patch.object(gui_server, "get_host_memory_mb", return_value=(8192, 4096)),
                patch.object(gui_server, "load_last_profile", return_value={"disk_gb": 64}),
                patch.object(gui_server, "save_last_profile") as save_profile,
                patch.object(gui_server.threading, "Thread", side_effect=defer_thread),
            ):
                response = self.client.post(
                    "/api/start",
                    headers={"Host": "127.0.0.1:8765", "X-HighNet-GUI-Token": "test-gui-capability"},
                    json={"ram_mb": 2048, "cpu_cores": 2, "disk_gb": 10, "gpu_sharing": False},
                )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(workers), 1)
            worker = workers[0]
            self.assertTrue(worker.started)
            profile = worker.kwargs["args"][-1]
            self.assertEqual(profile["disk_gb"], 73)
            self.assertEqual(save_profile.call_args.args[1]["disk_gb"], 73)
        finally:
            gui_server._app_state.clear()
            gui_server._app_state.update(previous)

    def test_gpu_preflight_aggregates_backend_candidates_and_reasons(self):
        llama_report = {
            "state": "candidate",
            "selected_backend": "Vulkan",
            "backends": {
                "cuda": {"state": "unavailable", "reason": "No CUDA device passed compatibility checks.", "devices": [], "excluded_devices": []},
                "vulkan": {"state": "candidate", "devices": [{"index": 0, "name": "AMD GPU"}], "excluded_devices": [], "reason": None},
            },
        }
        with (
            patch.object(gui_server, "probe_gpu_backends", return_value=llama_report),
            patch.object(gui_server, "lupine_gpu_compatibility_report", return_value=([], [])),
            patch.object(gui_server, "ensure_server_binary", side_effect=RuntimeError("No NVIDIA GPU was found.")),
        ):
            report = gui_server._gpu_compatibility_report(self.temp.name)

        self.assertTrue(report["can_start"])
        self.assertEqual(report["backends"]["llama"]["state"], "candidate")
        self.assertEqual(report["backends"]["llama"]["selected_backend"], "Vulkan")
        self.assertEqual(report["backends"]["lupine"]["state"], "unavailable")
        self.assertIn("No NVIDIA GPU", report["backends"]["lupine"]["reason"])

    def test_start_rejects_gpu_sharing_when_no_backend_is_a_candidate(self):
        previous = gui_server._app_state.copy()
        gui_server._app_state.update({"proc": None, "launch_done": True})
        unavailable = {
            "state": "unavailable",
            "can_start": False,
            "backends": {
                "lupine": {"state": "unavailable", "reason": "No compatible NVIDIA GPU"},
                "llama": {"state": "unavailable", "reason": "No CUDA or Vulkan GPU detected"},
            },
        }
        try:
            token = self.client.get("/api/session", headers={"Host": "127.0.0.1:8765"}).get_json()["token"]
            with (
                patch.object(gui_server, "get_runtime_dir", return_value=self.temp.name),
                patch.object(gui_server, "get_bundle_dir", return_value=self.temp.name),
                patch.object(gui_server, "_gpu_compatibility_report", return_value=unavailable),
                patch.object(gui_server, "ensure_qcow2", side_effect=AssertionError("disk must not be prepared")),
            ):
                response = self.client.post(
                    "/api/start",
                    headers={"Host": "127.0.0.1:8765", "X-HighNet-GUI-Token": token},
                    json={"gpu_sharing": True},
                )
            payload = response.get_json()
            self.assertEqual(response.status_code, 409)
            self.assertIn("No compatible NVIDIA GPU", payload["error"])
            self.assertIn("No CUDA or Vulkan GPU", payload["error"])
        finally:
            gui_server._app_state.clear()
            gui_server._app_state.update(previous)


if __name__ == "__main__":
    unittest.main()
