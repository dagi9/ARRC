"""Role-based permission system for ARRC MCP tool authorization.

Permissions are resolved server-side from trusted runtime state.
Agents cannot escalate their own permissions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PermissionSet:
    """Set of permissions for a role."""

    role: str
    allowed_tools: set[str] = field(default_factory=set)
    denied_tools: set[str] = field(default_factory=set)

    def allows(self, tool_name: str) -> bool:
        """Check if this permission set allows a tool."""
        if tool_name in self.denied_tools:
            return False
        # If allowed_tools is explicitly set (even empty), enforce it.
        # Empty set means deny all (secure by default).
        if self.allowed_tools:
            return tool_name in self.allowed_tools
        return False


class PermissionService:
    """Server-side permission service.

    Resolves permissions from trusted role definitions.
    Never trusts permissions supplied by the model or arbitrary caller.
    """

    def __init__(self) -> None:
        self._role_permissions: dict[str, PermissionSet] = {}
        self._register_default_roles()

    def _register_default_roles(self) -> None:
        """Register default role permissions.

        These are initial templates. Make role permissions configurable
        via configuration files in production.
        """
        # Orchestrator: coordination, delegation, and communication tools
        self.register_role("orchestrator", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "bash.execute",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.create_channel",
            "communication.join_channel",
            "communication.broadcast",
            "communication.get_agent_status",
        })

        # Planner: task planning, discovery, and communication tools
        self.register_role("planner", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.create_channel",
            "communication.join_channel",
            "communication.get_agent_status",
        })

        # Researcher: research, information-gathering, and communication tools
        self.register_role("researcher", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.join_channel",
            "communication.get_agent_status",
        })

        # Builders: approved file, execution, and communication tools
        for role in ("frontend_builder", "backend_builder", "specialized_builder"):
            self.register_role(role, allowed_tools={
                "workspace.read_file",
                "workspace.write_file",
                "workspace.list_files",
                "workspace.search",
                "workspace.inspect_file",
                "bash.execute",
                "communication.send_message",
                "communication.receive_messages",
                "communication.get_conversation",
                "communication.list_channels",
                "communication.create_channel",
                "communication.join_channel",
                "communication.get_agent_status",
            })

        # QA Reviewer: inspection, verification, and communication tools
        self.register_role("qa_reviewer", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.join_channel",
            "communication.get_agent_status",
        })

        # Auditor: diagnostic, audit, and communication tools
        self.register_role("auditor", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "bash.execute",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.create_channel",
            "communication.join_channel",
            "communication.get_agent_status",
            "observability.get_task_history",
            "observability.get_metrics",
            "observability.get_agent_stats",
            "observability.get_event_types",
        })

        # Innovation Analyst: discovery and communication tools
        self.register_role("innovation_analyst", allowed_tools={
            "workspace.read_file",
            "workspace.list_files",
            "workspace.search",
            "workspace.inspect_file",
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.join_channel",
            "communication.get_agent_status",
        })

        # Human operator: communication tools (dashboard chat)
        self.register_role("human", allowed_tools={
            "communication.send_message",
            "communication.receive_messages",
            "communication.get_conversation",
            "communication.list_channels",
            "communication.join_channel",
            "communication.get_agent_status",
        })

    def register_role(
        self,
        role: str,
        allowed_tools: set[str] | None = None,
        denied_tools: set[str] | None = None,
    ) -> None:
        """Register or update role permissions."""
        self._role_permissions[role] = PermissionSet(
            role=role,
            allowed_tools=allowed_tools or set(),
            denied_tools=denied_tools or set(),
        )

    def get_role_permissions(self, role: str) -> PermissionSet:
        """Get permissions for a role.

        Returns an empty PermissionSet if the role is not registered,
        which denies all tools (secure by default).
        """
        return self._role_permissions.get(
            role,
            PermissionSet(role=role, allowed_tools=set(), denied_tools=set()),
        )

    def is_tool_allowed(self, role: str, tool_name: str) -> bool:
        """Check if a role is allowed to use a tool.

        Server-side authorization check. Never trusts caller input.
        """
        return self.get_role_permissions(role).allows(tool_name)


# Module-level singleton
_permission_service: PermissionService | None = None


def get_permission_service() -> PermissionService:
    """Get the module-level PermissionService instance."""
    global _permission_service
    if _permission_service is None:
        _permission_service = PermissionService()
    return _permission_service
