"""Tests for the ARRC setup wizard."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from arrc.desktop.runtime import setup_config
from arrc.desktop.runtime.setup_config import (
    EnvironmentCheck,
    SetupState,
    build_setup_state,
    save_setup_state,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def wizard(app):
    from arrc.desktop.views.setup_wizard import SetupWizard

    with patch(
        "arrc.desktop.runtime.setup_config.run_all_environment_checks",
        return_value=[
            EnvironmentCheck(name="Python", available=True, detail="Python 3.14"),
        ],
    ):
        wiz = SetupWizard()
    yield wiz
    wiz.close()


def _next(wiz):
    wiz._on_next()


def _all_label_texts(wiz):
    return {w.text() for w in wiz._content.findChildren(QLabel)}


def test_revealing_line_edit(app):
    from arrc.desktop.views.setup_wizard import _RevealingLineEdit

    field = _RevealingLineEdit()
    field.setText("nvapi-test")
    assert field.text() == "nvapi-test"
    assert field.secret_text() == "nvapi-test"
    field._toggle_reveal()
    assert field._revealed is True


def test_credentials_stage_input_and_validation(wizard):
    wizard._current_stage = 1
    wizard._refresh_stage()
    assert wizard._api_key_input is not None
    wizard._api_key_input.setText("nvapi-abc")
    assert wizard._state.nvidia_api_key_configured is True
    assert wizard._state.nvidia_api_key_value == "nvapi-abc"
    _next(wizard)
    assert wizard._current_stage == 2


def test_content_is_cleared_between_stages(wizard):
    wizard._current_stage = 0
    wizard._refresh_stage()
    assert "Environment Checks" in _all_label_texts(wizard)
    wizard._current_stage = 1
    wizard._refresh_stage()
    assert "Environment Checks" not in _all_label_texts(wizard)


def test_litellm_stage_uses_own_input(wizard):
    wizard._current_stage = 3
    wizard._refresh_stage()
    assert wizard._litellm_api_key_input is not None
    wizard._litellm_api_key_input.setText("sk-litellm")
    assert wizard._state.litellm_api_key_value == "sk-litellm"


def test_bootstrap_completion_does_not_accept_wizard(wizard):
    wizard._current_stage = 2
    wizard._refresh_stage()
    wizard._on_bootstrap_completed(True, {})
    assert wizard._setup_complete is False


def test_verify_stage_renders_with_live_checks(wizard):
    with patch(
        "arrc.desktop.views.setup_wizard.check_redis",
        return_value=EnvironmentCheck(name="Redis", available=True, detail="ok"),
    ), patch(
        "arrc.desktop.views.setup_wizard.check_litellm",
        return_value=EnvironmentCheck(name="LiteLLM", available=False, detail="down"),
    ), patch(
        "arrc.desktop.views.setup_wizard.is_mcp_configured", return_value=True
    ):
        wizard._current_stage = 7
        wizard._refresh_stage()
    texts = _all_label_texts(wizard)
    assert any("ok" in t for t in texts)
    assert any("down" in t for t in texts)


def test_setup_complete_persistence(tmp_path, monkeypatch):
    state_path = tmp_path / "setup_state.json"
    secrets_path = tmp_path / "secrets.env"
    monkeypatch.setattr(setup_config, "SETUP_STATE_PATH", state_path)
    monkeypatch.setattr(setup_config, "SECRETS_ENV_PATH", secrets_path)

    assert build_setup_state().setup_complete is False
    state = SetupState(setup_complete=True)
    save_setup_state(state)
    assert json.loads(state_path.read_text())["setup_complete"] is True
    assert build_setup_state().setup_complete is True
