"""Tests for Kilo configuration integration and LiteLLM checks."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from arrc.desktop.runtime import setup_config


def test_configure_mcp_server_preserves_config(tmp_path, monkeypatch):
    config_path = tmp_path / "kilo.jsonc"
    config_path.write_text(
        json.dumps(
            {
                "permission": {"read": {"*": "allow"}},
                "mcp": {
                    "penpot": {"type": "remote", "url": "https://example.com"}
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        setup_config, "resolve_kilo_config_path", lambda: config_path
    )

    setup_config.configure_mcp_server(
        mcp_name="arrc",
        mcp_command="python3",
        mcp_args=["-m", "arrc.mcp.stdio_server"],
        mcp_env={"ARRC_WORKSPACE_ROOT": "/tmp/arrc"},
    )

    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["permission"] == {"read": {"*": "allow"}}
    assert "penpot" in data["mcp"]
    entry = data["mcp"]["arrc"]
    assert entry["type"] == "local"
    assert entry["command"] == ["python3", "-m", "arrc.mcp.stdio_server"]
    assert entry["environment"]["ARRC_WORKSPACE_ROOT"] == "/tmp/arrc"
    assert (tmp_path / "kilo.jsonc.arrc.bak").exists()
    assert setup_config.is_mcp_configured("arrc") is True


def test_ensure_kilo_mcp_configured_is_idempotent(tmp_path, monkeypatch):
    config_path = tmp_path / "kilo.jsonc"
    monkeypatch.setattr(
        setup_config, "resolve_kilo_config_path", lambda: config_path
    )
    configured, changed, message = setup_config.ensure_kilo_mcp_configured()
    assert configured is True
    assert changed is True
    assert config_path.exists()

    configured2, changed2, _ = setup_config.ensure_kilo_mcp_configured()
    assert configured2 is True
    assert changed2 is False


def test_check_litellm_treats_401_as_reachable(monkeypatch):
    def raise_401(*args, **kwargs):
        raise urllib.error.HTTPError(
            "http://localhost:4000/health", 401, "Unauthorized", {}, None
        )

    monkeypatch.setattr(urllib.request, "urlopen", raise_401)
    result = setup_config.check_litellm("http://localhost:4000")
    assert result.available is True
    assert "authentication" in result.detail or "LiteLLM" in result.detail


def test_check_litellm_sends_bearer_token(monkeypatch):
    captured = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=0):
        captured["headers"] = dict(req.header_items())
        return FakeResponse()

    monkeypatch.setattr(setup_config, "read_secret_env", lambda: {"LITELLM_MASTER_KEY": "secret"})
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    result = setup_config.check_litellm("http://localhost:4000")
    assert result.available is True
    assert captured["headers"].get("Authorization") == "Bearer secret"
