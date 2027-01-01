import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from urllib.error import URLError
from unittest.mock import patch

import start_vm


class ImageDownloadTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(start_vm, "NODE_API_URL", "https://node.example")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _manifest_request(self, manifest):
        @contextlib.contextmanager
        def fake_api_request(path, **_kwargs):
            self.assertEqual(path, "/v1/manifest")
            yield io.BytesIO(json.dumps(manifest).encode("utf-8"))

        return fake_api_request

    def _valid_space(self, *_args):
        return SimpleNamespace(free=10**9)

    def test_download_stops_before_network_when_disk_space_is_insufficient(self):
        requests = []
        manifest = {
            "size": 1024,
            "sha256": "0" * 64,
            "image": "/v1/image",
        }

        @contextlib.contextmanager
        def fake_api_request(path, **_kwargs):
            requests.append(path)
            yield io.BytesIO(json.dumps(manifest).encode("utf-8"))

        with tempfile.TemporaryDirectory() as runtime_dir:
            with patch.object(start_vm, "_node_api_request", side_effect=fake_api_request):
                with patch.object(
                    start_vm.shutil, "disk_usage", return_value=SimpleNamespace(free=1024)
                ):
                    with self.assertRaisesRegex(RuntimeError, "Недостаточно места"):
                        start_vm.ensure_qcow2(runtime_dir)

        self.assertEqual(requests, ["/v1/manifest"])

    def test_hash_mismatch_does_not_install_partial_image(self):
        payload = b"not the expected image"
        manifest = {
            "size": len(payload),
            "sha256": hashlib.sha256(b"different image").hexdigest(),
            "image": "/v1/image",
        }

        with tempfile.TemporaryDirectory() as runtime_dir:
            with patch.object(start_vm, "_node_api_request", self._manifest_request(manifest)):
                with patch.object(start_vm.shutil, "disk_usage", self._valid_space):
                    with patch.object(start_vm, "_DEVICE_CREDENTIALS", object()):
                        with patch.object(start_vm, "sign_device_request", return_value={}):
                            with patch.object(
                                start_vm.urllib.request,
                                "urlopen",
                                return_value=io.BytesIO(payload),
                            ):
                                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                                    start_vm.ensure_qcow2(runtime_dir)

            self.assertFalse(
                os.path.exists(
                    os.path.join(runtime_dir, start_vm.QCOW2_FILENAME)
                )
            )
            self.assertEqual(os.listdir(runtime_dir), [])

    def test_interrupted_download_retries_then_cleans_temporary_file(self):
        manifest = {
            "size": 20,
            "sha256": hashlib.sha256(b"complete image payload").hexdigest(),
            "image": "/v1/image",
        }

        class InterruptedResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _size):
                raise URLError("connection interrupted")

        with tempfile.TemporaryDirectory() as runtime_dir:
            with patch.object(start_vm, "_node_api_request", self._manifest_request(manifest)):
                with patch.object(start_vm.shutil, "disk_usage", self._valid_space):
                    with patch.object(start_vm, "_DEVICE_CREDENTIALS", object()):
                        with patch.object(start_vm, "sign_device_request", return_value={}):
                            with patch.object(
                                start_vm.urllib.request, "urlopen", return_value=InterruptedResponse()
                            ) as urlopen:
                                with patch.object(start_vm.time, "sleep"):
                                    with self.assertRaises(URLError):
                                        start_vm.ensure_qcow2(runtime_dir)

            self.assertEqual(urlopen.call_count, 3)
            self.assertEqual(os.listdir(runtime_dir), [])


if __name__ == "__main__":
    unittest.main()
