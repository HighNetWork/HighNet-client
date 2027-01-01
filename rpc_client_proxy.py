"""Guest-side localhost proxy: pinned TLS + bearer token, then raw llama RPC."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import socket
import ssl
import threading
from pathlib import Path

from rpc_adapter import AUTH_MAGIC, TOKEN_BYTES, _copy_bidirectional


def _load_token(path: str) -> bytes:
    token = Path(path).read_bytes()
    if len(token) != TOKEN_BYTES:
        raise ValueError(f"token file must contain exactly {TOKEN_BYTES} bytes")
    return token


class RpcClientProxy:
    def __init__(
        self,
        listen_port: int,
        adapter_host: str,
        adapter_port: int,
        token_file: str,
        cert_sha256: str,
    ):
        ipaddress.ip_address(adapter_host)
        if len(cert_sha256) != 64:
            raise ValueError("certificate pin must be a SHA-256 hex fingerprint")
        self.listen_port = listen_port
        self.adapter_host = adapter_host
        self.adapter_port = adapter_port
        self.token = _load_token(token_file)
        self.cert_sha256 = cert_sha256.lower()
        self._stop = threading.Event()
        self.listener: socket.socket | None = None
        self.bound_port = listen_port

    def serve_forever(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.listen_port))
        listener.listen(64)
        listener.settimeout(0.5)
        self.listener = listener
        self.bound_port = listener.getsockname()[1]
        try:
            while not self._stop.is_set():
                try:
                    local, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    raise
                threading.Thread(target=self._serve_one, args=(local,), daemon=True).start()
        finally:
            listener.close()

    def stop(self) -> None:
        self._stop.set()
        if self.listener is not None:
            try:
                self.listener.close()
            except OSError:
                pass

    def _serve_one(self, local: socket.socket) -> None:
        with local:
            try:
                raw = socket.create_connection(
                    (self.adapter_host, self.adapter_port), timeout=8
                )
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                with context.wrap_socket(raw, server_hostname="HighNet RPC Adapter") as secure:
                    fingerprint = hashlib.sha256(secure.getpeercert(binary_form=True)).hexdigest()
                    if not __import__("hmac").compare_digest(fingerprint, self.cert_sha256):
                        return
                    secure.sendall(AUTH_MAGIC + self.token)
                    secure.settimeout(None)
                    _copy_bidirectional(local, secure)
            except (OSError, ssl.SSLError):
                return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-port", type=int, default=50054)
    parser.add_argument("--adapter-host", required=True)
    parser.add_argument("--adapter-port", type=int, default=50053)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--cert-sha256", required=True)
    args = parser.parse_args()
    proxy = RpcClientProxy(
        args.listen_port, args.adapter_host, args.adapter_port, args.token_file, args.cert_sha256
    )
    proxy.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
