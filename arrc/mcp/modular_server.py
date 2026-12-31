"""Workspace tool handlers and ModularMCP server for ARRC.

Provides file system operations within the workspace directory.
All operations are sandboxed to the workspace directory with
canonical path resolution and symlink escape prevention.

Also provides the ModularMCP dynamic module registry with
server-side permission enforcement.
"""

from __future__ import annotations

import asyncio
import enum
import fnmatch
import hashlib
import json
import os
import re
import stat
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar
from arrc.bash_exec.executor import BashExecutor
from arrc.core.communication_service import CommunicationService
from arrc.core.logging import logger
from arrc.core.metrics import MetricsAggregator
from arrc.core.permissions import get_permission_service
from arrc.persistence.database import Database
from pathlib import Path

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)

# ------------------------------------------------------------------
# Observability module database (read-only, set externally)
# ------------------------------------------------------------------

_observability_db: Database | None = None


def _set_observability_db(db: Database | None) -> None:
    """Set the database handle for read-only observability queries."""
    global _observability_db
    _observability_db = db


# ------------------------------------------------------------------
# Observability tool definitions (narrowly scoped, read-only)
# ------------------------------------------------------------------

OBSERVABILITY_GET_TASK_HISTORY = {
    "name": "observability.get_task_history",
    "description": "Retrieve the ordered lifecycle event history for a task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Task ID to retrieve history for"},
        },
        "required": ["task_id"],
    },
}

OBSERVABILITY_GET_METRICS = {
    "name": "observability.get_metrics",
    "description": "Retrieve aggregated system observability metrics.",
    "input_schema": {
        "type": "object",
        "properties": {},
    },
}

OBSERVABILITY_GET_AGENT_STATS = {
    "name": "observability.get_agent_stats",
    "description": "Retrieve per-agent execution statistics.",
    "input_schema": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "description": "Agent ID to retrieve stats for"},
        },
        "required": ["agent_id"],
    },
}

OBSERVABILITY_GET_EVENT_TYPES = {
    "name": "observability.get_event_types",
    "description": "List the distinct observability event types recorded.",
    "input_schema": {
        "type": "object",
        "properties": {},
    },
}

# ------------------------------------------------------------------
# M9.3: read-only orchestration inspection tools
# ------------------------------------------------------------------

ORCHESTRATION_GET_TASK_ASSESSMENT = {
    "name": "orchestration.get_task_assessment",
    "description": "Retrieve the stored complexity assessment for a task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Task ID"},
        },
        "required": ["task_id"],
    },
}

ORCHESTRATION_GET_ORCHESTRATION_PLAN = {
    "name": "orchestration.get_orchestration_plan",
    "description": "Retrieve the stored orchestration strategy decision for a task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Task ID"},
        },
        "required": ["task_id"],
    },
}

ORCHESTRATION_GET_SUBTASK_ASSIGNMENTS = {
    "name": "orchestration.get_subtask_assignments",
    "description": "Retrieve agent assignments for the subtasks of a task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Parent task ID"},
        },
        "required": ["task_id"],
    },
}

ORCHESTRATION_TOOLS: list[dict[str, Any]] = [
    ORCHESTRATION_GET_TASK_ASSESSMENT,
    ORCHESTRATION_GET_ORCHESTRATION_PLAN,
    ORCHESTRATION_GET_SUBTASK_ASSIGNMENTS,
]

# ------------------------------------------------------------------
# M9.5: read-only QA inspection tools
# ------------------------------------------------------------------

QA_GET_TASK_RESULT = {
    "name": "qa.get_task_result",
    "description": "Retrieve the QA result for a task run.",
    "input_schema": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "QA run ID"},
        },
        "required": ["run_id"],
    },
}

QA_GET_TASK_HISTORY = {
    "name": "qa.get_task_history",
    "description": "Retrieve the QA run history for a task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Task ID"},
        },
        "required": ["task_id"],
    },
}

QA_GET_ARTIFACT_VERIFICATION = {
    "name": "qa.get_artifact_verification",
    "description": "Retrieve artifact verification checks for a QA run.",
    "input_schema": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "QA run ID"},
        },
        "required": ["run_id"],
    },
}

QA_GET_CRITERIA_RESULTS = {
    "name": "qa.get_criteria_results",
    "description": "Retrieve acceptance criteria evaluation results for a QA run.",
    "input_schema": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "QA run ID"},
        },
        "required": ["run_id"],
    },
}

QA_GET_TEST_RESULTS = {
    "name": "qa.get_test_results",
    "description": "Retrieve test execution results for a QA run.",
    "input_schema": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "QA run ID"},
        },
        "required": ["run_id"],
    },
}

QA_GET_SUMMARY = {
    "name": "qa.get_summary",
    "description": "Retrieve a summary of QA activity across tasks.",
    "input_schema": {
        "type": "object",
        "properties": {},
    },
}

QA_TOOLS: list[dict[str, Any]] = [
    QA_GET_TASK_RESULT,
    QA_GET_TASK_HISTORY,
    QA_GET_ARTIFACT_VERIFICATION,
    QA_GET_CRITERIA_RESULTS,
    QA_GET_TEST_RESULTS,
    QA_GET_SUMMARY,
]

OBSERVABILITY_TOOLS: list[dict[str, Any]] = [
    OBSERVABILITY_GET_TASK_HISTORY,
    OBSERVABILITY_GET_METRICS,
    OBSERVABILITY_GET_AGENT_STATS,
    OBSERVABILITY_GET_EVENT_TYPES,
] + ORCHESTRATION_TOOLS + QA_TOOLS


def get_observability_tool_manifest() -> CapabilityManifest:
    """Return the read-only observability tools capability manifest."""
    return CapabilityManifest(
        module_id="arrc-observability",
        version="1.0.0",
        description=(
            "ARRC read-only observability tools (task history, metrics, "
            "agent stats, orchestration inspection)"
        ),
        capabilities=[
            "get_task_history",
            "get_metrics",
            "get_agent_stats",
            "get_event_types",
            "get_task_assessment",
            "get_orchestration_plan",
            "get_subtask_assignments",
            "qa_get_task_result",
            "qa_get_task_history",
            "qa_get_artifact_verification",
            "qa_get_criteria_results",
            "qa_get_test_results",
            "qa_get_summary",
        ],
        permissions=["observability:read"],
        tool_definitions=OBSERVABILITY_TOOLS,
    )


def _validate_path(workspace_root: str, path: str) -> str:
    """Validate and canonicalize a path within the workspace.

    Raises ValueError if the path escapes the workspace or is a symlink
    that points outside the workspace.
    """
    abs_path = os.path.realpath(os.path.join(workspace_root, path))
    workspace_root = os.path.realpath(workspace_root)
    if not (abs_path == workspace_root or abs_path.startswith(workspace_root + os.sep)):
        raise ValueError(f"Path escapes workspace: {path}")
    return abs_path


# ------------------------------------------------------------------
# Workspace tool handlers
# ------------------------------------------------------------------

async def workspace_read_file(params: dict[str, Any]) -> dict[str, Any]:
    """Read the contents of a file within the workspace."""
    workspace_root = params.get("_workspace_root", "")
    path = params.get("path", "")
    if not path:
        return {"error": {"code": "invalid_arguments", "message": "path is required"}}

    try:
        storage_location = _validate_path(workspace_root, path)
    except ValueError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}

    try:
        with open(storage_location, "r", encoding="utf-8") as f:
            content = f.read()
    except FileNotFoundError:
        return {"error": {"code": "not_found", "message": f"File not found: {path}"}}
    except IsADirectoryError:
        return {"error": {"code": "is_directory", "message": f"Path is a directory: {path}"}}
    except PermissionError:
        return {"error": {"code": "permission_denied", "message": f"Permission denied: {path}"}}
    except UnicodeDecodeError:
        return {"error": {"code": "invalid_encoding", "message": f"File is not valid UTF-8: {path}"}}

    return {"success": True, "content": content, "path": path}


async def workspace_write_file(params: dict[str, Any]) -> dict[str, Any]:
    """Write content to a file within the workspace."""
    workspace_root = params.get("_workspace_root", "")
    path = params.get("path", "")
    content = params.get("content", "")

    if not path:
        return {"error": {"code": "invalid_arguments", "message": "path is required"}}
    if "content" not in params:
        return {"error": {"code": "invalid_arguments", "message": "content is required"}}

    try:
        storage_location = _validate_path(workspace_root, path)
    except ValueError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}

    try:
        os.makedirs(os.path.dirname(storage_location), exist_ok=True)
        with open(storage_location, "w", encoding="utf-8") as f:
            f.write(content)
    except PermissionError:
        return {"error": {"code": "permission_denied", "message": f"Permission denied: {path}"}}
    except OSError as exc:
        return {"error": {"code": "execution_error", "message": f"Failed to write file: {exc}"}}

    return {"success": True, "path": path}


async def workspace_list_files(params: dict[str, Any]) -> dict[str, Any]:
    """List files and directories within a workspace path."""
    workspace_root = params.get("_workspace_root", "")
    path = params.get("path", ".")

    try:
        storage_location = _validate_path(workspace_root, path)
    except ValueError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}

    try:
        names = os.listdir(storage_location)
    except FileNotFoundError:
        return {"error": {"code": "not_found", "message": f"Directory not found: {path}"}}
    except NotADirectoryError:
        return {"error": {"code": "not_directory", "message": f"Path is not a directory: {path}"}}
    except PermissionError:
        return {"error": {"code": "permission_denied", "message": f"Permission denied: {path}"}}

    entries = []
    for name in sorted(names):
        full_path = os.path.join(storage_location, name)
        try:
            is_dir = os.path.isdir(full_path)
            size = os.path.getsize(full_path)
            modified = os.path.getmtime(full_path)
        except OSError:
            size = 0
            modified = 0
            is_dir = False
        entries.append({
            "name": name,
            "is_dir": is_dir,
            "size": size,
            "modified": modified,
        })

    return {"success": True, "entries": entries, "path": path}


