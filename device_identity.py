"""Windows device identity and API-issued certificate client support."""

import base64
import ctypes
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import subprocess
import uuid
from ctypes import wintypes
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi(data, protect):
    """Protect identity material for the current Windows user using DPAPI."""
    if os.name != "nt":
        raise RuntimeError("DPAPI device identity storage is available only on Windows")
    data = bytes(data)
    source = ctypes.create_string_buffer(data)
    source_blob = _DataBlob(
        len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte))
    )
    result_blob = _DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if protect:
        function = crypt32.CryptProtectData
        function.argtypes = [
            ctypes.POINTER(_DataBlob),
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        ok = function(
            ctypes.byref(source_blob),
            "HighNet device identity",
            None,
            None,
            None,
            0,
            ctypes.byref(result_blob),
        )
    else:
        function = crypt32.CryptUnprotectData
        function.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        description = wintypes.LPWSTR()
        ok = function(
            ctypes.byref(source_blob),
            ctypes.byref(description),
            None,
            None,
            None,
            0,
            ctypes.byref(result_blob),
        )
        if description:
            kernel32.LocalFree(description)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result_blob.pbData, result_blob.cbData)
    finally:
        kernel32.LocalFree(result_blob.pbData)


def read_smbios_uuid():
    if os.name != "nt":
        raise RuntimeError("SMBIOS identity is supported only on Windows")
    command = (
        "(Get-CimInstance -ClassName Win32_ComputerSystemProduct "
        "-ErrorAction Stop).UUID"
    )
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        device_uuid = str(uuid.UUID(result.stdout.strip()))
    except Exception:
        raise RuntimeError("Could not read the computer SMBIOS UUID") from None
    if uuid.UUID(device_uuid).int in (0, (1 << 128) - 1):
        raise RuntimeError("The computer reports an unusable SMBIOS UUID")
    return device_uuid


def _identity_path():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        local_app_data = str(Path.home() / "AppData" / "Local")
    directory = Path(local_app_data) / "HighNet"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "device-identity.json"


def _new_identity(device_uuid):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return {
        "version": 1,
        "smbios_uuid": device_uuid,
        "private_key_dpapi": base64.b64encode(_dpapi(private_pem, True)).decode("ascii"),
        "public_key_pem": public_pem,
        "certificate_pem": "",
        "ca_certificate_pem": "",
        "device_id": "",
    }, private_key


def _load_identity(path, device_uuid):
    if not path.is_file():
        return _new_identity(device_uuid)
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if stored.get("version") != 1 or stored.get("smbios_uuid") != device_uuid:
            return _new_identity(device_uuid)
        private_pem = _dpapi(
            base64.b64decode(stored["private_key_dpapi"], validate=True), False
        )
        private_key = serialization.load_pem_private_key(private_pem, password=None)
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise ValueError("unexpected device key type")
        public_pem = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        if public_pem != stored.get("public_key_pem"):
            raise ValueError("device public key mismatch")
        return stored, private_key
    except Exception:
        # Do not silently replace a corrupt or unavailable key: that could
        # turn a copied/changed machine identity into a new authorized device.
        raise RuntimeError(
            "The saved HighNet device identity cannot be opened; administrator action is required"
        ) from None


def _save_identity(path, identity):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(identity, separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, path)


def _verify_ca_trust(
    ca_certificate_pem,
    previous_ca_certificate_pem=None,
    expected_ca_sha256=None,
):
    ca_certificate = x509.load_pem_x509_certificate(ca_certificate_pem.encode("ascii"))
    ca_key = ca_certificate.public_key()
    if not isinstance(ca_key, rsa.RSAPublicKey) or ca_key.key_size < 2048:
        raise ValueError("unsupported CA key")
    ca_constraints = ca_certificate.extensions.get_extension_for_class(
        x509.BasicConstraints
    ).value
    ca_usage = ca_certificate.extensions.get_extension_for_class(
        x509.KeyUsage
    ).value
    if not ca_constraints.ca or not ca_usage.key_cert_sign:
        raise ValueError("certificate issuer is not a CA")
    now = dt.datetime.now(dt.timezone.utc)
    if now < ca_certificate.not_valid_before_utc or now >= ca_certificate.not_valid_after_utc:
        raise ValueError("CA certificate is outside its validity period")

    fingerprint = ca_certificate.fingerprint(hashes.SHA256()).hex()
    if expected_ca_sha256:
        expected = expected_ca_sha256.strip().replace(":", "")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", expected) or not hmac.compare_digest(
            fingerprint, expected.lower()
        ):
            raise ValueError("CA fingerprint does not match configured pin")
    elif previous_ca_certificate_pem:
        previous = x509.load_pem_x509_certificate(
            previous_ca_certificate_pem.encode("ascii")
        )
        previous_fingerprint = previous.fingerprint(hashes.SHA256()).hex()
        if not hmac.compare_digest(fingerprint, previous_fingerprint):
            raise ValueError("API CA changed without an out-of-band fingerprint update")
    return ca_certificate


