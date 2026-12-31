"""Core package for ARRC Desktop backend integration."""

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.backend_adapter import (
    adapt_agent_detail,
    adapt_agents,
    adapt_artifacts,
    adapt_audit_events,
    adapt_config_values,
    adapt_overview,
    adapt_resources,
    adapt_system_events,
    adapt_task_detail,
    adapt_tasks,
    extract_error_message,
)
from arrc.desktop.core.app_state import AppState
from arrc.desktop.core.signals import BackendSignals

__all__ = [
    "BackendClient",
    "adapt_overview",
    "adapt_agents",
    "adapt_tasks",
    "adapt_resources",
    "adapt_artifacts",
    "adapt_agent_detail",
    "adapt_task_detail",
    "adapt_audit_events",
    "adapt_system_events",
    "adapt_config_values",
    "extract_error_message",
    "AppState",
    "BackendSignals",
]
