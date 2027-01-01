from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import start_vm


def test_network_service_defaults_to_production(monkeypatch):
    monkeypatch.delenv("HIGHNET_NODE_API_URL", raising=False)
    monkeypatch.setattr(start_vm, "_CLIENT_CONFIG", {})

    assert start_vm._configured_node_api_url() == "https://node-api.highnet.work"


def test_network_service_migrates_legacy_loopback_default(monkeypatch):
    monkeypatch.delenv("HIGHNET_NODE_API_URL", raising=False)
    monkeypatch.setattr(
        start_vm,
        "_CLIENT_CONFIG",
        {"api_url": "http://127.0.0.1:8081"},
    )

    assert start_vm._configured_node_api_url() == "https://node-api.highnet.work"


def test_node_api_preserves_explicit_environment_override(monkeypatch):
    monkeypatch.setenv("HIGHNET_NODE_API_URL", "http://127.0.0.1:8081/")
    monkeypatch.setattr(start_vm, "_CLIENT_CONFIG", {})

    assert start_vm._configured_node_api_url() == "http://127.0.0.1:8081"


def test_node_api_preserves_explicit_nonlegacy_config(monkeypatch):
    monkeypatch.delenv("HIGHNET_NODE_API_URL", raising=False)
    monkeypatch.setattr(start_vm, "_CLIENT_CONFIG", {"api_url": "https://staging.example"})

    assert start_vm._configured_node_api_url() == "https://staging.example"