async def workspace_search(params: dict[str, Any]) -> dict[str, Any]:
    """Search for files matching a pattern within the workspace."""
    workspace_root = params.get("_workspace_root", "")
    pattern = params.get("pattern", "")
    path = params.get("path", ".")

    if not pattern:
        return {"error": {"code": "invalid_arguments", "message": "pattern is required"}}

    try:
        search_path = _validate_path(workspace_root, path)
    except ValueError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}

    entries = []
    for root, dirs, files in os.walk(search_path):
        for name in files:
            if fnmatch.fnmatch(name, pattern):
                full_path = os.path.join(root, name)
                rel_path = os.path.relpath(full_path, workspace_root)
                try:
                    size = os.path.getsize(full_path)
                    modified = os.path.getmtime(full_path)
                except OSError:
                    size = 0
                    modified = 0
                entries.append({
                    "name": name,
                    "path": rel_path,
                    "is_dir": False,
                    "size": size,
                    "modified": modified,
                })
        for name in dirs:
            full_path = os.path.join(root, name)
            rel_path = os.path.relpath(full_path, workspace_root)
            try:
                size = os.path.getsize(full_path)
                modified = os.path.getmtime(full_path)
            except OSError:
                size = 0
                modified = 0
            entries.append({
                "name": name,
                "path": rel_path,
                "is_dir": True,
                "size": size,
                "modified": modified,
            })

    return {"success": True, "entries": entries, "path": path, "pattern": pattern}


async def workspace_inspect_file(params: dict[str, Any]) -> dict[str, Any]:
    """Get metadata about a file within the workspace."""
    workspace_root = params.get("_workspace_root", "")
    path = params.get("path", "")

    if not path:
        return {"error": {"code": "invalid_arguments", "message": "path is required"}}

    try:
        storage_location = _validate_path(workspace_root, path)
    except ValueError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}

    try:
        stat_result = os.stat(storage_location)
    except FileNotFoundError:
        return {"error": {"code": "not_found", "message": f"File not found: {path}"}}
    except OSError as exc:
        return {"error": {"code": "execution_error", "message": f"Failed to inspect file: {exc}"}}

    return {
        "success": True,
        "path": path,
        "size": stat_result.st_size,
        "modified": stat_result.st_mtime,
        "created": stat_result.st_ctime,
        "is_dir": os.path.isdir(storage_location),
        "is_file": os.path.isfile(storage_location),
        "is_link": os.path.islink(storage_location),
        "permissions": oct(stat_result.st_mode & 0o777),
    }


async def workspace_bash_execute(params: dict[str, Any]) -> dict[str, Any]:
    """Execute a bash command within the workspace sandbox."""
    from arrc.bash_exec.executor import BashExecutor

    workspace_root = params.get("_workspace_root", "")
    command = params.get("command", "")
    args = params.get("args", [])
    agent_id = params.get("_agent_id", "unknown")
    agent_role = params.get("_agent_role", "backend_builder")

    if not command:
        return {"error": {"code": "invalid_arguments", "message": "command is required"}}

    try:
        ex = BashExecutor(
            agent_id=agent_id,
            workspace=workspace_root,
            agent_role=agent_role,
        )
        result = await ex.execute(command, args, cwd=workspace_root)
        return _bash_result_to_dict(result)
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


# ------------------------------------------------------------------
# Communication tool definitions (M3)
# ------------------------------------------------------------------

COMMUNICATION_SEND_MESSAGE_DEFINITION: dict[str, Any] = {
    "name": "communication.send_message",
    "description": "Send a message to another agent or channel.",
    "input_schema": {
        "type": "object",
        "properties": {
            "recipient_id": {"type": "string", "description": "Recipient agent ID (for direct messages)"},
            "content": {"type": "string", "description": "Message content"},
            "message_type": {"type": "string", "description": "direct, channel, broadcast, system, or human (default: direct)"},
            "channel_id": {"type": "string", "description": "Channel ID (for channel messages)"},
            "conversation_id": {"type": "string", "description": "Conversation ID (auto-generated if not provided)"},
            "task_id": {"type": "string", "description": "Associated task ID (optional)"},
            "parent_message_id": {"type": "string", "description": "Parent message ID for threading (optional)"},
        },
        "required": ["content"],
    },
}

COMMUNICATION_RECEIVE_MESSAGES_DEFINITION: dict[str, Any] = {
    "name": "communication.receive_messages",
    "description": "Retrieve pending messages for the invoking agent.",
    "input_schema": {
        "type": "object",
        "properties": {
            "conversation_id": {"type": "string", "description": "Filter by conversation ID (optional)"},
            "channel_id": {"type": "string", "description": "Filter by channel ID (optional)"},
            "limit": {"type": "integer", "description": "Maximum messages to return (default 50)"},
            "offset": {"type": "integer", "description": "Offset for pagination (default 0)"},
        },
    },
}

COMMUNICATION_GET_CONVERSATION_DEFINITION: dict[str, Any] = {
    "name": "communication.get_conversation",
    "description": "Retrieve conversation history.",
    "input_schema": {
        "type": "object",
        "properties": {
            "conversation_id": {"type": "string", "description": "Conversation ID to retrieve"},
            "limit": {"type": "integer", "description": "Maximum messages to return (default 100)"},
            "offset": {"type": "integer", "description": "Offset for pagination (default 0)"},
        },
        "required": ["conversation_id"],
    },
}

COMMUNICATION_LIST_CHANNELS_DEFINITION: dict[str, Any] = {
    "name": "communication.list_channels",
    "description": "Discover accessible channels.",
    "input_schema": {
        "type": "object",
        "properties": {},
    },
}

COMMUNICATION_CREATE_CHANNEL_DEFINITION: dict[str, Any] = {
    "name": "communication.create_channel",
    "description": "Create a permitted group or task channel.",
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Channel name"},
            "channel_type": {"type": "string", "description": "direct, task, group, or broadcast (default: group)"},
            "associated_task_id": {"type": "string", "description": "Associated task ID (optional)"},
            "initial_members": {"type": "array", "items": {"type": "string"}, "description": "Initial member agent IDs"},
        },
        "required": ["name"],
    },
}

COMMUNICATION_JOIN_CHANNEL_DEFINITION: dict[str, Any] = {
    "name": "communication.join_channel",
    "description": "Join an authorized channel.",
    "input_schema": {
        "type": "object",
        "properties": {
            "channel_id": {"type": "string", "description": "Channel ID to join"},
        },
        "required": ["channel_id"],
    },
}

COMMUNICATION_BROADCAST_DEFINITION: dict[str, Any] = {
    "name": "communication.broadcast",
    "description": "Send an authorized broadcast message (orchestrator only).",
    "input_schema": {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "Broadcast message content"},
            "task_id": {"type": "string", "description": "Associated task ID (optional)"},
        },
        "required": ["content"],
    },
}

COMMUNICATION_GET_AGENT_STATUS_DEFINITION: dict[str, Any] = {
    "name": "communication.get_agent_status",
    "description": "Retrieve permitted agent presence information.",
    "input_schema": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "description": "Agent ID to check"},
        },
        "required": ["agent_id"],
    },
}

COMMUNICATION_TOOLS: list[dict[str, Any]] = [
    COMMUNICATION_SEND_MESSAGE_DEFINITION,
    COMMUNICATION_RECEIVE_MESSAGES_DEFINITION,
    COMMUNICATION_GET_CONVERSATION_DEFINITION,
    COMMUNICATION_LIST_CHANNELS_DEFINITION,
    COMMUNICATION_CREATE_CHANNEL_DEFINITION,
    COMMUNICATION_JOIN_CHANNEL_DEFINITION,
    COMMUNICATION_BROADCAST_DEFINITION,
    COMMUNICATION_GET_AGENT_STATUS_DEFINITION,
]


def get_communication_tool_manifest() -> CapabilityManifest:
    """Return the communication tools capability manifest."""
    return CapabilityManifest(
        module_id="arrc-communication",
        version="1.0.0",
        description="ARRC communication tools (messaging, channels, broadcast)",
        capabilities=["send_message", "receive_messages", "get_conversation",
                      "list_channels", "create_channel", "join_channel",
                      "broadcast", "get_agent_status"],
        permissions=["communication:send", "communication:receive",
                     "communication:broadcast", "communication:manage_channels"],
        tool_definitions=COMMUNICATION_TOOLS,
    )


# ------------------------------------------------------------------
# Communication tool handlers
# ------------------------------------------------------------------

_communication_service: CommunicationService | None = None


def _set_communication_service(service: CommunicationService) -> None:
    """Set the module-level communication service for handlers."""
    global _communication_service
    _communication_service = service


async def _comm_handler(
    tool_name: str,
    params: dict[str, Any],
    agent_id: str,
    agent_role: str,
) -> dict[str, Any]:
    """Route a communication tool call to the CommunicationService."""
    if _communication_service is None:
        return {"error": {"code": "not_found", "message": "Communication service not initialized"}}

    try:
        if tool_name == "communication.send_message":
            return await _communication_service.send_message(
                sender_id=agent_id,
                sender_role=agent_role,
                recipient_id=params.get("recipient_id"),
                content=params.get("content", ""),
                message_type=params.get("message_type", "direct"),
                channel_id=params.get("channel_id"),
                conversation_id=params.get("conversation_id"),
                task_id=params.get("task_id"),
                parent_message_id=params.get("parent_message_id"),
                metadata=params.get("metadata"),
            )
        elif tool_name == "communication.receive_messages":
            return await _communication_service.receive_messages(
                agent_id=agent_id,
                agent_role=agent_role,
                conversation_id=params.get("conversation_id"),
                channel_id=params.get("channel_id"),
                limit=int(params.get("limit", 50)),
                offset=int(params.get("offset", 0)),
            )
        elif tool_name == "communication.get_conversation":
            return await _communication_service.get_conversation(
                conversation_id=params.get("conversation_id", ""),
                agent_id=agent_id,
                agent_role=agent_role,
                limit=int(params.get("limit", 100)),
                offset=int(params.get("offset", 0)),
            )
        elif tool_name == "communication.list_channels":
            return await _communication_service.list_channels(
                agent_id=agent_id,
                agent_role=agent_role,
            )
        elif tool_name == "communication.create_channel":
            return await _communication_service.create_channel(
                name=params.get("name", ""),
                channel_type=params.get("channel_type", "group"),
                associated_task_id=params.get("associated_task_id"),
                created_by=agent_id,
                created_by_role=agent_role,
                initial_members=params.get("initial_members"),
                metadata=params.get("metadata"),
            )
        elif tool_name == "communication.join_channel":
            return await _communication_service.join_channel(
                channel_id=params.get("channel_id", ""),
                agent_id=agent_id,
                agent_role=agent_role,
            )
        elif tool_name == "communication.broadcast":
            return await _communication_service.broadcast(
                sender_id=agent_id,
                sender_role=agent_role,
                content=params.get("content", ""),
                task_id=params.get("task_id"),
                metadata=params.get("metadata"),
            )
        elif tool_name == "communication.get_agent_status":
            return await _communication_service.get_agent_status(
                agent_id=params.get("agent_id", ""),
                requesting_role=agent_role,
            )
        else:
            return {"error": {"code": "not_found", "message": f"Unknown communication tool: {tool_name}"}}
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


