"""Authenticated TLS bridge from a LAN listener to host-loopback llama.cpp RPC."""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import ipaddress
import os
import socket
import ssl
import threading
from pathlib import Path

AUTH_MAGIC = b"HNRPC/1\n"
TOKEN_BYTES = 32
DEFAULT_PORT = 50053
RPC_HOST = "127.0.0.1"
RPC_PORT = 50052


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, decrypt: bool = False) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI token protection is available only on Windows.")
    source = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    output = _DataBlob()
    crypt = ctypes.windll.crypt32
    kernel = ctypes.windll.kernel32
    if decrypt:
        ok = crypt.CryptUnprotectData(ctypes.byref(blob), None, None, None, None, 1, ctypes.byref(output))
    else:
        ok = crypt.CryptProtectData(ctypes.byref(blob), "HighNet RPC token", None, None, None, 1, ctypes.byref(output))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(output.pbData)


def _recv_exact(sock: socket.socket, length: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < length:
        part = sock.recv(length - len(chunks))
        if not part:
            raise ConnectionError("peer closed during adapter authentication")
        chunks.extend(part)
    return bytes(chunks)


def _copy_bidirectional(left: socket.socket, right: socket.socket) -> None:
    def pump(source: socket.socket, destination: socket.socket) -> None:
        try:
            while True:
                data = source.recv(65536)
                if not data:
                    break
                destination.sendall(data)
        except (OSError, ssl.SSLError):
            pass
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    a = threading.Thread(target=pump, args=(left, right), daemon=True)
    b = threading.Thread(target=pump, args=(right, left), daemon=True)
    a.start()
    b.start()
    a.join()
    b.join()


class AuthenticatedRpcAdapter:
    def __init__(
        self,
        bind_host: str,
        bind_port: int,
        cert_file: str | os.PathLike[str],
        key_file: str | os.PathLike[str],
        token: bytes,
        backend_host: str = RPC_HOST,
        backend_port: int = RPC_PORT,
    ):
        ipaddress.ip_address(bind_host)
        if len(token) != TOKEN_BYTES:
            raise ValueError(f"token must contain exactly {TOKEN_BYTES} bytes")
        if backend_host not in ("127.0.0.1", "::1"):
            raise ValueError("RPC backend must remain on loopback")
        self.bind_host = bind_host
        self.bind_port = bind_port
        self.token = token
        self.backend_host = backend_host
        self.backend_port = backend_port
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_cert_chain(str(cert_file), str(key_file))
        self.listener: socket.socket | None = None
        self._stop = threading.Event()
        self.ready = threading.Event()

    def serve_forever(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((self.bind_host, self.bind_port))
        listener.listen(64)
        listener.settimeout(0.5)
        self.listener = listener
        self.ready.set()
        try:
            while not self._stop.is_set():
                try:
                    raw, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    raise
                threading.Thread(target=self._serve_one, args=(raw,), daemon=True).start()
        finally:
            listener.close()

    def stop(self) -> None:
        self._stop.set()
        if self.listener is not None:
            try:
                self.listener.close()
            except OSError:
                pass

    def _serve_one(self, raw: socket.socket) -> None:
        with raw:
            raw.settimeout(10)
            try:
                with self.context.wrap_socket(raw, server_side=True) as secure:
                    if _recv_exact(secure, len(AUTH_MAGIC)) != AUTH_MAGIC:
                        return
                    candidate = _recv_exact(secure, TOKEN_BYTES)
                    if not __import__("hmac").compare_digest(candidate, self.token):
                        return
                    secure.settimeout(None)
                    with socket.create_connection(
                        (self.backend_host, self.backend_port), timeout=5
                    ) as backend:
                        backend.settimeout(None)
                        _copy_bidirectional(secure, backend)
            except (OSError, ssl.SSLError, ConnectionError):
                return


def load_token(path: str | os.PathLike[str]) -> bytes:
    protected = base64.b64decode(Path(path).read_bytes(), validate=True)
    return _dpapi(protected, decrypt=True)


def create_material(directory: str | os.PathLike[str], san_ip: str) -> tuple[bytes, str]:
    """Create DPAPI-protected token and pinned self-signed TLS identity once."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    import datetime
    import secrets

    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    token_file = root / "rpc-token.dpapi"
    cert_file = root / "rpc-adapter.crt"
    key_file = root / "rpc-adapter.key"
    if token_file.exists() or cert_file.exists() or key_file.exists():
        raise FileExistsError("RPC adapter material already exists; refusing to replace it.")

    token = secrets.token_bytes(TOKEN_BYTES)
    protected = _dpapi(token)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "HighNet RPC Adapter")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(san_ip))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    key_bytes = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    cert_bytes = cert.public_bytes(serialization.Encoding.PEM)
    try:
        token_file.write_bytes(base64.b64encode(protected))
        key_file.write_bytes(key_bytes)
        cert_file.write_bytes(cert_bytes)
    except Exception:
        for path in (token_file, key_file, cert_file):
            try:
                path.unlink()
            except OSError:
                pass
        raise
    fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    return token, fingerprint


def load_or_create_material(directory: str | os.PathLike[str], san_ip: str) -> tuple[bytes, str]:
    """Load existing protected identity, or create it once without overwriting."""
    root = Path(directory)
    token_file = root / "rpc-token.dpapi"
    cert_file = root / "rpc-adapter.crt"
    key_file = root / "rpc-adapter.key"
    present = [path.exists() for path in (token_file, cert_file, key_file)]
    if not any(present):
        return create_material(root, san_ip)
    if not all(present):
        raise RuntimeError("RPC adapter security files are incomplete; refusing to replace them.")

    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if ipaddress.ip_address(san_ip) not in san.get_values_for_type(x509.IPAddress):
            raise RuntimeError("Existing RPC adapter certificate is pinned to a different LAN IP.")
    except x509.ExtensionNotFound as exc:
        raise RuntimeError("Existing RPC adapter certificate has no IP SAN.") from exc
    der = cert.public_bytes(serialization.Encoding.DER)
    return load_token(token_file), hashlib.sha256(der).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, help="host LAN IPv4 address (never 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--token", required=True, help="DPAPI-protected token file")
    args = parser.parse_args()
    adapter = AuthenticatedRpcAdapter(
        args.bind, args.port, args.cert, args.key, load_token(args.token)
    )
    adapter.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
