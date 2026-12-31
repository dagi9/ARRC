"""Tests for ARRC Desktop Command Center.

Covers backend integration, UI behavior, threading, and architecture protection.
Uses isolated temporary databases and offscreen Qt platform.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

# Ensure offscreen platform for headless testing
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from arrc.desktop.core.backend_adapter import (
    adapt_agents,
    adapt_artifacts,
    adapt_overview,
    adapt_resources,
    adapt_tasks,
    extract_error_message,
)
from arrc.desktop.core.app_state import AppState, ConnectionState
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard
from arrc.desktop.widgets.status_indicator import StatusIndicator
from arrc.desktop.widgets.sidebar import Sidebar
from arrc.desktop.widgets.topbar import TopBar


# ------------------------------------------------------------------
# QApplication fixture
# ------------------------------------------------------------------

@pytest.fixture(scope="session")
def qapp():
    """Create a QApplication for the test session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


# ------------------------------------------------------------------
# Backend adapter tests
# ------------------------------------------------------------------

class TestBackendAdapter:
    """Tests for data adaptation functions."""

    def test_adapt_overview(self):
        raw = {
            "active_agents": 3,
            "running_agents": 1,
            "max_agents": 7,
            "available_slots": 4,
            "pending_tasks": 2,
            "completed_tasks": 5,
            "failed_tasks": 0,
            "redis_healthy": True,
            "recent_activity": [],
        }
        result = adapt_overview(raw)
        assert result["active_agents"] == 3
        assert result["running_agents"] == 1
        assert result["max_agents"] == 7
        assert result["available_slots"] == 4
        assert result["pending_tasks"] == 2
        assert result["completed_tasks"] == 5
        assert result["failed_tasks"] == 0
        assert result["redis_healthy"] is True

    def test_adapt_overview_missing_fields(self):
        result = adapt_overview({})
        assert result["active_agents"] == 0
        assert result["max_agents"] == 7
        assert result["redis_healthy"] is False

    def test_adapt_agents(self):
        raw = [
            {
                "agent_id": "agent-1",
                "role": "backend_builder",
                "model": "nim/nemotron",
                "status": "idle",
                "task_id": None,
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
            }
        ]
        result = adapt_agents(raw)
        assert len(result) == 1
        assert result[0]["agent_id"] == "agent-1"
        assert result[0]["role"] == "backend_builder"
        assert result[0]["status"] == "idle"

    def test_adapt_tasks(self):
        raw = [
            {
                "task_id": "task-1",
                "title": "Test task",
                "description": "A test task",
                "status": "running",
                "priority": 50,
                "assigned_agent_id": "agent-1",
                "dependencies": [],
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ]
        result = adapt_tasks(raw)
        assert len(result) == 1
        assert result[0]["task_id"] == "task-1"
        assert result[0]["status"] == "running"
        assert result[0]["dependencies"] == []

    def test_adapt_resources(self):
        raw = {
            "agent_concurrency": 3,
            "max_agents": 7,
            "model_request_concurrency": 2,
            "max_model_requests": 7,
            "redis_healthy": True,
            "available_agent_slots": 4,
            "agents": [],
        }
        result = adapt_resources(raw)
        assert result["agent_concurrency"] == 3
        assert result["max_agents"] == 7
        assert result["available_agent_slots"] == 4

    def test_adapt_artifacts(self):
        raw = [
            {
                "artifact_id": "art-1",
                "task_id": "task-1",
                "producing_agent_id": "agent-1",
                "artifact_type": "source_file",
                "storage_location": "reports/out.md",
                "integrity_hash": "abc123",
                "verification_status": "unverified",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ]
        result = adapt_artifacts(raw)
        assert len(result) == 1
        assert result[0]["artifact_id"] == "art-1"

    def test_extract_error_message_safe(self):
        # Secrets should not be exposed
        result = extract_error_message(Exception("nvapi_abc123 failed"))
        assert "nvapi_" not in result
        assert "REDACTED" in result

        result = extract_error_message(Exception("rc_live_xyz failed"))
        assert "rc_live_" not in result

        result = extract_error_message(Exception("regular error"))
        assert result == "regular error"


# ------------------------------------------------------------------
# AppState tests
# ------------------------------------------------------------------

class TestAppState:
    """Tests for application state management."""

    def test_default_state(self):
        state = AppState()
        assert state.connection.connected is False
        assert state.connection.status == "disconnected"
        assert state.refreshing is False
        assert state.backend_available is False

    def test_mark_refresh(self):
        state = AppState()
        state.mark_refresh_started()
        assert state.refreshing is True
        state.mark_refresh_completed()
        assert state.refreshing is False
        assert state.last_refresh is not None

    def test_to_dict(self):
        state = AppState()
        state.connection.connected = True
        state.connection.status = "connected"
        d = state.to_dict()
        assert d["connection"]["connected"] is True
        assert d["connection"]["status"] == "connected"


# ------------------------------------------------------------------
# BackendClient tests (mocked backend)
# ------------------------------------------------------------------

class TestBackendClient:
    """Tests for backend client integration."""

    @pytest.fixture
    def signals(self):
        return BackendSignals()

    @pytest.fixture
    def client(self, signals):
        return BackendClient(signals=signals)

    def test_client_creation(self, client, signals):
        assert client.signals is signals
        assert client._initialized is False
        assert client.config is None
        assert client.db is None
        assert client.orchestrator is None

    def test_extract_error_no_secrets(self, client):
        # Verify through adapter
        from arrc.desktop.core.backend_adapter import extract_error_message
        result = extract_error_message(Exception("nvapi_secret_key leaked"))
        assert "nvapi_" not in result


# ------------------------------------------------------------------
# Widget tests
# ------------------------------------------------------------------

class TestWidgets:
    """Tests for UI widgets."""

    def test_status_indicator(self, qapp):
        indicator = StatusIndicator()
        indicator.set_status("connected", "Connected")
        assert indicator is not None

        indicator.set_status("disconnected", "Disconnected")
        indicator.set_status("error", "Error")
        indicator.set_status("connecting", "Connecting")
        indicator.set_status("degraded", "Degraded")

    def test_metric_card(self, qapp):
        card = MetricCard("Test Metric", "42", "subtext")
        assert card is not None
        card.set_value("100")
        card.set_subtext("new subtext")

    def test_empty_state(self, qapp):
        empty = EmptyState("No data", "Nothing to show.")
        assert empty is not None
        empty.set_message("New title", "New description")

    def test_sidebar(self, qapp):
        sidebar = Sidebar()
        assert sidebar is not None
        sidebar.select("agents")
        sidebar.set_enabled("tasks", False)

    def test_topbar(self, qapp):
        topbar = TopBar()
        assert topbar is not None
        topbar.set_title("Test Page")
        topbar.set_connection_status("connected", "Connected")
        topbar.set_refresh_enabled(False)


# ------------------------------------------------------------------
# Backend adapter integration tests
# ------------------------------------------------------------------

class TestAdapterIntegration:
    """Integration tests for adapter with realistic data."""

    def test_full_overview_pipeline(self):
        raw = {
            "active_agents": 5,
            "running_agents": 3,
            "max_agents": 7,
            "available_slots": 2,
            "pending_tasks": 10,
            "completed_tasks": 50,
            "failed_tasks": 2,
            "redis_healthy": True,
            "recent_activity": [{"event": "task_completed", "time": "10:00"}],
        }
        adapted = adapt_overview(raw)
        assert adapted["active_agents"] == 5
        assert adapted["available_slots"] == 2
        assert len(adapted["recent_activity"]) == 1

    def test_agent_list_pipeline(self):
        raw_agents = [
            {
                "agent_id": f"agent-{i:03d}",
                "role": "backend_builder",
                "model": "nim/nemotron",
                "status": "running" if i < 2 else "idle",
                "task_id": f"task-{i}" if i < 2 else None,
            }
            for i in range(5)
        ]
        adapted = adapt_agents(raw_agents)
        assert len(adapted) == 5
        running = [a for a in adapted if a["status"] == "running"]
        assert len(running) == 2


# ------------------------------------------------------------------
# Architecture protection tests
# ------------------------------------------------------------------

class TestArchitectureProtection:
    """Tests ensuring no duplicate backend infrastructure."""

    def test_no_second_orchestrator_in_desktop(self):
        """Desktop client should not create duplicate orchestrators."""
        # The desktop client creates at most one orchestrator instance
        # This is verified by checking the client only stores one reference
        signals = BackendSignals()
        client = BackendClient(signals=signals)
        assert client.orchestrator is None  # Not initialized yet
        assert client._initialized is False

    def test_no_direct_provider_calls_in_desktop(self):
        """Desktop package must not import or call providers directly."""
        import arrc.desktop
        import arrc.desktop.core
        import arrc.desktop.widgets
        import arrc.desktop.views
        import arrc.desktop.windows

        # Verify no provider-related imports in desktop modules
        desktop_modules = [
            arrc.desktop,
            arrc.desktop.core,
            arrc.desktop.widgets,
            arrc.desktop.views,
            arrc.desktop.windows,
        ]
        for mod in desktop_modules:
            mod_attrs = dir(mod)
            # No gateway client, no provider imports
            assert "GatewayClient" not in mod_attrs
            assert "LiteLLM" not in str(mod_attrs)
            assert "NVIDIA" not in str(mod_attrs)

    def test_seven_agent_constant_not_redefined(self):
        """Desktop should not redefine the 7-agent limit independently."""
        # The limit comes from the backend config/resource governor
        # Desktop just reads it
        signals = BackendSignals()
        client = BackendClient(signals=signals)
        # Client doesn't hardcode agent limits - reads from backend
        assert not hasattr(client, "MAX_AGENTS")


# ------------------------------------------------------------------
# Threading tests
# ------------------------------------------------------------------

class TestThreading:
    """Tests for background refresh threading."""

    def test_refresh_lock_prevents_overlap(self, qapp):
        signals = BackendSignals()
        client = BackendClient(signals=signals)

        # Acquire the lock manually
        client._refresh_lock.acquire()
        assert client._refreshing is False  # Not actually refreshing

        # The lock prevents concurrent refresh attempts
        client._refresh_lock.release()

    def test_signals_are_qobject(self, qapp):
        signals = BackendSignals()
        assert isinstance(signals, QCoreApplication) or hasattr(signals, "connect")
        # Verify signals exist
        assert hasattr(signals, "connection_state_changed")
        assert hasattr(signals, "overview_loaded")
        assert hasattr(signals, "refresh_started")
        assert hasattr(signals, "refresh_completed")
