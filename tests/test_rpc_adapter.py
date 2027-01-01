import hashlib
import ipaddress
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import datetime

from rpc_adapter import AUTH_MAGIC, AuthenticatedRpcAdapter, TOKEN_BYTES
from rpc_client_proxy import RpcClientProxy


class RpcAdapterTests(unittest.TestCase):
    def _identity(self, root):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .sign(key, hashes.SHA256())
        )
        cert_path, key_path = Path(root) / "test.crt", Path(root) / "test.key"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return cert_path, key_path, hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()

    def test_roundtrip_requires_valid_token_and_tls_pin(self):
        with tempfile.TemporaryDirectory() as root:
            cert, key, fingerprint = self._identity(root)
            token = b"A" * TOKEN_BYTES
            backend = socket.socket()
            backend.bind(("127.0.0.1", 0))
            backend.listen(1)
            backend_port = backend.getsockname()[1]

            def echo():
                try:
                    conn, _ = backend.accept()
                    with conn:
                        while True:
                            data = conn.recv(4096)
                            if not data:
                                return
                            conn.sendall(data)
                except OSError:
                    return

            threading.Thread(target=echo, daemon=True).start()
            reservation = socket.socket()
            reservation.bind(("127.0.0.1", 0))
            adapter_port = reservation.getsockname()[1]
            reservation.close()
            adapter = AuthenticatedRpcAdapter(
                "127.0.0.1", adapter_port, cert, key, token, backend_port=backend_port
            )
            thread = threading.Thread(target=adapter.serve_forever, daemon=True)
            thread.start()
            token_path = Path(root) / "guest-token"
            token_path.write_bytes(token)
            proxy_reservation = socket.socket()
            proxy_reservation.bind(("127.0.0.1", 0))
            proxy_port = proxy_reservation.getsockname()[1]
            proxy_reservation.close()
            proxy = RpcClientProxy(proxy_port, "127.0.0.1", adapter_port, str(token_path), fingerprint)
            proxy_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
            proxy_thread.start()
            try:
                for _ in range(50):
                    try:
                        with socket.create_connection(("127.0.0.1", proxy_port), timeout=0.1) as client:
                            client.sendall(b"hello")
                            self.assertEqual(client.recv(5), b"hello")
                            break
                    except OSError:
                        threading.Event().wait(0.02)
                else:
                    self.fail("proxy listener did not become ready")
                self.assertEqual(proxy.cert_sha256, fingerprint)
            finally:
                proxy.stop()
                adapter.stop()
                backend.close()

    def test_bad_token_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            cert, key, _ = self._identity(root)
            backend = socket.socket()
            backend.bind(("127.0.0.1", 0))
            backend.listen(1)
            backend.settimeout(0.2)
            reservation = socket.socket()
            reservation.bind(("127.0.0.1", 0))
            adapter_port = reservation.getsockname()[1]
            reservation.close()
            adapter = AuthenticatedRpcAdapter(
                "127.0.0.1", adapter_port, cert, key, b"A" * TOKEN_BYTES,
                backend_port=backend.getsockname()[1],
            )
            threading.Thread(target=adapter.serve_forever, daemon=True).start()
            try:
                import ssl
                raw = socket.create_connection(("127.0.0.1", adapter_port), timeout=2)
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                with context.wrap_socket(raw, server_hostname="test") as secure:
                    secure.sendall(AUTH_MAGIC + b"B" * TOKEN_BYTES)
                    secure.settimeout(0.5)
                    self.assertEqual(secure.recv(1), b"")
                with self.assertRaises(socket.timeout):
                    backend.accept()
            finally:
                adapter.stop()
                backend.close()

    def test_backend_must_be_loopback(self):
        with self.assertRaises(ValueError):
            AuthenticatedRpcAdapter(
                "127.0.0.1", 1, "missing.crt", "missing.key", b"A" * TOKEN_BYTES,
                backend_host="192.168.1.9",
            )

    def test_token_length_is_enforced(self):
        with tempfile.TemporaryDirectory() as root:
            cert, key, _ = self._identity(root)
            with self.assertRaises(ValueError):
                AuthenticatedRpcAdapter("127.0.0.1", 1, cert, key, b"short")


if __name__ == "__main__":
    unittest.main()
