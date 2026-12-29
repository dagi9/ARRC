"""Backend data adapter for ARRC Desktop.

Converts raw backend data structures into UI-friendly formats.
This is a read-only adapter - it never modifies backend state.
All backend writes (agent spawn, task creation, etc.) go through
existing ARRC backend interfaces.
"""

from __future__ import annotations

import json
from typing import Any


def _safe_str(value: Any, default: str = "unknown") -> str:
    """Return value as string, or default if None/empty."""
    if value is None or value == "":
        return default
    return str(value)


def _safe_list(value: Any, default: list | None = None) -> list:
    """Return value as list, or default if None/not a list."""
    if value is None:
        return default if default is not None else []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, ValueError):
            pass
        return [value]
    return default if default is not None else []


def _safe_dict(value: Any, default: dict | None = None) -> dict:
    """Return value as dict, or default if None/not a dict."""
    if value is None:
        return default if default is not None else {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, ValueError):
            pass
    return default if default is not None else {}


def _safe_int(value: Any, default: int = 0) -> int:
    """Return value as int, or default if not convertible."""
    if value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _safe_bool(value: Any, default: bool = False) -> bool:
    """Return value as bool, or default if not convertible."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return bool(value)


def _normalize_status(value: Any, default: str = "unknown") -> str:
    """Normalize a status string."""
    if value is None:
        return default
    return str(value).lower()


def _redact_secrets(text: str) -> str:
    """Redact potential secret values from text."""
    if not text:
        return text
    import re
    # Redact patterns that look like API keys
    text = re.sub(r"nvapi_[A-Za-z0-9_-]+", "[REDACTED]", text)
    text = re.sub(r"rc_live_[A-Za-z0-9_-]+", "[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9_-]+", "[REDACTED]", text)
    return text


# ------------------------------------------------------------------
# Overview
# ------------------------------------------------------------------

def adapt_overview(raw: dict[str, Any]) -> dict[str, Any]:
    """Adapt orchestrator overview data for UI display."""
    return {
        "active_agents": _safe_int(raw.get("active_agents"), 0),
        "running_agents": _safe_int(raw.get("running_agents"), 0),
        "max_agents": _safe_int(raw.get("max_agents"), 7),
        "available_slots": _safe_int(raw.get("available_slots"), 0),
        "pending_tasks": _safe_int(raw.get("pending_tasks"), 0),
        "completed_tasks": _safe_int(raw.get("completed_tasks"), 0),
        "failed_tasks": _safe_int(raw.get("failed_tasks"), 0),
        "redis_healthy": _safe_bool(raw.get("redis_healthy"), False),
        "recent_activity": _safe_list(raw.get("recent_activity"), []),
    }


# ------------------------------------------------------------------
# Agents
# ------------------------------------------------------------------

def adapt_agents(raw_agents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adapt agent list for UI display."""
    adapted = []
    for agent in raw_agents:
        adapted.append({
            "agent_id": _safe_str(agent.get("agent_id"), "unknown"),
            "role": _safe_str(agent.get("role"), "unknown"),
            "model": _safe_str(agent.get("model"), "unknown"),
            "status": _normalize_status(agent.get("status")),
            "task_id": _safe_str(agent.get("task_id"), "") or None,
            "created_at": _safe_str(agent.get("created_at"), ""),
            "updated_at": _safe_str(agent.get("updated_at"), ""),
            "started_at": _safe_str(agent.get("started_at"), ""),
            "finished_at": _safe_str(agent.get("finished_at"), ""),
            "exit_code": _safe_int(agent.get("exit_code")) if agent.get("exit_code") is not None else None,
            "error_message": _safe_str(agent.get("error_message"), "") or None,
            "resource_allocation": _safe_dict(agent.get("resource_allocation"), {}),
            "permission_boundary": _safe_dict(agent.get("permission_boundary"), {}),
            "execution_history": _safe_list(agent.get("execution_history"), []),
        })
    return adapted


def adapt_agent_detail(raw_agent: dict[str, Any]) -> dict[str, Any]:
    """Adapt a single agent detail for UI display."""
    adapted = adapt_agents([raw_agent])
    if not adapted:
        return {
            "agent_id": "unknown",
            "role": "unknown",
            "model": "unknown",
            "status": "unknown",
            "error": "Agent data not available",
        }
    detail = adapted[0]
    detail["has_error"] = bool(detail.get("error_message"))
    return detail


# ------------------------------------------------------------------
# Tasks
# ------------------------------------------------------------------

