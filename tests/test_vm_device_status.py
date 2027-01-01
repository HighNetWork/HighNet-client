from urllib.error import HTTPError
from unittest.mock import patch

import pytest

import start_vm


def test_guest_status_reports_auth_failure_even_if_root_falls_back_to_not_found():
    def deny_status_then_miss_root(request, timeout):
        code = 404 if request.full_url.endswith("/") else 403
        raise HTTPError(request.full_url, code, "denied", {}, None)

    with patch.object(start_vm.urllib.request, "urlopen", side_effect=deny_status_then_miss_root):
        with pytest.raises(PermissionError, match="guest API key"):
            start_vm.fetch_vm_device_status_json("127.0.0.1", timeout=0.1)
