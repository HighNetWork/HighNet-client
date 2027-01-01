from __future__ import annotations

import hashlib
import http.client
import json
import os
import secrets
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urljoin

from .identity import load_or_issue_certificate, sign_device_request
from .paths import qcow2_path

DEFAULT_NODE_API_URL = ""


def _api_url() -> str:
    value = os.environ.get("HIGHNET_NODE_API_URL", DEFAULT_NODE_API_URL).rstrip("/")
    parsed = urlsplit(value)
    if not parsed.netloc:
        raise RuntimeError("HIGHNET_NODE_API_URL is not configured")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}):
        raise RuntimeError("HighNet network service must use HTTPS except on loopback")
    return value


def _signed_request(api_url: str, credentials: dict, method: str, path: str):
    headers = sign_device_request(credentials, method, path, int(time.time()), secrets.token_urlsafe(24), b"")
    headers["Cache-Control"] = "no-store"
    return urllib.request.Request(urljoin(api_url + "/", path.lstrip("/")), headers=headers, method=method)


def ensure_image() -> Path:
    target = qcow2_path()
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    api_url = _api_url()
    pin = os.environ.get("HIGHNET_DEVICE_CA_SHA256", "").strip() or None
    credentials = load_or_issue_certificate(api_url, expected_ca_sha256=pin)
    try:
        request = _signed_request(api_url, credentials, "GET", "/v1/manifest")
        with urllib.request.urlopen(request, timeout=60) as response:
            manifest = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Could not retrieve the QCOW2 manifest ({type(exc).__name__})") from None

    try:
        expected_size = int(manifest["size"])
        expected_hash = str(manifest["sha256"]).lower()
        image_path = manifest["image"]
        image_url = urlsplit(image_path)
        if expected_size <= 0 or len(expected_hash) != 64:
            raise ValueError
        bytes.fromhex(expected_hash)
        if not isinstance(image_path, str) or not image_path.startswith("/") or image_url.scheme or image_url.netloc:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("HighNet network service returned an invalid QCOW2 manifest") from None

    reserve = max(128 * 1024 * 1024, expected_size // 20)
    if shutil.disk_usage(target.parent).free < expected_size + reserve:
        raise RuntimeError("Not enough free disk space to download the HighNet QCOW2 image")

    fd, temp_name = tempfile.mkstemp(prefix=".compute-", suffix=".download", dir=target.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        for attempt in range(3):
            digest = hashlib.sha256()
            received = 0
            request = _signed_request(api_url, credentials, "GET", image_path)
            try:
                with temp.open("wb") as destination, urllib.request.urlopen(request, timeout=120) as source:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        received += len(chunk)
                        if received > expected_size:
                            raise RuntimeError("QCOW2 image exceeded the manifest size")
                        digest.update(chunk)
                        destination.write(chunk)
                    destination.flush()
                    os.fsync(destination.fileno())
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
                continue
            break
        if received != expected_size or digest.hexdigest() != expected_hash:
            raise RuntimeError("Downloaded QCOW2 image failed size or SHA-256 verification")
        os.chmod(temp, 0o600)
        try:
            os.link(temp, target, follow_symlinks=False)
        except FileExistsError:
            raise RuntimeError("QCOW2 destination appeared during download; refusing to overwrite it") from None
        temp.unlink()
        return target
    except Exception:
        temp.unlink(missing_ok=True)
        raise