# ------------------------------------------------------------------
# Observability tool handlers (read-only)
# ------------------------------------------------------------------

async def _obs_get_task_history(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve ordered lifecycle event history for a task."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    task_id = params.get("task_id", "")
    if not task_id:
        return {"error": {"code": "invalid_arguments", "message": "task_id is required"}}
    try:
        rows = db.fetchall(
            """SELECT event_id, event_type, category, task_id, agent_id,
                      execution_id, correlation_id, timestamp, duration_ms, metadata
               FROM observability_events
               WHERE task_id=? ORDER BY timestamp ASC""",
            (task_id,),
        )
        events = [dict(r) for r in rows]
        return {
            "success": True,
            "task_id": task_id,
            "event_count": len(events),
            "events": events,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _obs_get_metrics(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve aggregated observability metrics."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    try:
        aggregator = MetricsAggregator(db)
        return {"success": True, "metrics": aggregator.get_all_metrics()}
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _obs_get_agent_stats(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve per-agent execution statistics."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    agent_id = params.get("agent_id", "")
    if not agent_id:
        return {"error": {"code": "invalid_arguments", "message": "agent_id is required"}}
    try:
        rows = db.fetchall(
            """SELECT event_type, COUNT(*) AS cnt, MAX(timestamp) AS last_seen
               FROM observability_events
               WHERE agent_id=? GROUP BY event_type ORDER BY event_type""",
            (agent_id,),
        )
        stats = {r["event_type"]: {"count": r["cnt"], "last_seen": r["last_seen"]} for r in rows}
        total = sum(s["count"] for s in stats.values())
        return {
            "success": True,
            "agent_id": agent_id,
            "total_events": total,
            "events_by_type": stats,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _obs_get_event_types(params: dict[str, Any]) -> dict[str, Any]:
    """List distinct observability event types recorded."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    try:
        rows = db.fetchall(
            "SELECT DISTINCT event_type FROM observability_events ORDER BY event_type"
        )
        return {
            "success": True,
            "event_types": [r["event_type"] for r in rows],
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _orch_get_task_assessment(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve the stored complexity assessment for a task (M9.3)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    task_id = params.get("task_id", "")
    if not task_id:
        return {"error": {"code": "invalid_arguments", "message": "task_id is required"}}
    try:
        row = db.fetchone(
            """SELECT * FROM task_assessments WHERE task_id=?
               ORDER BY created_at DESC LIMIT 1""",
            (task_id,),
        )
        if row is None:
            return {"error": {"code": "not_found", "message": "No assessment found for task"}}
        return {"success": True, "assessment": dict(row)}
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _orch_get_orchestration_plan(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve the stored orchestration strategy decision for a task (M9.3)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    task_id = params.get("task_id", "")
    if not task_id:
        return {"error": {"code": "invalid_arguments", "message": "task_id is required"}}
    try:
        row = db.fetchone(
            """SELECT * FROM orchestration_decisions WHERE task_id=?
               ORDER BY created_at DESC LIMIT 1""",
            (task_id,),
        )
        if row is None:
            return {"error": {"code": "not_found", "message": "No orchestration plan found for task"}}
        return {"success": True, "plan": dict(row)}
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _orch_get_subtask_assignments(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve agent assignments for the subtasks of a task (M9.3)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    task_id = params.get("task_id", "")
    if not task_id:
        return {"error": {"code": "invalid_arguments", "message": "task_id is required"}}
    try:
        rows = db.fetchall(
            """SELECT * FROM subtask_assignments WHERE task_id=?
               ORDER BY execution_order, assigned_at""",
            (task_id,),
        )
        return {
            "success": True,
            "task_id": task_id,
            "assignment_count": len(rows),
            "assignments": [dict(r) for r in rows],
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


# ------------------------------------------------------------------
# M9.5: QA inspection tool handlers (read-only)
# ------------------------------------------------------------------

async def _qa_get_task_result(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve the QA result for a task run (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    run_id = params.get("run_id", "")
    if not run_id:
        return {"error": {"code": "invalid_arguments", "message": "run_id is required"}}
    try:
        row = db.fetchone("SELECT * FROM qa_runs WHERE run_id=?", (run_id,))
        if row is None:
            return {"error": {"code": "not_found", "message": "No QA run found"}}
        return {"success": True, "run": dict(row)}
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _qa_get_task_history(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve the QA run history for a task (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    task_id = params.get("task_id", "")
    if not task_id:
        return {"error": {"code": "invalid_arguments", "message": "task_id is required"}}
    try:
        rows = db.fetchall(
            """SELECT * FROM qa_runs WHERE task_id=? ORDER BY created_at DESC""",
            (task_id,),
        )
        return {
            "success": True,
            "task_id": task_id,
            "run_count": len(rows),
            "runs": [dict(r) for r in rows],
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _qa_get_checks(run_id: str, check_type: str) -> dict[str, Any]:
    """Helper to retrieve QA checks of a given type for a run."""
    db = _observability_db
    rows = db.fetchall(
        """SELECT * FROM qa_checks WHERE run_id=? AND check_type=?
           ORDER BY created_at""",
        (run_id, check_type),
    )
    return {
        "success": True,
        "run_id": run_id,
        "check_type": check_type,
        "check_count": len(rows),
        "checks": [dict(r) for r in rows],
    }


async def _qa_get_artifact_verification(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve artifact verification checks for a QA run (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    run_id = params.get("run_id", "")
    if not run_id:
        return {"error": {"code": "invalid_arguments", "message": "run_id is required"}}
    try:
        return await _qa_get_checks(run_id, "artifact")
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _qa_get_criteria_results(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve acceptance criteria results for a QA run (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    run_id = params.get("run_id", "")
    if not run_id:
        return {"error": {"code": "invalid_arguments", "message": "run_id is required"}}
    try:
        return await _qa_get_checks(run_id, "acceptance_criterion")
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _qa_get_test_results(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve test execution results for a QA run (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    run_id = params.get("run_id", "")
    if not run_id:
        return {"error": {"code": "invalid_arguments", "message": "run_id is required"}}
    try:
        return await _qa_get_checks(run_id, "test_execution")
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


async def _qa_get_summary(params: dict[str, Any]) -> dict[str, Any]:
    """Retrieve a summary of QA activity (M9.5)."""
    db = _observability_db
    if db is None:
        return {"error": {"code": "not_found", "message": "Observability database not available"}}
    try:
        rows = db.fetchall(
            """SELECT overall_status, COUNT(*) AS cnt
               FROM qa_runs GROUP BY overall_status"""
        )
        by_status = {r["overall_status"]: r["cnt"] for r in rows}
        total = db.fetchone("SELECT COUNT(*) AS cnt FROM qa_runs")["cnt"]
        return {
            "success": True,
            "total_runs": total,
            "runs_by_status": by_status,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": {"code": "execution_error", "message": str(exc)}}


QA_TOOL_HANDLERS = {
    "qa.get_task_result": _qa_get_task_result,
    "qa.get_task_history": _qa_get_task_history,
    "qa.get_artifact_verification": _qa_get_artifact_verification,
    "qa.get_criteria_results": _qa_get_criteria_results,
    "qa.get_test_results": _qa_get_test_results,
    "qa.get_summary": _qa_get_summary,
}


OBSERVABILITY_TOOL_HANDLERS = {
    "observability.get_task_history": _obs_get_task_history,
    "observability.get_metrics": _obs_get_metrics,
    "observability.get_agent_stats": _obs_get_agent_stats,
    "observability.get_event_types": _obs_get_event_types,
    "orchestration.get_task_assessment": _orch_get_task_assessment,
    "orchestration.get_orchestration_plan": _orch_get_orchestration_plan,
    "orchestration.get_subtask_assignments": _orch_get_subtask_assignments,
    **QA_TOOL_HANDLERS,
}


WORKSPACE_TOOL_HANDLERS = {
    "workspace.read_file": workspace_read_file,
    "workspace.write_file": workspace_write_file,
    "workspace.list_files": workspace_list_files,
    "workspace.search": workspace_search,
    "workspace.inspect_file": workspace_inspect_file,
}


# ------------------------------------------------------------------
# Module status enum
# ------------------------------------------------------------------

class ModuleStatus(str, enum.Enum):
    REGISTERED = "registered"
    ACTIVE = "active"
    INACTIVE = "inactive"
    FAILED = "failed"


# ------------------------------------------------------------------
# Data models
# ------------------------------------------------------------------

@dataclass
class ModuleHealth:
    """Health status for a module."""

    module_id: str
    status: str = "unknown"
    last_check: str = field(default_factory=lambda: __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat())
    error: str | None = None

    HEALTHY: ClassVar[str] = "healthy"
    UNHEALTHY: ClassVar[str] = "unhealthy"


@dataclass
class CapabilityManifest:
    """Describes a module's capabilities, tools, and permissions."""

    module_id: str
    version: str
    description: str
    capabilities: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    tool_definitions: list[dict[str, Any]] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    resource_requirements: dict[str, Any] = field(default_factory=dict)
    compatibility: dict[str, Any] = field(default_factory=dict)
    health_status: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "module_id": self.module_id,
            "version": self.version,
            "description": self.description,
            "capabilities": self.capabilities,
            "permissions": self.permissions,
            "tool_definitions": self.tool_definitions,
            "dependencies": self.dependencies,
        }


# ------------------------------------------------------------------
# Tool definitions
# ------------------------------------------------------------------

BASH_TOOL_DEFINITION: dict[str, Any] = {
    "name": "bash.execute",
    "description": "Execute a bash command within the workspace sandbox.",
    "input_schema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The command to execute"},
            "args": {"type": "array", "items": {"type": "string"}, "description": "Command arguments"},
        },
        "required": ["command"],
    },
}

WORKSPACE_WRITE_FILE_DEFINITION: dict[str, Any] = {
    "name": "workspace.write_file",
    "description": "Write content to a file within the workspace.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path relative to workspace root"},
            "content": {"type": "string", "description": "File content to write"},
        },
        "required": ["path", "content"],
    },
}