def adapt_tasks(raw_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adapt task list for UI display."""
    adapted = []
    for task in raw_tasks:
        adapted.append({
            "task_id": _safe_str(task.get("task_id"), "unknown"),
            "title": _safe_str(task.get("title"), "Untitled"),
            "description": _safe_str(task.get("description"), ""),
            "status": _normalize_status(task.get("status")),
            "priority": _safe_int(task.get("priority"), 50),
            "role_required": _safe_str(task.get("role_required"), "") or None,
            "assigned_agent_id": _safe_str(task.get("assigned_agent_id"), "") or None,
            "parent_task_id": _safe_str(task.get("parent_task_id"), "") or None,
            "dependencies": _safe_list(task.get("dependencies"), []),
            "created_at": _safe_str(task.get("created_at"), ""),
            "updated_at": _safe_str(task.get("updated_at"), ""),
            "completed_at": _safe_str(task.get("completed_at"), ""),
            "error_message": _safe_str(task.get("error_message"), "") or None,
            "acceptance_criteria": _safe_list(task.get("acceptance_criteria"), []),
            "deliverable_refs": _safe_list(task.get("deliverable_refs"), []),
        })
    return adapted


def adapt_task_detail(raw_task: dict[str, Any]) -> dict[str, Any]:
    """Adapt a single task detail for UI display."""
    adapted = adapt_tasks([raw_task])
    if not adapted:
        return {
            "task_id": "unknown",
            "title": "Unknown",
            "error": "Task data not available",
        }
    detail = adapted[0]
    detail["is_terminal"] = detail["status"] in ("completed", "failed", "cancelled")
    detail["has_error"] = bool(detail.get("error_message"))
    return detail


# ------------------------------------------------------------------
# Resources
# ------------------------------------------------------------------

def adapt_resources(raw: dict[str, Any]) -> dict[str, Any]:
    """Adapt resource data for UI display."""
    agents = _safe_list(raw.get("agents"), [])
    return {
        "agent_concurrency": _safe_int(raw.get("agent_concurrency"), 0),
        "max_agents": _safe_int(raw.get("max_agents"), 7),
        "model_request_concurrency": _safe_int(raw.get("model_request_concurrency"), 0),
        "max_model_requests": _safe_int(raw.get("max_model_requests"), 7),
        "redis_healthy": _safe_bool(raw.get("redis_healthy"), False),
        "available_agent_slots": _safe_int(raw.get("available_agent_slots"), 0),
        "agents": agents,
        "stats": _safe_dict(raw.get("stats"), {}),
    }


# ------------------------------------------------------------------
# Artifacts
# ------------------------------------------------------------------

def adapt_artifacts(raw_artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adapt artifact list for UI display."""
    adapted = []
    for artifact in raw_artifacts:
        adapted.append({
            "artifact_id": _safe_str(artifact.get("artifact_id"), "unknown"),
            "task_id": _safe_str(artifact.get("task_id"), "") or None,
            "producing_agent_id": _safe_str(artifact.get("producing_agent_id"), "") or None,
            "artifact_type": _safe_str(artifact.get("artifact_type"), "unknown"),
            "storage_location": _safe_str(artifact.get("storage_location"), ""),
            "integrity_hash": _safe_str(artifact.get("integrity_hash"), ""),
            "verification_status": _normalize_status(artifact.get("verification_status")),
            "created_at": _safe_str(artifact.get("created_at"), ""),
            "metadata": _safe_dict(artifact.get("metadata"), {}),
        })
    return adapted


# ------------------------------------------------------------------
# Audit events
# ------------------------------------------------------------------

def adapt_audit_events(raw_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adapt audit event list for UI display."""
    adapted = []
    for event in raw_events:
        details = _safe_dict(event.get("details"), {})
        # Redact any potential secrets in details
        details_str = _redact_secrets(json.dumps(details))
        adapted.append({
            "id": _safe_int(event.get("id"), 0),
            "correlation_id": _safe_str(event.get("correlation_id"), ""),
            "event_type": _safe_str(event.get("event_type"), "unknown"),
            "actor": _safe_str(event.get("actor"), "unknown"),
            "target": _safe_str(event.get("target"), "") or None,
            "details": details,
            "details_str": details_str,
            "timestamp": _safe_str(event.get("timestamp"), ""),
        })
    return adapted


# ------------------------------------------------------------------
# System events
# ------------------------------------------------------------------

def adapt_system_events(raw_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adapt system event list for UI display."""
    adapted = []
    for event in raw_events:
        details = _safe_dict(event.get("details"), {})
        details_str = _redact_secrets(json.dumps(details))
        adapted.append({
            "id": _safe_int(event.get("id"), 0),
            "event_type": _safe_str(event.get("event_type"), "unknown"),
            "source": _safe_str(event.get("source"), "unknown"),
            "details": details,
            "details_str": details_str,
            "timestamp": _safe_str(event.get("timestamp"), ""),
        })
    return adapted


# ------------------------------------------------------------------
# Configuration (safe values only)
# ------------------------------------------------------------------

def adapt_config_values(raw: dict[str, Any]) -> dict[str, Any]:
    """Adapt configuration values for safe UI display.

    Only non-secret values are included. Any value that looks like
    a credential is redacted.
    """
    safe_keys = {
        "sqlite_path", "workspace_root", "litellm_base_url",
        "max_agents", "max_model_requests", "max_tool_executions",
        "max_rpm", "safety_margin", "max_queue_length",
        "lease_ttl_seconds", "heartbeat_interval_seconds",
    }
    adapted = {}
    for key, value in raw.items():
        if key not in safe_keys:
            continue
        adapted[key] = _redact_secrets(_safe_str(value, ""))
    return adapted


# ------------------------------------------------------------------
# Error handling
# ------------------------------------------------------------------

def extract_error_message(exc: Exception) -> str:
    """Extract a safe error message from an exception without exposing secrets."""
    msg = str(exc)
    if not msg:
        return "Unknown error"
    return _redact_secrets(msg)
