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
from arrc.core.permissions import get_permission_service
from arrc.persistence.database import Database
from pathlib import Path

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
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