WORKSPACE_READ_FILE_DEFINITION: dict[str, Any] = {
    "name": "workspace.read_file",
    "description": "Read the contents of a file within the workspace.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path relative to workspace root"},
        },
        "required": ["path"],
    },
}

WORKSPACE_LIST_FILES_DEFINITION: dict[str, Any] = {
    "name": "workspace.list_files",
    "description": "List files and directories within a workspace path.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path relative to workspace root (default '.')"},
        },
    },
}

WORKSPACE_SEARCH_DEFINITION: dict[str, Any] = {
    "name": "workspace.search",
    "description": "Search for files matching a pattern within the workspace.",
    "input_schema": {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob pattern to match filenames"},
            "path": {"type": "string", "description": "Path relative to workspace root (default '.')"},
        },
        "required": ["pattern"],
    },
}

WORKSPACE_INSPECT_FILE_DEFINITION: dict[str, Any] = {
    "name": "workspace.inspect_file",
    "description": "Get metadata about a file within the workspace.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path relative to workspace root"},
        },
        "required": ["path"],
    },
}

WORKSPACE_TOOLS: list[dict[str, Any]] = [
    BASH_TOOL_DEFINITION,
    WORKSPACE_WRITE_FILE_DEFINITION,
    WORKSPACE_READ_FILE_DEFINITION,
    WORKSPACE_LIST_FILES_DEFINITION,
    WORKSPACE_SEARCH_DEFINITION,
    WORKSPACE_INSPECT_FILE_DEFINITION,
]


def get_workspace_tool_manifest() -> CapabilityManifest:
    """Return the workspace tools capability manifest."""
    return CapabilityManifest(
        module_id="arrc-workspace",
        version="1.0.0",
        description="ARRC workspace tools (file system + bash execution)",
        capabilities=["file_read", "file_write", "file_list", "file_search", "file_inspect", "bash_exec"],
        permissions=["bash:run", "file:read", "file:write"],
        tool_definitions=WORKSPACE_TOOLS,
    )


# ------------------------------------------------------------------
# ModularMCP server
# ------------------------------------------------------------------

class ModularMCP:
    """Dynamic module registry for MCP-style tool execution.

    Modules are registered with a CapabilityManifest, activated, and
    tools are invoked through them with server-side permission enforcement.
    """

    def __init__(
        self,
        db: Database | None = None,
        resource_governor=None,
    ) -> None:
        self.db = db
        self._modules: dict[str, CapabilityManifest] = {}
        self._module_status: dict[str, ModuleStatus] = {}
        self._executors: dict[tuple[str, str], Any] = {}
        self._health: dict[str, ModuleHealth] = {}
        self._permission_service = get_permission_service()
        self._resource_governor = resource_governor

    # ------------------------------------------------------------------
    # Module lifecycle
    # ------------------------------------------------------------------

    async def register_module(self, manifest: CapabilityManifest) -> bool:
        """Register a capability manifest. Returns True on success."""
        # Duplicate registration fails
        if manifest.module_id in self._modules:
            return False
        # Dependency validation: all dependencies must be registered
        for dep in manifest.dependencies:
            if dep not in self._modules:
                return False
        try:
            self._modules[manifest.module_id] = manifest
            self._module_status[manifest.module_id] = ModuleStatus.REGISTERED
            self._health[manifest.module_id] = ModuleHealth(
                module_id=manifest.module_id,
                status="registered",
            )
            # Persist to SQLite if available
            if self.db is not None:
                self.db.execute(
                    """INSERT OR REPLACE INTO capability_registry
                       (module_id, version, description, capabilities, tool_definitions,
                        permissions, dependencies, resource_requirements, compatibility,
                        health_status, registered_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))""",
                    (
                        manifest.module_id,
                        manifest.version,
                        manifest.description,
                        json.dumps(manifest.capabilities),
                        json.dumps(manifest.tool_definitions),
                        json.dumps(manifest.permissions),
                        json.dumps(manifest.dependencies),
                        json.dumps(manifest.resource_requirements),
                        json.dumps(manifest.compatibility),
                        "registered",
                    ),
                )
                self.db.commit()
            logger.info(
                "Module registered",
                extra={"component": "modular_mcp", "module_id": manifest.module_id},
            )
            return True
        except Exception as exc:  # pragma: no cover - defensive
            logger.error(
                "Module registration failed",
                extra={"component": "modular_mcp", "module_id": manifest.module_id, "error": str(exc)},
            )
            return False

    async def activate_module(self, module_id: str) -> bool:
        """Activate a registered module."""
        if module_id not in self._modules:
            return False
        self._module_status[module_id] = ModuleStatus.ACTIVE
        # Update manifest health status
        manifest = self._modules[module_id]
        manifest.health_status = ModuleHealth.HEALTHY
        self._health[module_id] = ModuleHealth(
            module_id=module_id,
            status="active",
            last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        )
        # Persist to SQLite
        if self.db is not None:
            self.db.execute(
                """UPDATE capability_registry SET health_status='healthy', updated_at=datetime('now')
                   WHERE module_id=?""",
                (module_id,),
            )
            self.db.commit()
        logger.info(
            "Module activated",
            extra={"component": "modular_mcp", "module_id": module_id},
        )
        return True

    async def deactivate_module(self, module_id: str) -> bool:
        """Deactivate a module. Returns False if already inactive."""
        if module_id not in self._modules:
            return False
        if self._module_status.get(module_id) == ModuleStatus.INACTIVE:
            return False
        self._module_status[module_id] = ModuleStatus.INACTIVE
        manifest = self._modules[module_id]
        manifest.health_status = ModuleHealth.UNHEALTHY
        return True

    async def remove_module(self, module_id: str) -> bool:
        """Remove a module. Cannot remove an active module."""
        if module_id not in self._modules:
            return False
        if self._module_status.get(module_id) == ModuleStatus.ACTIVE:
            return False
        self._modules.pop(module_id, None)
        self._module_status.pop(module_id, None)
        self._health.pop(module_id, None)
        # Remove executors for this module
        to_remove = [k for k in self._executors if k[0] == module_id]
        for k in to_remove:
            del self._executors[k]
        return True

    # ------------------------------------------------------------------
    # Executor wiring
    # ------------------------------------------------------------------

    def set_executor(
        self,
        module_id: str,
        tool_name: str,
        executor: Any,
    ) -> None:
        """Wire an executor callable to a module tool."""
        self._executors[(module_id, tool_name)] = executor
        logger.debug(
            "Executor wired",
            extra={"component": "modular_mcp", "module_id": module_id, "tool_name": tool_name},
        )

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    async def discover(self) -> list[CapabilityManifest]:
        """Return discovered modules with their tool definitions."""
        return list(self._modules.values())

    async def get_module(self, module_id: str) -> CapabilityManifest | None:
        """Get a module's manifest by ID."""
        return self._modules.get(module_id)

    async def get_module_status(self, module_id: str) -> ModuleStatus | None:
        """Get a module's status."""
        return self._module_status.get(module_id)

    async def get_health(self, module_id: str) -> ModuleHealth | None:
        """Get a module's health."""
        return self._health.get(module_id)

    async def get_health_status(self) -> dict[str, str]:
        """Get health status for all modules."""
        result = {}
        for module_id in self._modules:
            status = self._module_status.get(module_id)
            if status == ModuleStatus.ACTIVE:
                result[module_id] = "healthy"
            else:
                result[module_id] = "unhealthy"
        return result

    # ------------------------------------------------------------------
    # Tool invocation (server-side permission enforcement)
    # ------------------------------------------------------------------

    async def invoke_tool(
        self,
        module_id: str,
        tool_name: str,
        params: dict[str, Any],
        agent_id: str,
        agent_role: str,
    ) -> dict[str, Any]:
        """Invoke a tool on a registered module.

        Server-side authorization: checks the agent's role against the
        trusted permission service. Caller-supplied permissions are
        never trusted.
        """
        # Check module exists and is active
        if module_id not in self._modules:
            return {"error": {"code": "not_found", "message": f"Module {module_id} not found"}}
        if self._module_status.get(module_id) != ModuleStatus.ACTIVE:
            return {"error": {"code": "inactive", "message": f"Module {module_id} is not active"}}

        # Check tool exists in module
        manifest = self._modules[module_id]
        tool_names = [t.get("name") for t in manifest.tool_definitions]
        if tool_name not in tool_names:
            return {"error": {"code": "not_found", "message": f"Tool {tool_name} not found in module {module_id}"}}

        # Server-side permission enforcement
        if not self._permission_service.is_tool_allowed(agent_role, tool_name):
            return {"error": {"code": "unauthorized", "message": f"Role {agent_role} not authorized for {tool_name}"}}

        # Validate JSON schema for required args
        tool_def = next((t for t in manifest.tool_definitions if t.get("name") == tool_name), None)
        if tool_def is not None:
            schema = tool_def.get("input_schema", {})
            required = schema.get("required", [])
            for req in required:
                if req not in params:
                    return {
                        "error": {
                            "code": "invalid_arguments",
                            "message": f"Missing required parameter: {req}",
                        }
                    }

        # Inject workspace root and agent identity into params for handlers
        params_with_root = dict(params)
        if "_workspace_root" not in params_with_root:
            params_with_root["_workspace_root"] = (
                _DEFAULT_WORKSPACE_ROOT
            )
        params_with_root["_agent_id"] = agent_id
        params_with_root["_agent_role"] = agent_role

        # Route communication module tools to the communication handler
        if module_id == "arrc-communication":
            return await _comm_handler(tool_name, params_with_root, agent_id, agent_role)

        # Resource governance: reserve tool execution capacity
        # reserve_tool_execution() internally calls admit(), so we call it once.
        tool_reserved = False
        if self._resource_governor is not None:
            tool_reserved = await self._resource_governor.reserve_tool_execution(
                task_id=None, owner_id=agent_id,
            )
            if not tool_reserved:
                adm = await self._resource_governor.admit(
                    "tool_execution", agent_id, requested_capacity=1.0
                )
                return {
                    "error": {
                        "code": "resource_limit",
                        "message": f"Tool execution rejected: {adm.reason or 'concurrency limit reached'}",
                    }
                }

        # Execute via wired executor or built-in handler
        executor_key = (module_id, tool_name)
        executor = self._executors.get(executor_key)

        try:
            if executor is not None:
                try:
                    if asyncio.iscoroutinefunction(executor):
                        result = await executor(params_with_root)
                    elif hasattr(executor, "execute"):
                        # BashExecutor-style: execute(**params), then convert result
                        execute_params = {
                            k: v
                            for k, v in params_with_root.items()
                            if k
                            in ("command", "args", "cwd", "env", "timeout", "async_mode")
                        }
                        result = await executor.execute(**execute_params)
                        result = _bash_result_to_dict(result)
                    else:
                        result = executor(params_with_root)
                except Exception as exc:  # pragma: no cover - defensive
                    return {"error": {"code": "execution_error", "message": str(exc)}}
            else:
                # Fall back to built-in handler
                handler = WORKSPACE_TOOL_HANDLERS.get(tool_name)
                if handler is not None:
                    try:
                        if asyncio.iscoroutinefunction(handler):
                            result = await handler(params_with_root)
                        else:
                            result = handler(params_with_root)
                    except Exception as exc:  # pragma: no cover - defensive
                        return {"error": {"code": "execution_error", "message": str(exc)}}
                elif tool_def is not None:
                    # No executor or built-in handler — return tool definition
                    # so authorized callers can discover the tool's schema
                    return {"success": True, "tool_definition": tool_def}
                else:
                    return {"error": {"code": "not_found", "message": f"No executor for {tool_name}"}}
        finally:
            if tool_reserved and self._resource_governor is not None:
                await self._resource_governor.release_tool_execution(owner_id=agent_id)

        return result

    async def health_check(self, module_id: str) -> str:
        """Check module health. Returns a status string."""
        health = self._health.get(module_id)
        if health is None:
            return "unknown"
        status = self._module_status.get(module_id)
        if status == ModuleStatus.ACTIVE:
            return "healthy"
        return health.status


