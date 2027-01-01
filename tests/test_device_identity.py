import io
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import device_identity


class DeviceIdentityEnrollmentTests(unittest.TestCase):
    def test_enrollment_token_is_sent_once_and_removed_after_success(self):
        device_uuid = str(uuid.uuid4())
        token = "one-time-enrollment-token"
        identity = {
            "public_key_pem": "test public key",
            "ca_certificate_pem": "",
        }
        response_body = json.dumps(
            {
                "certificate_pem": "certificate",
                "ca_certificate_pem": "ca-certificate",
            }
        ).encode("utf-8")

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(
                os.environ, {"HIGHNET_DEVICE_ENROLLMENT_TOKEN": token}, clear=False
            ):
                with patch.object(device_identity, "read_smbios_uuid", return_value=device_uuid):
                    with patch.object(
                        device_identity,
                        "_identity_path",
                        return_value=Path(temp_dir) / "device-identity.json",
                    ):
                        with patch.object(
                            device_identity,
                            "_load_identity",
                            return_value=(identity.copy(), object()),
                        ):
                            with patch.object(device_identity, "_save_identity"):
                                with patch.object(
                                        device_identity,
                                        "_verify_issued_certificate",
                                        return_value=(
                                            SimpleNamespace(serial_number=123),
                                            "ca-object",
                                            "hn-test",
                                        ),
                                    ):
                                    with patch.object(
                                        device_identity,
                                        "urlopen",
                                        return_value=io.BytesIO(response_body),
                                    ) as urlopen:
                                        device_identity.load_or_issue_certificate(
                                            "https://api.example.invalid",
                                            expected_ca_sha256="a" * 64,
                                        )

                request = urlopen.call_args.args[0]
                self.assertEqual(
                    json.loads(request.data.decode("utf-8"))["enrollment_token"],
                    token,
                )
                self.assertNotIn("HIGHNET_DEVICE_ENROLLMENT_TOKEN", os.environ)


if __name__ == "__main__":
    unittest.main()
