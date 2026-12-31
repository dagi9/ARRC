"""Agent Configuration System — Capability and Tool Assignment.

Resolves which ACTIS capabilities and tools an agent should have access to,
based on the agent's role, responsibilities, and workflow requirements.

All capabilities and tools must be registered in ACTIS. ACS does not create
new capabilities or tools - it only references existing ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.actis.registry import (
    CapabilityDefinition,
    CapabilityRegistry,
    ToolDefinition,
    ToolRegistry,
    ToolRiskLevel,
    ToolSideEffect,
)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class CapabilityResolution:
    """Result of resolving capabilities for an agent."""

    capability_id: str
    capability_name: str
    resolved: bool
    reason: Optional[str] = None
    required: bool = True


@dataclass
class ToolResolution:
    """Result of resolving tools for an agent."""

    tool_id: str
    tool_name: str
    resolved: bool
    reason: Optional[str] = None
    required: bool = True


@dataclass
class CapabilityToolAssignment:
    """Complete assignment of capabilities and tools to an agent."""

    agent_id: str
    role: str
    capabilities: list[CapabilityResolution] = field(default_factory=list)
    tools: list[ToolResolution] = field(default_factory=list)
    unresolved_capabilities: list[str] = field(default_factory=list)
    unresolved_tools: list[str] = field(default_factory=list)
    all_resolved: bool = True


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------


class CapabilityToolResolver:
    """Resolves capabilities and tools for agents from ACTIS registries.

    Validates that every capability and tool assigned to an agent is
    registered in ACTIS and available for use.
    """

    def __init__(
        self,
        capability_registry: Optional[CapabilityRegistry] = None,
        tool_registry: Optional[ToolRegistry] = None,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry

    def resolve_capabilities(
        self,
        agent_id: str,
        role: str,
        required_capabilities: list[str],
        optional_capabilities: Optional[list[str]] = None,
    ) -> list[CapabilityResolution]:
        """Resolve capability IDs to registered ACTIS capabilities.

        Returns a list of CapabilityResolution objects indicating whether
        each capability was resolved.
        """
        optional = optional_capabilities or []
        resolutions: list[CapabilityResolution] = []

        for cap_id in required_capabilities:
            resolution = self._resolve_single_capability(
                agent_id, cap_id, required=True
            )
            resolutions.append(resolution)

        for cap_id in optional:
            resolution = self._resolve_single_capability(
                agent_id, cap_id, required=False
            )
            resolutions.append(resolution)

        return resolutions

    def resolve_tools(
        self,
        agent_id: str,
        role: str,
        tool_ids: list[str],
    ) -> list[ToolResolution]:
        """Resolve tool IDs to registered ACTIS tools."""
        resolutions: list[ToolResolution] = []

        for tool_id in tool_ids:
            resolution = self._resolve_single_tool(agent_id, tool_id)
            resolutions.append(resolution)

        return resolutions

    def resolve_all(
        self,
        agent_id: str,
        role: str,
        capabilities: list[str],
        tools: list[str],
        optional_capabilities: Optional[list[str]] = None,
    ) -> CapabilityToolAssignment:
        """Resolve all capabilities and tools for an agent in one call."""

        cap_resolutions = self.resolve_capabilities(
            agent_id, role, capabilities, optional_capabilities
        )
        tool_resolutions = self.resolve_tools(agent_id, role, tools)

        unresolved_caps = [
            r.capability_id
            for r in cap_resolutions
            if r.required and not r.resolved
        ]
        unresolved_tools = [
            r.tool_id for r in tool_resolutions if not r.resolved
        ]

        all_resolved = len(unresolved_caps) == 0 and len(unresolved_tools) == 0

        return CapabilityToolAssignment(
            agent_id=agent_id,
            role=role,
            capabilities=cap_resolutions,
            tools=tool_resolutions,
            unresolved_capabilities=unresolved_caps,
            unresolved_tools=unresolved_tools,
            all_resolved=all_resolved,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_single_capability(
        self,
        agent_id: str,
        capability_id: str,
        required: bool,
    ) -> CapabilityResolution:
        if self.capability_registry is None:
            return CapabilityResolution(
                capability_id=capability_id,
                capability_name=capability_id,
                resolved=False,
                reason="Capability registry not available",
                required=required,
            )

        cap = self.capability_registry.get(capability_id)
        if cap is None:
            return CapabilityResolution(
                capability_id=capability_id,
                capability_name=capability_id,
                resolved=False,
                reason="Capability not registered in ACTIS",
                required=required,
            )

        if not cap.availability_status.is_executable():
            return CapabilityResolution(
                capability_id=capability_id,
                capability_name=cap.name,
                resolved=False,
                reason=(
                    f"Capability not executable (status: {cap.availability_status.value})"
                ),
                required=required,
            )

        return CapabilityResolution(
            capability_id=capability_id,
            capability_name=cap.name,
            resolved=True,
            required=required,
        )

    def _resolve_single_tool(
        self,
        agent_id: str,
        tool_id: str,
    ) -> ToolResolution:
        if self.tool_registry is None:
            return ToolResolution(
                tool_id=tool_id,
                tool_name=tool_id,
                resolved=False,
                reason="Tool registry not available",
                required=True,
            )

        tool = self.tool_registry.get(tool_id)
        if tool is None:
            return ToolResolution(
                tool_id=tool_id,
                tool_name=tool_id,
                resolved=False,
                reason="Tool not registered in ACTIS",
                required=True,
            )

        if tool.availability not in ("available",):
            return ToolResolution(
                tool_id=tool_id,
                tool_name=tool.name,
                resolved=False,
                reason=f"Tool not available (status: {tool.availability})",
                required=True,
            )

        return ToolResolution(
            tool_id=tool_id,
            tool_name=tool.name,
            resolved=True,
            required=True,
        )