def _bash_result_to_dict(result) -> dict[str, Any]:
    """Convert a BashExecutor ExecutionResult to a dict."""
    return {
        "success": result.status == "success",
        "status": result.status,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "exit_code": result.exit_code,
        "output": result.stdout,
        "error": result.stderr if result.status != "success" else None,
    }


# Backward-compatible alias
BashToolDefinition = BASH_TOOL_DEFINITION


# ------------------------------------------------------------------
# NG3 (Intent Engineering System + Adaptive Workflow Engine) MCP tools
# ------------------------------------------------------------------
# These expose IES/AWE functionality through the existing ModularMCP
# architecture without creating a second MCP server. Handlers use lazy
# imports to avoid import-time circular dependencies.

INTENT_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "intent.submit",
        "description": "Submit a natural-language engineering objective to IES for structured specification generation.",
        "input_schema": {
            "type": "object",
            "properties": {
                "objective": {"type": "string", "description": "The user's engineering objective"},
                "project_id": {"type": "string", "description": "Optional project ID for context"},
                "mode": {"type": "string", "description": "Interaction mode: direct, guided, or expert"},
            },
            "required": ["objective"],
        },
    },
    {
        "name": "intent.inspect_specification",
        "description": "Inspect an IES engineering specification by ID.",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
            },
            "required": ["specification_id"],
        },
    },
    {
        "name": "intent.refine_specification",
        "description": "Refine an IES specification with user-provided updates (Expert mode).",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
                "updates": {"type": "object", "description": "Fields to update"},
            },
            "required": ["specification_id", "updates"],
        },
    },
    {
        "name": "intent.validate_specification",
        "description": "Validate an IES specification and assess readiness for workflow planning.",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
            },
            "required": ["specification_id"],
        },
    },
    {
        "name": "intent.get_clarification_questions",
        "description": "Get clarification questions for a specification (Guided mode).",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
            },
            "required": ["specification_id"],
        },
    },
]

AWE_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "work.classify",
        "description": "Classify an engineering objective into a work category with attributes.",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
            },
            "required": ["specification_id"],
        },
    },
    {
        "name": "work.construct_workflow",
        "description": "Construct a workflow graph from a specification and classification.",
        "input_schema": {
            "type": "object",
            "properties": {
                "specification_id": {"type": "string", "description": "The specification ID"},
                "classification_id": {"type": "string", "description": "Optional classification ID"},
            },
            "required": ["specification_id"],
        },
    },
    {
        "name": "work.inspect_workflow",
        "description": "Inspect an AWE workflow graph by ID.",
        "input_schema": {
            "type": "object",
            "properties": {
                "workflow_id": {"type": "string", "description": "The workflow ID"},
            },
            "required": ["workflow_id"],
        },
    },
    {
        "name": "work.validate_workflow",
        "description": "Validate an AWE workflow graph structure and execution constraints.",
        "input_schema": {
            "type": "object",
            "properties": {
                "workflow_id": {"type": "string", "description": "The workflow ID"},
            },
            "required": ["workflow_id"],
        },
    },
    {
        "name": "work.request_workflow_adaptation",
        "description": "Request an evidence-driven adaptation to a workflow.",
        "input_schema": {
            "type": "object",
            "properties": {
                "workflow_id": {"type": "string", "description": "The workflow ID"},
                "reason": {"type": "string", "description": "Reason for adaptation"},
                "trigger": {"type": "string", "description": "Triggering event"},
            },
            "required": ["workflow_id", "reason", "trigger"],
        },
    },
]


def _intent_submit_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle intent.submit via lazy import of the IntentEngine."""
    from arrc.engineering.identifiers import ProjectID
    from arrc.intent.engine import IntentEngine
    from arrc.intent.modes import InteractionMode

    objective = params.get("objective", "")
    project_id = params.get("project_id")
    mode_str = params.get("mode", "guided")
    try:
        mode = InteractionMode(mode_str)
    except ValueError:
        mode = InteractionMode.GUIDED

    engine = IntentEngine()
    result = engine.process_objective(
        objective=objective,
        mode=mode,
        project_id=ProjectID(project_id) if project_id else None,
    )
    return {
        "success": True,
        "specification_id": result.specification_id,
        "mode": result.mode,
        "clarification_needed": result.clarification_needed,
        "clarification_questions": result.clarification_questions,
        "auto_approved": result.auto_approved,
        "assumptions_exposed": result.assumptions_exposed,
        "warnings": result.warnings,
    }


def _intent_inspect_specification_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle intent.inspect_specification."""
    from arrc.intent.engine import IntentEngine

    spec_id = params.get("specification_id", "")
    engine = IntentEngine()
    spec = engine.get_specification(spec_id)
    if spec is None:
        return {"error": {"code": "not_found", "message": f"Specification {spec_id} not found"}}
    return {"success": True, "specification": spec.to_dict()}


def _intent_refine_specification_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle intent.refine_specification."""
    from arrc.intent.engine import IntentEngine

    spec_id = params.get("specification_id", "")
    updates = params.get("updates", {})
    engine = IntentEngine()
    spec = engine.refine_specification(spec_id, updates)
    if spec is None:
        return {"error": {"code": "not_found", "message": f"Specification {spec_id} not found"}}
    return {"success": True, "specification": spec.to_dict()}


def _intent_validate_specification_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle intent.validate_specification."""
    from arrc.intent.engine import IntentEngine

    spec_id = params.get("specification_id", "")
    engine = IntentEngine()
    readiness = engine.assess_readiness(spec_id)
    return {"success": True, "readiness": readiness}


def _intent_get_clarification_questions_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle intent.get_clarification_questions."""
    from arrc.intent.engine import IntentEngine

    spec_id = params.get("specification_id", "")
    engine = IntentEngine()
    spec = engine.get_specification(spec_id)
    if spec is None:
        return {"error": {"code": "not_found", "message": f"Specification {spec_id} not found"}}
    return {
        "success": True,
        "specification_id": spec_id,
        "clarification_questions": [u.question for u in spec.unresolved_questions],
        "unresolved_count": len(spec.unresolved_questions),
    }


def _work_classify_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle work.classify via lazy import of the WorkClassifier."""
    from arrc.awe.classification import WorkClassifier

    spec_id = params.get("specification_id", "")
    engine = IntentEngine()
    spec = engine.get_specification(spec_id)
    if spec is None:
        return {"error": {"code": "not_found", "message": f"Specification {spec_id} not found"}}

    classifier = WorkClassifier()
    classification = classifier.classify(spec)
    return {
        "success": True,
        "classification_id": classification.classification_id,
        "category": classification.category.value,
        "complexity": classification.complexity.value,
        "scope": classification.scope.value,
        "uncertainty": classification.uncertainty.value,
        "technical_risk": classification.technical_risk,
        "security_sensitivity": classification.security_sensitivity,
        "verification_requirement": classification.verification_requirement.value,
        "estimated_resource_demand": classification.estimated_resource_demand,
        "confidence": classification.confidence,
        "reasoning": classification.reasoning,
    }


