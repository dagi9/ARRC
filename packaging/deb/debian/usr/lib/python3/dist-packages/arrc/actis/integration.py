"""ACTIS integration with the existing ARRC AgentRuntime.

Provides an `ACTISRuntimeAdapter` that wraps an existing AgentRuntime and
routes agent tool execution through the ACTIS execution gateway, so that
every agent tool request is authorized, validated, executed, and evidenced.

This is a clean integration layer: it does not modify AgentRuntime itself,
does not replace ModularMCP, and does not introduce a second execution
engine. The AgentRuntime remains the execution authority; ACTIS provides
the security boundary and capability/tool contracts.

Usage:
    gateway = ExecutionGateway(cap_registry, tool_registry,
                               permission_service, resource_governor,
                               modular_mcp, event_emitter)
    adapter = ACTISRuntimeAdapter(runtime, gateway, profile_manager)
    result = await adapter.execute_tool(request)
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.action_parser import ParsedAction, ToolInvocation
from arrc.core.agent_runtime import AgentRuntime

from arrc.actis.gateway import ExecutionGateway, ExecutionRequest, ExecutionResult
from arrc.actis.profiles import AgentCapabilityProfile, ProfileAvailability, ProfileManager


class ACTISRuntimeAdapter:
    """Wraps an AgentRuntime so its tool execution passes through ACTIS.

    The AgentRuntime's existing `_execute_tool` path (which calls ModularMCP
    directly) is preserved for trusted internal operations. Agent-facing
    tool requests should go through `execute_tool` on this adapter, which
    enforces ACTIS permission, capability, and resource checks.
    """

    def __init__(
        self,
        runtime: AgentRuntime,
        gateway: ExecutionGateway,
        profile_manager: Optional[ProfileManager] = None,
    ) -> None:
        self.runtime = runtime
        self.gateway = gateway
        self.profile_manager = profile_manager

    @property
    def agent_id(self) -> str:
        return self.runtime.agent_id

    @property
    def agent_role(self) -> str:
        return self.runtime.agent_role

    # ------------------------------------------------------------------
    # Tool execution through ACTIS gateway
    # ------------------------------------------------------------------

    async def execute_tool(
        self,
        tool_name: str,
        params: dict[str, Any],
        capability_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
        correlation_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> ExecutionResult:
        """Execute a tool through the ACTIS gateway.

        Validates permissions, capabilities, resources, and workspace scope
        before executing. Returns a structured ExecutionResult.
        """
        # Ensure a profile exists for this agent.
        if self.profile_manager is not None:
            profile = self.profile_manager.get_profile(self.agent_id)
            if profile is None:
                self.profile_manager.create_profile(
                    self.agent_id, self.agent_role
                )

        request = ExecutionRequest(
            agent_id=self.agent_id,
            agent_role=self.agent_role,
            tool_name=tool_name,
            capability_id=capability_id,
            input_params=params or {},
            workspace_root=workspace_root,
            correlation_id=correlation_id,
            objective_id=objective_id,
            timeout_seconds=timeout_seconds,
        )
        return await self.gateway.execute(request)

    # ------------------------------------------------------------------
    # Parsed action execution (from model tool calls)
    # ------------------------------------------------------------------

    async def execute_parsed_action(
        self,
        parsed_action,
        capability_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
        correlation_id: Optional[str] = None,
        objective_id: Optional[str] = None,
    ) -> ExecutionResult:
        """Execute a model-parsed tool action through ACTIS.

        Accepts a `ToolInvocation` (from ActionParser) or any object with
        `.tool_name` and `.arguments`.
        """
        tool_name = getattr(parsed_action, "tool_name", None)
        arguments = getattr(parsed_action, "arguments", {}) or {}
        tool_call_id = getattr(parsed_action, "tool_call_id", None)
        return await self.execute_tool(
            tool_name=tool_name,
            params=arguments,
            capability_id=capability_id,
            workspace_root=workspace_root,
            correlation_id=correlation_id or getattr(
                self.runtime, "_correlation_id", ""
            ) or None,
            objective_id=objective_id,
        )

    # ------------------------------------------------------------------
    # Profile helpers
    # ------------------------------------------------------------------

    def ensure_profile(
        self, role_profile: Optional[str] = None
    ) -> Optional[AgentCapabilityProfile]:
        """Ensure a capability profile exists for this agent."""
        if self.profile_manager is None:
            return None
        profile = self.profile_manager.get_profile(self.agent_id)
        if profile is None:
            profile = self.profile_manager.create_profile(
                self.agent_id, role_profile or self.agent_role
            )
        return profile

    def assign_capability(
        self,
        capability_id: str,
        capability_name: str,
        validated: bool = False,
        compatibility_status: Optional[str] = None,
        conditions: Optional[list[str]] = None,
    ) -> bool:
        """Assign a capability to this agent's profile."""
        if self.profile_manager is None:
            return False
        return self.profile_manager.add_capability(
            self.agent_id, capability_id, capability_name,
            validated, compatibility_status, conditions,
        )

    def is_active(self) -> bool:
        profile = (
            self.profile_manager.get_profile(self.agent_id)
            if self.profile_manager is not None
            else None
        )
        if profile is None:
            return True  # no profile manager -> assume active
        return profile.availability == ProfileAvailability.ACTIVE
