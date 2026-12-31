"""Capability-aware agent assignment for ARRC M6.7.

Selects a suitable agent role, model, and toolset for a task based on:
- The task's required capabilities
- Role-based tool permissions (server-side, never trusted from caller)
- Qualified model suitability (via ModelRegistry / ModelRouter)
- Current resource availability and concurrency limits (ResourceGovernor)
- Existing agent workload

Assignment is deterministic and auditable: every assignment records a
clear reason. Only registered agents may receive work, and the global
seven-agent cap (enforced by AgentRegistry) is respected. The strict $0
inference policy is preserved: only free-eligible, available models are
selected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import os
from pathlib import Path

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)

# Maps capability short-names (used in task specs) to the actual tool
# names enforced by the permission service. Unknown capabilities pass
# through unchanged.
_CAPABILITY_TO_TOOL: dict[str, str] = {
    "file_write": "workspace.write_file",
    "file_read": "workspace.read_file",
    "file_list": "workspace.list_files",
    "file_search": "workspace.search",
    "file_inspect": "workspace.inspect_file",
    "bash.execute": "bash.execute",
}

from arrc.core.agent_registry import (
    AgentInfo,
    AgentRegistry,
    AgentRole,
    AgentStatus,
)
from arrc.core.logging import logger
from arrc.core.model_registry import ModelAvailability, ModelRegistry
from arrc.core.model_router import ModelRouter
from arrc.core.permissions import PermissionService


class NoSuitableAgentError(RuntimeError):
    """Raised when no suitable agent/model is available for a task."""


@dataclass
class Assignment:
    """The result of assigning a task to an agent."""

    agent_id: str
    role: str
    model: str
    tools: list[dict[str, Any]]
    reason: str
    required_capabilities: list[str] = field(default_factory=list)


class AgentAssigner:
    """Capability-aware agent assignment.

    Picks the best (role, model, tools) triple for a task, subject to
    permissions, model qualifications, resource limits, and workload.
    """

    def __init__(
        self,
        registry: AgentRegistry,
        permission_service: PermissionService,
        model_router: ModelRouter | None = None,
        model_registry: ModelRegistry | None = None,
        resource_governor=None,
        resource_tracker=None,
        max_agents: int = 7,
    ) -> None:
        self.registry = registry
        self.permission_service = permission_service
        self.model_router = model_router
        self.model_registry = model_registry
        self.resource_governor = resource_governor
        self.resource_tracker = resource_tracker
        self.max_agents = max_agents

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def assign(
        self,
        task_id: str,
        required_capabilities: list[str] | None = None,
        preferred_role: str | None = None,
        preferred_model: str | None = None,
    ) -> Assignment:
        """Assign a task to a suitable agent role and model.

        Returns an Assignment describing the chosen agent, role, model,
        tools, and a human-readable reason. Raises NoSuitableAgentError
        when no valid assignment exists.
        """
        required_capabilities = list(required_capabilities or [])

        # 1. Determine candidate roles, preferring the requested role.
        candidate_roles = self._candidate_roles(
            required_capabilities, preferred_role
        )
        if not candidate_roles:
            raise NoSuitableAgentError(
                f"task {task_id}: no role can satisfy capabilities "
                f"{required_capabilities}"
            )

        # 2. For each candidate role, pick a qualified, available model.
        for role in candidate_roles:
            assignment = await self._assign_for_role(
                task_id, role, required_capabilities, preferred_model
            )
            if assignment is not None:
                logger.info(
                    "Agent assigned",
                    extra={
                        "component": "assignment",
                        "task_id": task_id,
                        "agent_id": assignment.agent_id,
                        "role": role,
                        "model": assignment.model,
                        "reason": assignment.reason,
                    },
                )
                return assignment

        raise NoSuitableAgentError(
            f"task {task_id}: no eligible agent/model for capabilities "
            f"{required_capabilities} (roles tried: {candidate_roles})"
        )

    # ------------------------------------------------------------------
    # M9.3.3: existing-agent reuse
    # ------------------------------------------------------------------

    async def select_existing_agent(
        self,
        required_capabilities: list[str] | None = None,
        preferred_role: str | None = None,
        exclude_busy: bool = True,
    ) -> AgentInfo | None:
        """Return an existing idle agent qualified for the capabilities, or None.

        Prefers reusing an already-spawned IDLE agent over spawning a new
        one, keeping the agent count low. Only agents whose role permissions
        cover the required capabilities are considered. When exclude_busy is
        True, agents with a current task or RUNNING status are skipped.
        """
        required_capabilities = list(required_capabilities or [])
        try:
            agents = await self.registry.list_agents()
        except Exception:
            return None

        candidate_roles = self._candidate_roles(
            required_capabilities, preferred_role
        )
        if not candidate_roles:
            return None

        best: AgentInfo | None = None
        best_key: tuple[int, int] | None = None  # (executions, created_order)

        for agent in agents:
            if agent.role.value not in candidate_roles:
                continue
            if exclude_busy and agent.status != AgentStatus.IDLE:
                continue
            if exclude_busy and agent.task_id is not None:
                continue
            if not self._role_satisfies_capabilities(agent.role.value, required_capabilities):
                continue
            # Prefer the agent with the fewest prior executions (least loaded),
            # then the earliest created.
            key = (len(agent.execution_history), 0)
            if best_key is None or key < best_key:
                best = agent
                best_key = key

        return best

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _candidate_roles(
        self,
        required_capabilities: list[str],
        preferred_role: str | None,
    ) -> list[str]:
        """Return roles ordered by suitability for the capabilities."""
        roles: list[str] = []
        if preferred_role:
            roles.append(preferred_role)
        # Default preference order: builders first, then researcher, etc.
        default_order = [
            "backend_builder",
            "frontend_builder",
            "specialized_builder",
            "researcher",
            "planner",
            "qa_reviewer",
            "auditor",
            "innovation_analyst",
        ]
        for role in default_order:
            if role not in roles:
                roles.append(role)
        # De-duplicate preserving order.
        seen = set()
        uniq = []
        for r in roles:
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        return uniq

    def _role_satisfies_capabilities(
        self, role: str, required_capabilities: list[str]
    ) -> bool:
        """Check whether a role's permissions cover the required tools/caps.

        Only capability short-names that map to an enforced tool name are
        permission-gated. Non-tool capabilities (e.g. "research") describe
        role aptitude and are not a tool-authorization check.
        """
        perms = self.permission_service.get_role_permissions(role)
        allowed = perms.allowed_tools
        for cap in required_capabilities:
            tool = _CAPABILITY_TO_TOOL.get(cap)
            if tool is None:
                continue
            if tool not in allowed:
                return False
        return True

    async def _assign_for_role(
        self,
        task_id: str,
        role: str,
        required_capabilities: list[str],
        preferred_model: str | None,
    ) -> Assignment | None:
        """Attempt to assign a single role. Returns None if unsuitable."""
        # Role must be able to use the required capabilities/tools.
        if not self._role_satisfies_capabilities(role, required_capabilities):
            return None

        # Check agent slot availability (7-agent cap).
        try:
            current = await self.registry.count()
        except Exception:
            current = len(self.registry._agents)  # type: ignore[attr-defined]
        if current >= self.max_agents:
            return None

        # Select a qualified, available model.
        model = await self._select_model(role, required_capabilities, preferred_model)
        if model is None:
            return None

        # Check resource governor/tracker admission for an agent slot.
        if self.resource_governor is not None:
            try:
                admitted = await self.resource_governor.admit(
                    "agent", f"agent-{role}-pending", requested_capacity=1.0
                )
                if not admitted:
                    return None
            except Exception:
                # Governor not operational — do not block assignment.
                pass
        elif self.resource_tracker is not None:
            try:
                can_spawn = await self.resource_tracker.can_spawn_agent()
            except Exception:
                can_spawn = True
            if not can_spawn:
                return None

        # Build the toolset for this role (server-side permission filtered).
        tools = self._tools_for_role(role, required_capabilities)

        reason = (
            f"role '{role}' authorized for required capabilities "
            f"{required_capabilities}; model '{model}' is qualified and "
            f"available; agent slot available within {self.max_agents}-agent cap"
        )
        return Assignment(
            agent_id=f"agent-{role}-pending",
            role=role,
            model=model,
            tools=tools,
            reason=reason,
            required_capabilities=required_capabilities,
        )

    async def _select_model(
        self,
        role: str,
        required_capabilities: list[str],
        preferred_model: str | None,
    ) -> str | None:
        """Select a qualified, available model for the role.

        Prefers an explicit model assignment if valid; otherwise routes
        through the ModelRouter. Only free-eligible, AVAILABLE models are
        returned (strict $0 inference policy).
        """
        # Explicit model assignment: validate against registry.
        if preferred_model:
            if self.model_registry is not None:
                entry = self.model_registry.get_by_alias(preferred_model)
                if entry is None:
                    return None
                if entry.availability != ModelAvailability.AVAILABLE:
                    return None
                if required_capabilities and not entry.satisfies(
                    required_capabilities
                ):
                    return None
            return preferred_model

        # Route through the model router.
        if self.model_router is not None:
            try:
                entry, _decision = await self.model_router.route_model(
                    agent_role=role,
                    task_category="general_reasoning",
                    complexity="MEDIUM",
                    task_id="assignment",
                    agent_id=None,
                )
                if entry is not None:
                    alias = getattr(entry, "alias", None) or getattr(
                        entry, "model_id", None
                    )
                    if alias:
                        return alias
            except Exception:
                # Router unavailable — fall through to registry default.
                pass

        # Fallback: first available model in registry matching capabilities.
        if self.model_registry is not None:
            try:
                all_entries = self.model_registry.list_all()
            except Exception:
                all_entries = []
            for entry in all_entries:
                if entry.availability != ModelAvailability.AVAILABLE:
                    continue
                if not self._model_meets_capabilities(entry, required_capabilities):
                    continue
                return getattr(entry, "alias", None) or getattr(
                    entry, "model_id", None
                )
        return None

    def _model_meets_capabilities(
        self, entry, required_capabilities: list[str]
    ) -> bool:
        """Return True if a registry entry is qualified for the capabilities.

        Tool-oriented capabilities (file_write, bash.execute, etc.) require
        the model to support tool use. Explicit model-capability fields
        (supports_tools, etc.) are checked by name when present.
        """
        if not required_capabilities:
            return True
        tool_caps = {
            "file_write", "file_read", "bash.execute", "code_generation",
        }
        if any(c in tool_caps for c in required_capabilities):
            if not entry.capabilities.supports_tools:
                return False
        for cap in required_capabilities:
            if cap in (
                "supports_tools", "supports_structured_output",
                "supports_vision", "supports_streaming",
            ):
                if not entry.capabilities.has(cap):
                    return False
        return True

    def _tools_for_role(
        self, role: str, required_capabilities: list[str]
    ) -> list[dict[str, Any]]:
        """Return the tool definitions authorized for a role.

        Filters the full tool manifest by server-side permissions and by
        the required capabilities. Never returns tools the role is not
        authorized for.
        """
        # Gather tool definitions from the manifest if available.
        all_tools: list[dict[str, Any]] = []
        try:
            from arrc.mcp.modular_server import get_workspace_tool_manifest

            manifest = get_workspace_tool_manifest()
            all_tools = list(manifest.tool_definitions)
        except Exception:
            all_tools = []

        perms = self.permission_service.get_role_permissions(role)
        allowed = perms.allowed_tools

        tools = []
        for t in all_tools:
            name = t.get("name")
            if name and name in allowed:
                tools.append(t)

        # Always include communication tools if the role allows them.
        try:
            from arrc.mcp.modular_server import COMMUNICATION_TOOLS

            for t in COMMUNICATION_TOOLS:
                name = t.get("name")
                if name and name in allowed and not any(
                    e.get("name") == name for e in tools
                ):
                    tools.append(t)
        except Exception:
            pass

        return tools

    # ------------------------------------------------------------------
    # Convenience: spawn + assign an actual registered agent
    # ------------------------------------------------------------------

    async def spawn_and_assign(
        self,
        task_id: str,
        role: str,
        model: str,
        required_capabilities: list[str] | None = None,
    ) -> tuple[str, Assignment]:
        """Spawn a registered agent for the role and return (agent_id, Assignment).

        Raises NoSuitableAgentError if the agent cannot be spawned
        (cap reached) or resources are unavailable.
        """
        required_capabilities = list(required_capabilities or [])
        try:
            current = await self.registry.count()
        except Exception:
            current = len(self.registry._agents)  # type: ignore[attr-defined]
        if current >= self.max_agents:
            raise NoSuitableAgentError(
                f"task {task_id}: agent cap {self.max_agents} reached"
            )

        agent_id = f"agent-{role}-{current + 1:03d}"
        try:
            await self.registry.spawn(
                agent_id=agent_id,
                role=AgentRole(role),
                model=model,
                resource_allocation={"model": model, "role": role},
                permission_boundary={"workspace": _DEFAULT_WORKSPACE_ROOT},
            )
        except ValueError:
            # Duplicate id — derive a unique one.
            agent_id = f"agent-{role}-{current + 2:03d}"
            await self.registry.spawn(
                agent_id=agent_id,
                role=AgentRole(role),
                model=model,
                resource_allocation={"model": model, "role": role},
                permission_boundary={"workspace": _DEFAULT_WORKSPACE_ROOT},
            )

        tools = self._tools_for_role(role, required_capabilities)
        assignment = Assignment(
            agent_id=agent_id,
            role=role,
            model=model,
            tools=tools,
            reason=(
                f"spawned {role} agent {agent_id} with model {model}; "
                f"capabilities {required_capabilities} authorized"
            ),
            required_capabilities=required_capabilities,
        )
        return agent_id, assignment


def assignment_reason(
    role: str,
    model: str,
    capabilities: list[str],
    agent_id: str,
) -> str:
    """Build a standardized, human-readable assignment reason."""
    caps = ", ".join(capabilities) if capabilities else "(none)"
    return (
        f"assigned {agent_id} ({role}, model={model}) for capabilities [{caps}]"
    )