def _verify_issued_certificate(
    certificate_pem,
    ca_certificate_pem,
    private_key,
    device_uuid,
    previous_ca_certificate_pem=None,
    expected_ca_sha256=None,
):
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
        ca_certificate = _verify_ca_trust(
            ca_certificate_pem,
            previous_ca_certificate_pem=previous_ca_certificate_pem,
            expected_ca_sha256=expected_ca_sha256,
        )
        ca_key = ca_certificate.public_key()
        if certificate.issuer != ca_certificate.subject:
            raise ValueError("certificate issuer mismatch")
        ca_key.verify(
            certificate.signature,
            certificate.tbs_certificate_bytes,
            padding.PKCS1v15(),
            certificate.signature_hash_algorithm,
        )
        cert_key = certificate.public_key()
        if not isinstance(cert_key, rsa.RSAPublicKey) or cert_key.key_size < 2048:
            raise ValueError("unsupported device key")
        expected_key = private_key.public_key().public_numbers()
        if cert_key.public_numbers() != expected_key:
            raise ValueError("certificate key mismatch")
        constraints = certificate.extensions.get_extension_for_class(
            x509.BasicConstraints
        ).value
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
        if constraints.ca or not usage.digital_signature or usage.key_cert_sign:
            raise ValueError("device certificate has invalid key usage")
        cn = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if len(cn) != 1:
            raise ValueError("missing device ID")
        uuid_hash = hashlib.sha256(
            str(uuid.UUID(device_uuid)).encode("ascii")
        ).hexdigest()
        public_key_der = cert_key.public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        public_key_hash = hashlib.sha256(public_key_der).hexdigest()
        expected_device_id = "hn-" + hashlib.sha256(
            f"{uuid_hash}:{public_key_hash}".encode("ascii")
        ).hexdigest()[:32]
        if cn[0].value != expected_device_id:
            raise ValueError("device certificate ID mismatch")
        san = certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
        expected_uri = f"urn:highnet:smbios-sha256:{uuid_hash}"
        if expected_uri not in san.get_values_for_type(x509.UniformResourceIdentifier):
            raise ValueError("certificate hardware identity mismatch")
        now = dt.datetime.now(dt.timezone.utc)
        if now < certificate.not_valid_before_utc or now >= certificate.not_valid_after_utc:
            raise ValueError("certificate is outside its validity period")
        return certificate, ca_certificate, cn[0].value
    except Exception:
        raise RuntimeError("API returned an invalid device certificate") from None


def load_or_issue_certificate(api_url, expected_ca_sha256=None):
    """Load the DPAPI-protected device key and revalidate/obtain its API certificate."""
    device_uuid = read_smbios_uuid()
    path = _identity_path()
    identity, private_key = _load_identity(path, device_uuid)
    enrollment_token = os.environ.get("HIGHNET_DEVICE_ENROLLMENT_TOKEN", "").strip()
    # Persist the DPAPI-protected key before contacting the API. If the
    # certificate response is interrupted, the retry must use the same key.
    _save_identity(path, identity)
    request_payload = {
        "smbios_uuid": device_uuid,
        "public_key_pem": identity["public_key_pem"],
    }
    if enrollment_token:
        request_payload["enrollment_token"] = enrollment_token
    request_body = json.dumps(request_payload, separators=(",", ":")).encode("utf-8")
    req = Request(
        f"{api_url.rstrip('/')}/v1/device-certificate",
        data=request_body,
        headers={"Content-Type": "application/json", "Cache-Control": "no-store"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 403:
            raise RuntimeError(
                "This device is not authorized by the HighNet API"
            ) from None
        if exc.code == 409:
            raise RuntimeError(
                "The saved device key does not match the authorized device"
            ) from None
        raise RuntimeError(f"Device certificate request failed (HTTP {exc.code})") from None
    except (URLError, OSError, ValueError):
        raise RuntimeError("Could not reach the HighNet network service") from None
    certificate_pem = payload.get("certificate_pem", "")
    ca_certificate_pem = payload.get("ca_certificate_pem", "")
    certificate, ca_certificate, device_id = _verify_issued_certificate(
        certificate_pem,
        ca_certificate_pem,
        private_key,
        device_uuid,
        previous_ca_certificate_pem=identity.get("ca_certificate_pem"),
        expected_ca_sha256=expected_ca_sha256,
    )
    identity.update(
        certificate_pem=certificate_pem,
        ca_certificate_pem=ca_certificate_pem,
        device_id=device_id,
        certificate_serial=str(certificate.serial_number),
    )
    _save_identity(path, identity)
    if enrollment_token and os.environ.get("HIGHNET_DEVICE_ENROLLMENT_TOKEN") == enrollment_token:
        os.environ.pop("HIGHNET_DEVICE_ENROLLMENT_TOKEN", None)
    return {
        "device_id": device_id,
        "certificate": certificate,
        "ca_certificate": ca_certificate,
        "private_key": private_key,
    }


def sign_device_request(credentials, method, path, timestamp, nonce, body):
    body_hash = hashlib.sha256(body or b"").hexdigest()
    canonical = f"{method}\n{path}\n{timestamp}\n{nonce}\n{body_hash}".encode("utf-8")
    signature = credentials["private_key"].sign(
        canonical, padding.PKCS1v15(), hashes.SHA256()
    )
    certificate_der = credentials["certificate"].public_bytes(
        serialization.Encoding.DER
    )
    return {
        "X-HighNet-Device-ID": credentials["device_id"],
        "X-HighNet-Certificate": base64.b64encode(certificate_der).decode("ascii"),
        "X-HighNet-Signature": base64.b64encode(signature).decode("ascii"),
        "X-HighNet-Timestamp": str(timestamp),
        "X-HighNet-Nonce": nonce,
    }


def decrypt_luks_password(credentials, encrypted_value):
    try:
        ciphertext = base64.b64decode(encrypted_value, validate=True)
        cleartext = credentials["private_key"].decrypt(
            ciphertext,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )
    except Exception:
        raise RuntimeError("Could not decrypt the device unlock response") from None
    if not cleartext:
        raise RuntimeError("The API returned an empty unlock credential")
    return bytearray(cleartext)
