import start_vm


def test_luks_fetch_retries_when_local_api_is_starting(monkeypatch):
    calls = []

    def fetch():
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError("Could not reach the HighNet network service")
        return bytearray(b"unlock")

    monkeypatch.setattr(start_vm, "fetch_luks_password", fetch)
    monkeypatch.setattr(start_vm.time, "sleep", lambda _delay: None)

    result = start_vm.fetch_luks_password_waiting_for_api(timeout=5, retry_interval=1)

    assert result == bytearray(b"unlock")
    assert len(calls) == 2


def test_luks_fetch_does_not_retry_authorization_denial(monkeypatch):
    calls = []

    def denied():
        calls.append(True)
        raise RuntimeError("This device is not authorized by the HighNet API")

    monkeypatch.setattr(start_vm, "fetch_luks_password", denied)

    try:
        start_vm.fetch_luks_password_waiting_for_api(timeout=5, retry_interval=1)
    except RuntimeError as exc:
        assert "not authorized" in str(exc)
    else:
        raise AssertionError("authorization denial should be returned immediately")

    assert len(calls) == 1