def _work_construct_workflow_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle work.construct_workflow via lazy import of the WorkflowPlanner."""
    from arrc.awe.planner import WorkflowPlanner
    from arrc.intent.engine import IntentEngine

    spec_id = params.get("specification_id", "")
    classification_id = params.get("classification_id")

    engine = IntentEngine()
    spec = engine.get_specification(spec_id)
    if spec is None:
        return {"error": {"code": "not_found", "message": f"Specification {spec_id} not found"}}

    planner = WorkflowPlanner()
    graph = planner.plan_workflow(specification=spec)
    return {
        "success": True,
        "workflow_id": graph.workflow_id,
        "version": graph.version,
        "status": graph.status.value,
        "node_count": graph.node_count(),
        "nodes": {nid: n.to_dict() for nid, n in graph.nodes.items()},
        "node_dependencies": graph.node_dependencies,
        "risk_classification": graph.risk_classification,
        "estimated_resource_demand": graph.estimated_resource_demand,
        "expected_artifacts": graph.expected_artifacts,
    }


def _work_inspect_workflow_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle work.inspect_workflow."""
    from arrc.awe.planner import WorkflowPlanner

    workflow_id = params.get("workflow_id", "")
    planner = WorkflowPlanner()
    graph = planner.get_workflow(workflow_id)
    if graph is None:
        return {"error": {"code": "not_found", "message": f"Workflow {workflow_id} not found"}}
    return {
        "success": True,
        "workflow": graph.to_dict(),
    }


