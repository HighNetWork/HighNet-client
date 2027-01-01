from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "linux":
    pytest.skip("Linux image download tests require Linux", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from highnet_linux import image as linux_image


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False


def _configure_download(monkeypatch, tmp_path, manifest, payload, free_bytes=10**9, image_responses=None):
    # Download tests use a hermetic URL fixture; never let a production default
    # turn a mocked image test into a request to the live service.
    monkeypatch.setenv("HIGHNET_NODE_API_URL", "https://node.example")
    target = tmp_path / "data" / "compute.qcow2"
    requests = []
    responses = [_Response(json.dumps(manifest).encode("utf-8")), *(image_responses or [_Response(payload)])]
    monkeypatch.setattr(linux_image, "qcow2_path", lambda: target)
    monkeypatch.setattr(linux_image, "load_or_issue_certificate", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(linux_image, "_signed_request", lambda _url, _credentials, _method, path: path)
    monkeypatch.setattr(linux_image.shutil, "disk_usage", lambda _path: SimpleNamespace(free=free_bytes))

    def fake_urlopen(request, **_kwargs):
        requests.append(request)
        if not responses:
            raise AssertionError("unexpected extra image request")
        return responses.pop(0)

    monkeypatch.setattr(linux_image.urllib.request, "urlopen", fake_urlopen)
    return target, requests, responses


def test_linux_image_download_verifies_hash_and_installs_private_file(tmp_path, monkeypatch):
    payload = b"authorized qcow2 test payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}
    target, requests, responses = _configure_download(monkeypatch, tmp_path, manifest, payload)

    result = linux_image.ensure_image()

    assert result == target
    assert target.read_bytes() == payload
    assert target.stat().st_mode & 0o077 == 0
    assert requests == ["/v1/manifest", "/v1/image"]
    assert not responses
    assert list(target.parent.iterdir()) == [target]


def test_linux_image_download_hash_mismatch_removes_partial_file(tmp_path, monkeypatch):
    payload = b"tampered qcow2 test payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(b"different payload").hexdigest(), "image": "/v1/image"}
    target, _requests, _responses = _configure_download(monkeypatch, tmp_path, manifest, payload)

    with pytest.raises(RuntimeError, match="SHA-256 verification"):
        linux_image.ensure_image()

    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_linux_image_download_rejects_external_manifest_url_before_fetching(tmp_path, monkeypatch):
    payload = b"payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "//attacker.invalid/image"}
    target, requests, _responses = _configure_download(monkeypatch, tmp_path, manifest, payload)

    with pytest.raises(RuntimeError, match="invalid QCOW2 manifest"):
        linux_image.ensure_image()

    assert requests == ["/v1/manifest"]
    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_linux_image_download_checks_space_before_fetching_payload(tmp_path, monkeypatch):
    payload = b"payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}
    reserve = 128 * 1024 * 1024
    target, requests, _responses = _configure_download(
        monkeypatch, tmp_path, manifest, payload, free_bytes=len(payload) + reserve - 1,
    )

    with pytest.raises(RuntimeError, match="Not enough free disk space"):
        linux_image.ensure_image()

    assert requests == ["/v1/manifest"]
    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_linux_image_download_rejects_oversized_response_and_cleans_temp(tmp_path, monkeypatch):
    payload = b"larger-than-manifest"
    manifest = {"size": len(payload) - 1, "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}
    target, _requests, _responses = _configure_download(monkeypatch, tmp_path, manifest, payload)

    with pytest.raises(RuntimeError, match="exceeded the manifest size"):
        linux_image.ensure_image()

    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_linux_image_download_retries_transient_network_failure(tmp_path, monkeypatch):
    payload = b"authorized qcow2 test payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}

    class _InterruptedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            raise urllib.error.URLError("temporary connection drop")

    target, requests, responses = _configure_download(
        monkeypatch, tmp_path, manifest, payload,
        image_responses=[_InterruptedResponse(), _Response(payload)],
    )
    monkeypatch.setattr(linux_image.time, "sleep", lambda _delay: None)

    result = linux_image.ensure_image()

    assert result == target
    assert target.read_bytes() == payload
    assert requests == ["/v1/manifest", "/v1/image", "/v1/image"]
    assert not responses
    assert list(target.parent.iterdir()) == [target]


def test_linux_image_download_stops_after_three_transient_failures_and_cleans_temp(tmp_path, monkeypatch):
    payload = b"authorized qcow2 test payload"
    manifest = {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "image": "/v1/image"}

    class _InterruptedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            raise urllib.error.URLError("temporary connection drop")

    target, requests, responses = _configure_download(
        monkeypatch, tmp_path, manifest, payload,
        image_responses=[_InterruptedResponse(), _InterruptedResponse(), _InterruptedResponse()],
    )
    monkeypatch.setattr(linux_image.time, "sleep", lambda _delay: None)

    with pytest.raises(urllib.error.URLError, match="temporary connection drop"):
        linux_image.ensure_image()

    assert requests == ["/v1/manifest", "/v1/image", "/v1/image", "/v1/image"]
    assert not responses
    assert not target.exists()
    assert list(target.parent.iterdir()) == []
