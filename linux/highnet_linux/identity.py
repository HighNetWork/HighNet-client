"""Linux device-key storage and the existing HighNet certificate protocol.

Linux identity keys are stored as unencrypted PEM files protected by Unix file
permissions (0600). Unlike Windows DPAPI, this does not protect keys from root
or a compromised account; deployments needing that guarantee should use a
system keyring/TPM integration.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from device_identity import _verify_issued_certificate, decrypt_luks_password, sign_device_request

from .paths import config_dir


def _machine_uuid() -> str:
    if sys.platform == "darwin":
        ioreg = shutil.which("ioreg") or "/usr/sbin/ioreg"
        try:
            result = subprocess.run(
                [ioreg, "-rd1", "-c", "IOPlatformExpertDevice"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("Could not read the macOS platform UUID with ioreg") from exc
        match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', result.stdout)
        if not match:
            raise RuntimeError("Could not read IOPlatformUUID from ioreg output")
        try:
            return str(uuid.UUID(match.group(1)))
        except ValueError as exc:
            raise RuntimeError("macOS reported an invalid IOPlatformUUID") from exc

    for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            value = path.read_text(encoding="ascii").strip().replace("-", "")
            if len(value) == 32 and any(char != "0" for char in value):
                return str(uuid.UUID(value))
        except (OSError, ValueError):
            continue
    raise RuntimeError("Could not read a stable Linux machine-id")


def _identity_path() -> Path:
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    return directory / "device-identity.json"


def load_or_issue_certificate(api_url: str, expected_ca_sha256: str | None = None):
    device_uuid = _machine_uuid()
    parsed_url = urlsplit(api_url)
    if parsed_url.scheme != "https" and not (parsed_url.scheme == "http" and parsed_url.hostname in {"127.0.0.1", "localhost", "::1"}):
        raise RuntimeError("HighNet network service must use HTTPS except on loopback")
    path = _identity_path()
    enrollment_token = os.environ.get("HIGHNET_DEVICE_ENROLLMENT_TOKEN", "").strip()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("version") != 1 or saved.get("machine_uuid") != device_uuid:
            raise ValueError("identity mismatch")
        key_pem = path.with_suffix(".key").read_bytes()
        private_key = serialization.load_pem_private_key(key_pem, password=None)
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise ValueError("unexpected key type")
    except FileNotFoundError:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        key_pem = private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        key_path = path.with_suffix(".key")
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as target:
            target.write(key_pem)
        saved = {"version": 1, "machine_uuid": device_uuid, "certificate_pem": "", "ca_certificate_pem": ""}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(saved, target, separators=(",", ":"))
    except Exception as exc:
        raise RuntimeError("Saved device identity is invalid; administrator action is required") from exc

    key_path = path.with_suffix(".key")
    os.chmod(key_path, 0o600)
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    body = {"smbios_uuid": device_uuid, "public_key_pem": public_pem}
    if enrollment_token:
        body["enrollment_token"] = enrollment_token
    request = Request(
        f"{api_url.rstrip('/')}/v1/device-certificate",
        data=json.dumps(body, separators=(",", ":")).encode(),
        headers={"Content-Type": "application/json", "Cache-Control": "no-store"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 403:
            raise RuntimeError("This device is not authorized by the HighNet API") from None
        if exc.code == 409:
            raise RuntimeError("The saved device key does not match the authorized device") from None
        raise RuntimeError(f"Device certificate request failed (HTTP {exc.code})") from None
    except (URLError, OSError, ValueError):
        raise RuntimeError("Could not reach the HighNet network service") from None

    certificate_pem = result.get("certificate_pem", "")
    ca_pem = result.get("ca_certificate_pem", "")
    certificate, ca_certificate, device_id = _verify_issued_certificate(
        certificate_pem,
        ca_pem,
        private_key,
        device_uuid,
        previous_ca_certificate_pem=saved.get("ca_certificate_pem") or None,
        expected_ca_sha256=expected_ca_sha256,
    )
    saved.update(certificate_pem=certificate_pem, ca_certificate_pem=ca_pem, device_id=device_id)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as target:
        json.dump(saved, target, separators=(",", ":"))
    os.replace(tmp, path)
    if enrollment_token:
        os.environ.pop("HIGHNET_DEVICE_ENROLLMENT_TOKEN", None)
    return {"device_id": device_id, "certificate": certificate, "ca_certificate": ca_certificate, "private_key": private_key}


__all__ = ["load_or_issue_certificate", "sign_device_request", "decrypt_luks_password"]