def _work_validate_workflow_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle work.validate_workflow."""
    from arrc.awe.planner import WorkflowPlanner

    workflow_id = params.get("workflow_id", "")
    planner = WorkflowPlanner()
    graph = planner.get_workflow(workflow_id)
    if graph is None:
        return {"error": {"code": "not_found", "message": f"Workflow {workflow_id} not found"}}
    errors = graph.validate()
    return {
        "success": True,
        "workflow_id": workflow_id,
        "valid": len(errors) == 0,
        "errors": errors,
        "node_count": graph.node_count(),
        "status": graph.status.value,
    }


def _work_request_workflow_adaptation_handler(params: dict[str, Any]) -> dict[str, Any]:
    """Handle work.request_workflow_adaptation."""
    from arrc.awe.planner import WorkflowPlanner

    workflow_id = params.get("workflow_id", "")
    reason = params.get("reason", "")
    trigger = params.get("trigger", "")

    planner = WorkflowPlanner()
    try:
        planner.adapt_workflow(
            workflow_id=workflow_id,
            reason=reason,
            trigger=trigger,
            affected_nodes=[],
            previous_transitions={},
            new_transitions={},
        )
        graph = planner.get_workflow(workflow_id)
        return {
            "success": True,
            "workflow_id": workflow_id,
            "status": graph.status.value if graph else "unknown",
            "adaptation_history": graph.adaptation_history if graph else [],
        }
    except ValueError as exc:
        return {"error": {"code": "adaptation_error", "message": str(exc)}}


# Map of tool name -> handler function
NG3_TOOL_HANDLERS: dict[str, Any] = {
    "intent.submit": _intent_submit_handler,
    "intent.inspect_specification": _intent_inspect_specification_handler,
    "intent.refine_specification": _intent_refine_specification_handler,
    "intent.validate_specification": _intent_validate_specification_handler,
    "intent.get_clarification_questions": _intent_get_clarification_questions_handler,
    "work.classify": _work_classify_handler,
    "work.construct_workflow": _work_construct_workflow_handler,
    "work.inspect_workflow": _work_inspect_workflow_handler,
    "work.validate_workflow": _work_validate_workflow_handler,
    "work.request_workflow_adaptation": _work_request_workflow_adaptation_handler,
}


def register_ng3_modules(mcp: "ModularMCP") -> None:
    """Register IES and AWE modules with an existing ModularMCP instance.

    Called at module load (best-effort) so Kilo can discover ARRC's NG3
    capabilities through the existing MCP interface.
    """
    try:
        intent_manifest = CapabilityManifest(
            module_id="arrc-intent",
            version="1.0.0",
            description="ARRC Intent Engineering System (IES) - objective interpretation",
            capabilities=["intent.submit", "intent.inspect_specification",
                          "intent.refine_specification",
                          "intent.validate_specification",
                          "intent.get_clarification_questions"],
            permissions=["intent:read", "intent:write"],
            tool_definitions=INTENT_TOOL_DEFINITIONS,
        )
        awe_manifest = CapabilityManifest(
            module_id="arrc-awe",
            version="1.0.0",
            description="ARRC Adaptive Workflow Engine (AWE) - workflow planning",
            capabilities=["work.classify", "work.construct_workflow",
                          "work.inspect_workflow", "work.validate_workflow",
                          "work.request_workflow_adaptation"],
            permissions=["work:read", "work:write"],
            tool_definitions=AWE_TOOL_DEFINITIONS,
        )
        mcp.register_module(intent_manifest)
        mcp.register_module(awe_manifest)
        # Register handlers
        for name, handler in NG3_TOOL_HANDLERS.items():
            mcp._executors[("arrc-intent" if name.startswith("intent") else "arrc-awe", name)] = handler
        mcp._module_status["arrc-intent"] = ModuleStatus.ACTIVE
        mcp._module_status["arrc-awe"] = ModuleStatus.ACTIVE
    except Exception:  # pragma: no cover - best-effort registration
        pass


# ---------------------------------------------------------------------------
# NG4 Prompt 1 — M-Ma'ed Collective Engineering MCP tools
# ---------------------------------------------------------------------------

COLLECTIVE_TOOL_DEFINITIONS = {
    "collective.inspect_session": {
        "name": "collective.inspect_session",
        "description": "Inspect a collective engineering session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID to inspect"},
            },
            "required": ["session_id"],
        },
    },
    "collective.get_team_progress": {
        "name": "collective.get_team_progress",
        "description": "Get team progress for a collective session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
            },
            "required": ["session_id"],
        },
    },
    "collective.get_task_ownership": {
        "name": "collective.get_task_ownership",
        "description": "Get task ownership details for a session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
                "task_id": {"type": "string", "description": "Optional task ID"},
            },
            "required": ["session_id"],
        },
    },
    "collective.get_agent_messages": {
        "name": "collective.get_agent_messages",
        "description": "Get messages for an agent in a session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
                "agent_id": {"type": "string", "description": "Agent ID"},
                "limit": {"type": "integer", "description": "Max messages", "default": 50},
            },
            "required": ["session_id", "agent_id"],
        },
    },
    "collective.submit_collective_update": {
        "name": "collective.submit_collective_update",
        "description": "Submit a context update to a collective session.",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
                "key": {"type": "string", "description": "Context key"},
                "value": {"type": "string", "description": "Context value (JSON string)"},
                "access_level": {"type": "string", "description": "Access level", "default": "task_specific"},
                "contributing_agent": {"type": "string", "description": "Contributing agent ID"},
            },
            "required": ["session_id", "key", "value", "contributing_agent"],
        },
    },
    "collective.propose_collective_decision": {
        "name": "collective.propose_collective_decision",
        "description": "Propose a collective technical decision.",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
                "subject": {"type": "string", "description": "Decision subject"},
                "proposal": {"type": "string", "description": "Proposal text"},
                "proposing_agent": {"type": "string", "description": "Proposing agent ID"},
            },
            "required": ["session_id", "subject", "proposal", "proposing_agent"],
        },
    },
    "collective.inspect_coordination_issues": {
        "name": "collective.inspect_coordination_issues",
        "description": "Inspect coordination issues for a session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
            },
            "required": ["session_id"],
        },
    },
}

# Module-level store (lazy initialization)
_collective_store = None


def _get_collective_store():
    global _collective_store
    if _collective_store is None:
        import tempfile
        import os
        from arrc.persistence.database import Database
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        db = Database(tmp.name)
        db.connect()
        db.migrate()
        from arrc.mmaed.store import MMStore
        store = MMStore(db)
        store.migrate()
        _collective_store = store
    return _collective_store


def _collective_inspect_session_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    store = _get_collective_store()
    data = store.get_session(session_id)
    if data is None:
        return {"error": f"Session {session_id} not found"}
    return {"session": data}


def _collective_get_team_progress_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    store = _get_collective_store()
    from arrc.mmaed.ownership import TaskOwnership
    ownership = TaskOwnership()
    # Load from store if available
    # For now, return empty progress (data loaded via integration adapter)
    return {"session_id": session_id, "progress": {}, "note": "progress computed via MMOrchestratorAdapter"}


def _collective_get_task_ownership_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    task_id = params.get("task_id")
    store = _get_collective_store()
    return {"session_id": session_id, "task_id": task_id, "ownership": {}, "note": "ownership tracked via MMOrchestratorAdapter"}


def _collective_get_agent_messages_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    agent_id = params.get("agent_id")
    limit = params.get("limit", 50)
    store = _get_collective_store()
    messages = store.get_messages(session_id, limit=limit)
    return {"session_id": session_id, "agent_id": agent_id, "messages": messages}


def _collective_submit_collective_update_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    key = params.get("key")
    value = params.get("value")
    access_level = params.get("access_level", "task_specific")
    contributing_agent = params.get("contributing_agent")
    store = _get_collective_store()
    store.save_context_entry(
        session_id=session_id,
        entry_key=key,
        entry_value=value,
        access_level=access_level,
        contributing_agent=contributing_agent,
    )
    return {"status": "updated", "session_id": session_id, "key": key}


def _collective_propose_collective_decision_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    subject = params.get("subject")
    proposal = params.get("proposal")
    proposing_agent = params.get("proposing_agent")
    store = _get_collective_store()
    from arrc.mmaed.decision import DecisionRecord
    from arrc.engineering.identifiers import SessionID, AgentID
    decision_id = f"dec-{hashlib.sha256(session_id.encode()).hexdigest()[:8]}"
    decision = DecisionRecord(
        decision_id=decision_id,
        session_id=SessionID(session_id),
        subject=subject,
        proposal=proposal,
    )
    decision.add_contributor(AgentID(proposing_agent))
    store.save_decision(decision.to_dict())
    return {"status": "proposed", "decision_id": decision_id, "session_id": session_id}


def _collective_inspect_coordination_issues_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    store = _get_collective_store()
    signals = store.get_coordination_signals(session_id)
    return {"session_id": session_id, "signals": signals}


COLLECTIVE_TOOL_HANDLERS = {
    "collective.inspect_session": _collective_inspect_session_handler,
    "collective.get_team_progress": _collective_get_team_progress_handler,
    "collective.get_task_ownership": _collective_get_task_ownership_handler,
    "collective.get_agent_messages": _collective_get_agent_messages_handler,
    "collective.submit_collective_update": _collective_submit_collective_update_handler,
    "collective.propose_collective_decision": _collective_propose_collective_decision_handler,
    "collective.inspect_coordination_issues": _collective_inspect_coordination_issues_handler,
}


def register_ng4_modules(mcp: "ModularMCP") -> None:
    """Register M-Ma'ed Collective Engineering modules with an existing
    ModularMCP instance.

    Called at application startup (best-effort) so Kilo can discover
    ARRC's NG4 M-Ma'ed capabilities through the existing MCP interface.
    """
    try:
        collective_manifest = CapabilityManifest(
            module_id="arrc-collective",
            version="1.0.0",
            description="ARRC M-Ma'ed Collective Engineering System - agent coordination",
            capabilities=list(COLLECTIVE_TOOL_DEFINITIONS.keys()),
            permissions=["collective:read", "collective:write"],
            tool_definitions=COLLECTIVE_TOOL_DEFINITIONS,
        )
        mcp.register_module(collective_manifest)
        for name, handler in COLLECTIVE_TOOL_HANDLERS.items():
            mcp._executors[("arrc-collective", name)] = handler
        mcp._module_status["arrc-collective"] = ModuleStatus.ACTIVE
    except Exception:  # pragma: no cover - best-effort registration
        pass


# ---------------------------------------------------------------------------
# NG4 Prompt 2 — EWIS Engineering Workspace & Integration MCP tools
# ---------------------------------------------------------------------------

EWIS_TOOL_DEFINITIONS = {
    "ewis.inspect_workspace": {
        "name": "ewis.inspect_workspace",
        "description": "Inspect an EWIS workspace (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string", "description": "Workspace ID to inspect"},
            },
            "required": ["workspace_id"],
        },
    },
    "ewis.get_workspace_ownership": {
        "name": "ewis.get_workspace_ownership",
        "description": "Get resource ownership details for a workspace (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string", "description": "Workspace ID"},
                "resource_id": {"type": "string", "description": "Optional resource ID"},
            },
            "required": ["workspace_id"],
        },
    },
    "ewis.get_change_set": {
        "name": "ewis.get_change_set",
        "description": "Get change set details (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "change_set_id": {"type": "string", "description": "Change set ID"},
            },
            "required": ["change_set_id"],
        },
    },
    "ewis.get_conflicts": {
        "name": "ewis.get_conflicts",
        "description": "Get detected conflicts for a session (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID"},
            },
            "required": ["session_id"],
        },
    },
    "ewis.get_integration_plan": {
        "name": "ewis.get_integration_plan",
        "description": "Get integration plan details (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "Integration plan ID"},
            },
            "required": ["plan_id"],
        },
    },
    "ewis.get_rollback_status": {
        "name": "ewis.get_rollback_status",
        "description": "Get rollback record status (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "rollback_id": {"type": "string", "description": "Rollback ID"},
            },
            "required": ["rollback_id"],
        },
    },
}

# Module-level store (lazy initialization)
_ewis_store = None


def _get_ewis_store():
    global _ewis_store
    if _ewis_store is None:
        import tempfile
        from arrc.persistence.database import Database
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        db = Database(tmp.name)
        db.connect()
        db.migrate()
        from arrc.ewis.store import EWStore
        store = EWStore(db)
        store.migrate()
        _ewis_store = store
    return _ewis_store


def _ewis_inspect_workspace_handler(params: dict) -> dict:
    workspace_id = params.get("workspace_id")
    store = _get_ewis_store()
    data = store.get_workspace(workspace_id)
    if data is None:
        return {"error": f"Workspace {workspace_id} not found"}
    return {"workspace": data}


def _ewis_get_workspace_ownership_handler(params: dict) -> dict:
    workspace_id = params.get("workspace_id")
    resource_id = params.get("resource_id")
    store = _get_ewis_store()
    return {
        "workspace_id": workspace_id,
        "resource_id": resource_id,
        "ownership": {},
        "note": "ownership tracked via EWOrchestratorAdapter",
    }


def _ewis_get_change_set_handler(params: dict) -> dict:
    change_set_id = params.get("change_set_id")
    store = _get_ewis_store()
    data = store.get_change_set(change_set_id)
    if data is None:
        return {"error": f"Change set {change_set_id} not found"}
    return {"change_set": data}


def _ewis_get_conflicts_handler(params: dict) -> dict:
    session_id = params.get("session_id")
    store = _get_ewis_store()
    conflicts = store.list_conflicts(session_id)
    return {"session_id": session_id, "conflicts": conflicts}


def _ewis_get_integration_plan_handler(params: dict) -> dict:
    plan_id = params.get("plan_id")
    return {
        "plan_id": plan_id,
        "plan": {},
        "note": "integration plans tracked via EWOrchestratorAdapter",
    }


def _ewis_get_rollback_status_handler(params: dict) -> dict:
    rollback_id = params.get("rollback_id")
    store = _get_ewis_store()
    return {
        "rollback_id": rollback_id,
        "rollback": {},
        "note": "rollbacks tracked via EWOrchestratorAdapter",
    }


EWIS_TOOL_HANDLERS = {
    "ewis.inspect_workspace": _ewis_inspect_workspace_handler,
    "ewis.get_workspace_ownership": _ewis_get_workspace_ownership_handler,
    "ewis.get_change_set": _ewis_get_change_set_handler,
    "ewis.get_conflicts": _ewis_get_conflicts_handler,
    "ewis.get_integration_plan": _ewis_get_integration_plan_handler,
    "ewis.get_rollback_status": _ewis_get_rollback_status_handler,
}


def register_ewis_modules(mcp: "ModularMCP") -> None:
    """Register EWIS Engineering Workspace & Integration modules with an
    existing ModularMCP instance.

    Called at application startup (best-effort) so Kilo can discover
    ARRC's NG4 EWIS capabilities through the existing MCP interface.
    """
    try:
        eewis_manifest = CapabilityManifest(
            module_id="arrc-ewis",
            version="1.0.0",
            description="ARRC EWIS Engineering Workspace & Integration System - workspace and change-set management",
            capabilities=list(EWIS_TOOL_DEFINITIONS.keys()),
            permissions=["ewis:read"],
            tool_definitions=EWIS_TOOL_DEFINITIONS,
        )
        mcp.register_module(eewis_manifest)
        for name, handler in EWIS_TOOL_HANDLERS.items():
            mcp._executors[("arrc-ewis", name)] = handler
        mcp._module_status["arrc-ewis"] = ModuleStatus.ACTIVE
    except Exception:  # pragma: no cover - best-effort registration
        pass


# ---------------------------------------------------------------------------
# NG5 Prompt 1 — CEFS Continuous Engineering Feedback System MCP tools
# (Read-only inspection — CEFS write operations remain through the
# CEFOrchestratorAdapter and Orchestrator authority)
# ---------------------------------------------------------------------------

CEFS_TOOL_DEFINITIONS = {
    "cefs.list_plans": {
        "name": "cefs.list_plans",
        "description": "List CEFS verification plans (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "objective_id": {"type": "string", "description": "Filter by objective ID"},
                "project_id": {"type": "string", "description": "Filter by project ID"},
            },
        },
    },
    "cefs.get_plan": {
        "name": "cefs.get_plan",
        "description": "Get a CEFS verification plan by ID (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "Plan ID to retrieve"},
            },
            "required": ["plan_id"],
        },
    },
    "cefs.get_evidence": {
        "name": "cefs.get_evidence",
        "description": "Get CEFS verification evidence (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Filter by verification run ID"},
                "evidence_id": {"type": "string", "description": "Specific evidence ID"},
            },
        },
    },
    "cefs.get_failures": {
        "name": "cefs.get_failures",
        "description": "Get CEFS classified failures (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "gate_id": {"type": "string", "description": "Filter by gate ID"},
            },
        },
    },
    "cefs.get_feedback": {
        "name": "cefs.get_feedback",
        "description": "Get CEFS feedback messages (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Filter by session ID"},
                "task_id": {"type": "string", "description": "Filter by task ID"},
            },
        },
    },
    "cefs.get_remediation": {
        "name": "cefs.get_remediation",
        "description": "Get CEFS remediation attempts (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Filter by task ID"},
            },
        },
    },
}


def _cefs_list_plans_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    objective_id = params.get("objective_id")
    project_id = params.get("project_id")
    plans = store.list_plans(objective_id=objective_id, project_id=project_id)
    return {"plans": plans, "count": len(plans)}


def _cefs_get_plan_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    plan_id = params.get("plan_id")
    if not plan_id:
        return {"error": "plan_id is required"}
    plan = store.get_plan(plan_id)
    if plan is None:
        return {"error": f"Plan {plan_id} not found"}
    return {"plan": plan}


def _cefs_get_evidence_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    run_id = params.get("run_id")
    evidence_id = params.get("evidence_id")
    evidence = store.list_evidence(run_id=run_id)
    if evidence_id:
        evidence = [e for e in evidence if e.get("evidence_id") == evidence_id]
    return {"evidence": evidence, "count": len(evidence)}


def _cefs_get_failures_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    gate_id = params.get("gate_id")
    failures = store.list_failures(gate_id=gate_id)
    return {"failures": failures, "count": len(failures)}


def _cefs_get_feedback_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    session_id = params.get("session_id")
    task_id = params.get("task_id")
    feedback = store.list_feedback(session_id=session_id, task_id=task_id)
    return {"feedback": feedback, "count": len(feedback)}


def _cefs_get_remediation_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.cefs.store import CEFStore

    db = get_db()
    store = CEFStore(db)
    task_id = params.get("task_id")
    remediation = store.list_remediation(task_id=task_id)
    return {"remediation": remediation, "count": len(remediation)}


CEFS_TOOL_HANDLERS = {
    "cefs.list_plans": _cefs_list_plans_handler,
    "cefs.get_plan": _cefs_get_plan_handler,
    "cefs.get_evidence": _cefs_get_evidence_handler,
    "cefs.get_failures": _cefs_get_failures_handler,
    "cefs.get_feedback": _cefs_get_feedback_handler,
    "cefs.get_remediation": _cefs_get_remediation_handler,
}


def register_cefs_modules(mcp: "ModularMCP") -> None:
    """Register CEFS Continuous Engineering Feedback System modules with an
    existing ModularMCP instance.

    All CEFS MCP tools are read-only. Write operations (plan creation,
    gate execution, evidence recording, remediation) remain through the
    CEFOrchestratorAdapter and Orchestrator authority.
    """
    try:
        cefs_manifest = CapabilityManifest(
            module_id="arrc-cefs",
            version="1.0.0",
            description="ARRC CEFS Continuous Engineering Feedback System - verification plans, quality gates, evidence, and remediation (read-only inspection)",
            capabilities=list(CEFS_TOOL_DEFINITIONS.keys()),
            permissions=["cefs:read"],
            tool_definitions=CEFS_TOOL_DEFINITIONS,
        )
        mcp.register_module(cefs_manifest)
        for name, handler in CEFS_TOOL_HANDLERS.items():
            mcp._executors[("arrc-cefs", name)] = handler
        mcp._module_status["arrc-cefs"] = ModuleStatus.ACTIVE
    except Exception:  # pragma: no cover - best-effort registration
        pass


# ---------------------------------------------------------------------------
# NG5 Prompt 2 — ELRS Execution Ledger & Replay System MCP tools
# (Read-only inspection and dry-run replay — actual replay requires
# authorization through existing execution authorities)
# ---------------------------------------------------------------------------

ELRS_TOOL_DEFINITIONS = {
    "elrs.get_timeline": {
        "name": "elrs.get_timeline",
        "description": "Get the execution timeline for an objective (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "objective_id": {"type": "string", "description": "Objective ID"},
                "causal": {"type": "boolean", "description": "Return causal timeline instead of chronological"},
            },
            "required": ["objective_id"],
        },
    },
    "elrs.inspect_checkpoint": {
        "name": "elrs.inspect_checkpoint",
        "description": "Inspect and validate an ELRS checkpoint (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "checkpoint_id": {"type": "string", "description": "Checkpoint ID to inspect"},
            },
            "required": ["checkpoint_id"],
        },
    },
    "elrs.list_checkpoints": {
        "name": "elrs.list_checkpoints",
        "description": "List ELRS checkpoints for an objective (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "objective_id": {"type": "string", "description": "Objective ID"},
            },
            "required": ["objective_id"],
        },
    },
    "elrs.reconstruct_state": {
        "name": "elrs.reconstruct_state",
        "description": "Reconstruct execution state for an objective (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "objective_id": {"type": "string", "description": "Objective ID"},
            },
            "required": ["objective_id"],
        },
    },
    "elrs.inspect_provenance": {
        "name": "elrs.inspect_provenance",
        "description": "Inspect provenance for an artifact or objective (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "artifact_id": {"type": "string", "description": "Artifact ID to trace"},
                "objective_id": {"type": "string", "description": "Objective ID"},
            },
        },
    },
    "elrs.assess_replay_safety": {
        "name": "elrs.assess_replay_safety",
        "description": "Assess whether an operation can safely be replayed (read-only).",
        "input_schema": {
            "type": "object",
            "properties": {
                "operation_type": {"type": "string", "description": "Type of operation to assess"},
            },
            "required": ["operation_type"],
        },
    },
    "elrs.dry_run_replay": {
        "name": "elrs.dry_run_replay",
        "description": "Evaluate a proposed replay without executing (read-only, no side effects).",
        "input_schema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string", "description": "Replay request ID to dry-run"},
            },
            "required": ["request_id"],
        },
    },
}


def _elrs_get_timeline_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.timeline import ExecutionTimelineService

    db = get_db()
    store = ELRSStore(db)
    timeline = ExecutionTimelineService(store)
    objective_id = params.get("objective_id")
    causal = params.get("causal", False)

    if causal:
        tl = timeline.get_causal_timeline(objective_id)
    else:
        tl = timeline.get_chronological_timeline(objective_id)

    return {
        "objective_id": tl.objective_id,
        "quality_level": tl.quality.level,
        "quality_confidence": tl.quality.confidence,
        "entry_count": len(tl.entries),
        "entries": [
            {
                "event_id": e.event_id,
                "event_type": e.event_type,
                "timestamp": e.timestamp,
                "source_subsystem": e.source_subsystem,
                "task_id": e.task_id,
                "agent_id": e.agent_id,
                "parent_event_id": e.parent_event_id,
                "causation_id": e.causation_id,
                "provenance": e.provenance,
            }
            for e in tl.entries
        ],
    }


def _elrs_inspect_checkpoint_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.checkpoint import ELSCheckpointManager

    db = get_db()
    store = ELRSStore(db)
    checkpoint_manager = ELSCheckpointManager(store)
    checkpoint_id = params.get("checkpoint_id")

    if not checkpoint_id:
        return {"error": "checkpoint_id is required"}

    validation = checkpoint_manager.validate_checkpoint(checkpoint_id)
    checkpoint = checkpoint_manager.get_checkpoint(checkpoint_id)

    return {
        "checkpoint_id": checkpoint_id,
        "validation": validation,
        "checkpoint": checkpoint.to_dict() if checkpoint else None,
    }


def _elrs_list_checkpoints_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.checkpoint import ELSCheckpointManager

    db = get_db()
    store = ELRSStore(db)
    checkpoint_manager = ELSCheckpointManager(store)
    objective_id = params.get("objective_id")

    if not objective_id:
        return {"error": "objective_id is required"}

    checkpoints = checkpoint_manager.list_valid_checkpoints(objective_id)
    return {"checkpoints": checkpoints, "count": len(checkpoints)}


def _elrs_reconstruct_state_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.checkpoint import ELSCheckpointManager
    from arrc.elrs.timeline import ExecutionTimelineService
    from arrc.elrs.reconstruction import StateReconstructionEngine

    db = get_db()
    store = ELRSStore(db)
    checkpoint_manager = ELSCheckpointManager(store)
    timeline = ExecutionTimelineService(store)
    reconstruction = StateReconstructionEngine(store, checkpoint_manager, timeline)
    objective_id = params.get("objective_id")

    if not objective_id:
        return {"error": "objective_id is required"}

    state = reconstruction.reconstruct(objective_id)
    return {
        "objective_id": state.objective_id,
        "reconstruction_level": state.reconstruction_level,
        "confidence": state.confidence,
        "completed_tasks": state.completed_tasks,
        "in_progress_tasks": state.in_progress_tasks,
        "failed_tasks": state.failed_tasks,
        "can_resume": state.can_resume(),
        "limitations": state.limitations,
    }


def _elrs_inspect_provenance_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.provenance import ProvenanceManager

    db = get_db()
    store = ELRSStore(db)
    provenance = ProvenanceManager(store)
    artifact_id = params.get("artifact_id")
    objective_id = params.get("objective_id")

    if artifact_id:
        return provenance.trace_artifact(artifact_id)
    if objective_id:
        return {
            "objective_id": objective_id,
            "provenance_records": provenance.get_provenance_for_objective(objective_id),
        }
    return {"error": "Either artifact_id or objective_id is required"}


def _elrs_assess_replay_safety_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.replay_safety import ReplaySafetyValidator

    db = get_db()
    store = ELRSStore(db)
    validator = ReplaySafetyValidator(store)
    operation_type = params.get("operation_type")

    if not operation_type:
        return {"error": "operation_type is required"}

    assessment = validator.validate_replay_safety(operation_type=operation_type)
    return {
        "operation_type": assessment.operation_type,
        "classification": assessment.classification.value,
        "reason": assessment.reason,
        "can_replay_automatically": assessment.can_replay_automatically(),
        "requires_authorization": assessment.requires_explicit_authorization(),
        "is_blocked": assessment.is_blocked(),
    }


def _elrs_dry_run_replay_handler(params: dict) -> dict:
    from arrc.persistence.database import get_db
    from arrc.elrs.store import ELRSStore
    from arrc.elrs.replay_engine import ControlledReplayEngine

    db = get_db()
    store = ELRSStore(db)
    replay_engine = ControlledReplayEngine(store)
    request_id = params.get("request_id")

    if not request_id:
        return {"error": "request_id is required"}

    return replay_engine.dry_run_replay(request_id)


ELRS_TOOL_HANDLERS = {
    "elrs.get_timeline": _elrs_get_timeline_handler,
    "elrs.inspect_checkpoint": _elrs_inspect_checkpoint_handler,
    "elrs.list_checkpoints": _elrs_list_checkpoints_handler,
    "elrs.reconstruct_state": _elrs_reconstruct_state_handler,
    "elrs.inspect_provenance": _elrs_inspect_provenance_handler,
    "elrs.assess_replay_safety": _elrs_assess_replay_safety_handler,
    "elrs.dry_run_replay": _elrs_dry_run_replay_handler,
}


def register_elrs_modules(mcp: "ModularMCP") -> None:
    """Register ELRS Execution Ledger & Replay System modules with an
    existing ModularMCP instance.

    All ELRS MCP tools are read-only or dry-run. Actual replay execution
    requires authorization through existing execution authorities (Orchestrator,
    AgentRuntime, ACTIS, EWIS, CEFS) and is not exposed through MCP.
    """
    try:
        elrs_manifest = CapabilityManifest(
            module_id="arrc-elrs",
            version="1.0.0",
            description="ARRC ELRS Execution Ledger & Replay System - execution history, timeline, checkpoints, provenance, and replay safety (read-only inspection and dry-run)",
            capabilities=list(ELRS_TOOL_DEFINITIONS.keys()),
            permissions=["elrs:read"],
            tool_definitions=ELRS_TOOL_DEFINITIONS,
        )
        mcp.register_module(elrs_manifest)
        for name, handler in ELRS_TOOL_HANDLERS.items():
            mcp._executors[("arrc-elrs", name)] = handler
        mcp._module_status["arrc-elrs"] = ModuleStatus.ACTIVE
    except Exception:  # pragma: no cover - best-effort registration
        pass

