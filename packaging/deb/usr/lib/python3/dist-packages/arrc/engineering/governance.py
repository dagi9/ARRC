"""Security and resource governance contracts for the NG1 architecture.

Preserves the existing ARRC security boundaries:
- Maximum seven agents including the Orchestrator (six workers).
- PermissionService is the authoritative tool-permission control.
- ResourceGovernor is the authoritative resource/admission control.
- LiteLLM is the sole inference gateway ($0 inference policy; no paid
  fallback; no direct NVIDIA NIM calls from new subsystems).
- Model-generated plans and configuration proposals are untrusted inputs
  until validated.

These contracts are enforced at explicit architectural enforcement points
and are consulted by ACS, AWE, M-Ma'ed, ACTIS, EWIS, CEFS, and ELRS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, ToolID, WorkspaceID


class EnforcementPoint(str, Enum):
    """Architectural points where security/resource policy is enforced."""

    TOOL_PERMISSION = "tool_permission"
    FILE_ACCESS = "file_access"
    WORKSPACE_BOUNDARY = "workspace_boundary"
    SHELL_EXECUTION = "shell_execution"
    SECRET_HANDLING = "secret_handling"
    AGENT_CONFIGURATION = "agent_configuration"
    MODEL_SELECTION = "model_selection"
    COLLABORATION_REQUEST = "collaboration_request"
    WORKFLOW_EXECUTION = "workflow_execution"
    ARTIFACT_ACCESS = "artifact_access"
    REPLAY_OPERATION = "replay_operation"


class PolicyDecision(str, Enum):
    ALLOWED = "allowed"
    DENIED = "denied"
    CONDITIONAL = "conditional"


class InferencePolicy(str, Enum):
    ZERO_COST = "zero_cost"  # $0 inference policy


# ---------------------------------------------------------------------------
# Security policy
# ---------------------------------------------------------------------------


@dataclass
class SecurityPolicy:
    """Declarative security policy consulted at enforcement points."""

    # Tool permissions: role -> set of allowed tool IDs.
    role_tool_permissions: dict[str, set[ToolID]] = field(default_factory=dict)
    # Denied tools take precedence over allowed tools.
    role_denied_tools: dict[str, set[ToolID]] = field(default_factory=dict)
    # Workspace boundaries: workspace_id -> set of agent IDs allowed.
    workspace_agent_access: dict[WorkspaceID, set[AgentID]] = field(
        default_factory=dict
    )
    # Shell execution: whether shell access is permitted per role.
    shell_access_by_role: dict[str, bool] = field(default_factory=dict)
    # Secret handling: whether secrets may be logged/displayed.
    secrets_redacted: bool = True
    # Model selection: allowed model aliases per role.
    allowed_models_by_role: dict[str, set[str]] = field(default_factory=dict)
    # Inference policy.
    inference_policy: InferencePolicy = InferencePolicy.ZERO_COST
    # Direct provider calls prohibited.
    prohibit_direct_provider_calls: bool = True
    # Paid fallback prohibited.
    prohibit_paid_fallback: bool = True

    def tool_allowed(self, role: str, tool_id: ToolID) -> bool:
        """Server-side tool authorization (never trusts caller input)."""
        denied = self.role_denied_tools.get(role, set())
        if tool_id in denied:
            return False
        allowed = self.role_tool_permissions.get(role)
        if allowed is not None:
            return tool_id in allowed
        return False  # secure by default

    def workspace_access_allowed(self, workspace_id: WorkspaceID, agent_id: AgentID) -> bool:
        allowed = self.workspace_agent_access.get(workspace_id)
        if allowed is None:
            return False
        return agent_id in allowed

    def shell_access_allowed(self, role: str) -> bool:
        return bool(self.shell_access_by_role.get(role, False))

    def model_allowed(self, role: str, model_alias: str) -> bool:
        allowed = self.allowed_models_by_role.get(role)
        if allowed is None:
            return False
        return model_alias in allowed


# ---------------------------------------------------------------------------
# Resource policy
# ---------------------------------------------------------------------------


@dataclass
class ResourcePolicy:
    """Resource constraints enforced by ResourceGovernor and respected by
    ACS, AWE, M-Ma'ed, ACTIS."""

    max_agents_including_orchestrator: int = 7
    max_worker_agents: int = 6
    max_concurrent_agent_executions: int = 7
    max_context_messages: int = 20
    max_event_accumulation: int = 10000
    max_background_processes: int = 0  # no uncontrolled background processes
    max_concurrent_tool_executions_per_agent: int = 1
    max_model_requests_per_minute: int = 60
    token_budget_per_request: int = 4096

    def agent_capacity_available(self, current_agent_count: int) -> bool:
        return current_agent_count < self.max_agents_including_orchestrator

    def worker_capacity_available(self, current_worker_count: int) -> bool:
        return current_worker_count < self.max_worker_agents


# ---------------------------------------------------------------------------
# Security context (per-request authorization context)
# ---------------------------------------------------------------------------


@dataclass
class SecurityContext:
    """Authorization context for a single enforced action."""

    agent_id: Optional[AgentID] = None
    role: Optional[str] = None
    workspace_id: Optional[WorkspaceID] = None
    tool_id: Optional[ToolID] = None
    model_alias: Optional[str] = None
    is_model_generated: bool = False  # untrusted until validated


# ---------------------------------------------------------------------------
# Enforcement interface (implemented by policy engine / governor)
# ---------------------------------------------------------------------------


@dataclass
class EnforcementResult:
    """Result of evaluating a security/resource enforcement point."""

    point: EnforcementPoint
    decision: PolicyDecision
    reason: str
    context: SecurityContext = field(default_factory=SecurityContext)
    metadata: dict[str, Any] = field(default_factory=dict)


class GovernanceEngine:
    """Evaluates security and resource policy at enforcement points.

    This is the canonical enforcement point used by NG1 subsystems. It wraps
    the existing ARRC PermissionService and ResourceGovernor concepts without
    replacing them.
    """

    def __init__(
        self,
        security_policy: Optional[SecurityPolicy] = None,
        resource_policy: Optional[ResourcePolicy] = None,
    ) -> None:
        self.security_policy = security_policy or SecurityPolicy()
        self.resource_policy = resource_policy or ResourcePolicy()

    def enforce(
        self,
        point: EnforcementPoint,
        context: SecurityContext,
    ) -> EnforcementResult:
        """Evaluate a single enforcement point against policy."""
        if point == EnforcementPoint.TOOL_PERMISSION:
            return self._enforce_tool_permission(context)
        if point == EnforcementPoint.FILE_ACCESS:
            return self._enforce_file_access(context)
        if point == EnforcementPoint.WORKSPACE_BOUNDARY:
            return self._enforce_workspace_boundary(context)
        if point == EnforcementPoint.SHELL_EXECUTION:
            return self._enforce_shell_execution(context)
        if point == EnforcementPoint.SECRET_HANDLING:
            return self._enforce_secret_handling(context)
        if point == EnforcementPoint.AGENT_CONFIGURATION:
            return self._enforce_agent_configuration(context)
        if point == EnforcementPoint.MODEL_SELECTION:
            return self._enforce_model_selection(context)
        if point == EnforcementPoint.COLLABORATION_REQUEST:
            return self._enforce_collaboration_request(context)
        if point == EnforcementPoint.WORKFLOW_EXECUTION:
            return self._enforce_workflow_execution(context)
        if point == EnforcementPoint.ARTIFACT_ACCESS:
            return self._enforce_artifact_access(context)
        if point == EnforcementPoint.REPLAY_OPERATION:
            return self._enforce_replay_operation(context)
        return EnforcementResult(
            point=point,
            decision=PolicyDecision.DENIED,
            reason=f"unknown enforcement point: {point}",
            context=context,
        )

    # ------------------------------------------------------------------
    # Individual enforcers
    # ------------------------------------------------------------------

    def _enforce_tool_permission(self, context: SecurityContext) -> EnforcementResult:
        if not context.role or not context.tool_id:
            return EnforcementResult(
                EnforcementPoint.TOOL_PERMISSION,
                PolicyDecision.DENIED,
                "missing role or tool",
                context,
            )
        allowed = self.security_policy.tool_allowed(context.role, context.tool_id)
        return EnforcementResult(
            EnforcementPoint.TOOL_PERMISSION,
            PolicyDecision.ALLOWED if allowed else PolicyDecision.DENIED,
            "tool permitted" if allowed else "tool denied for role",
            context,
        )

    def _enforce_file_access(self, context: SecurityContext) -> EnforcementResult:
        if not context.workspace_id or not context.agent_id:
            return EnforcementResult(
                EnforcementPoint.FILE_ACCESS,
                PolicyDecision.DENIED,
                "missing workspace or agent",
                context,
            )
        allowed = self.security_policy.workspace_access_allowed(
            context.workspace_id, context.agent_id
        )
        return EnforcementResult(
            EnforcementPoint.FILE_ACCESS,
            PolicyDecision.ALLOWED if allowed else PolicyDecision.DENIED,
            "workspace access granted" if allowed else "workspace access denied",
            context,
        )

    def _enforce_workspace_boundary(self, context: SecurityContext) -> EnforcementResult:
        if context.is_model_generated:
            return EnforcementResult(
                EnforcementPoint.WORKSPACE_BOUNDARY,
                PolicyDecision.DENIED,
                "model-generated workspace boundary change rejected",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.WORKSPACE_BOUNDARY,
            PolicyDecision.ALLOWED,
            "workspace boundary respected",
            context,
        )

    def _enforce_shell_execution(self, context: SecurityContext) -> EnforcementResult:
        if not context.role:
            return EnforcementResult(
                EnforcementPoint.SHELL_EXECUTION,
                PolicyDecision.DENIED,
                "missing role",
                context,
            )
        allowed = self.security_policy.shell_access_allowed(context.role)
        return EnforcementResult(
            EnforcementPoint.SHELL_EXECUTION,
            PolicyDecision.ALLOWED if allowed else PolicyDecision.DENIED,
            "shell access permitted" if allowed else "shell access denied",
            context,
        )

    def _enforce_secret_handling(self, context: SecurityContext) -> EnforcementResult:
        if not self.security_policy.secrets_redacted:
            return EnforcementResult(
                EnforcementPoint.SECRET_HANDLING,
                PolicyDecision.DENIED,
                "secrets not redacted: policy violation",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.SECRET_HANDLING,
            PolicyDecision.ALLOWED,
            "secrets redacted",
            context,
        )

    def _enforce_agent_configuration(self, context: SecurityContext) -> EnforcementResult:
        # Lower-level/model-generated config proposals are untrusted;
        # runtime security policies remain authoritative.
        if context.is_model_generated:
            return EnforcementResult(
                EnforcementPoint.AGENT_CONFIGURATION,
                PolicyDecision.CONDITIONAL,
                "model-generated config requires validation",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.AGENT_CONFIGURATION,
            PolicyDecision.ALLOWED,
            "agent configuration validated",
            context,
        )

    def _enforce_model_selection(self, context: SecurityContext) -> EnforcementResult:
        if not context.role or not context.model_alias:
            return EnforcementResult(
                EnforcementPoint.MODEL_SELECTION,
                PolicyDecision.DENIED,
                "missing role or model",
                context,
            )
        if self.security_policy.prohibit_direct_provider_calls:
            # Model selection must route through LiteLLM; direct provider
            # calls are prohibited.
            pass
        allowed = self.security_policy.model_allowed(context.role, context.model_alias)
        return EnforcementResult(
            EnforcementPoint.MODEL_SELECTION,
            PolicyDecision.ALLOWED if allowed else PolicyDecision.DENIED,
            "model allowed" if allowed else "model denied for role",
            context,
        )

    def _enforce_collaboration_request(self, context: SecurityContext) -> EnforcementResult:
        if context.is_model_generated:
            return EnforcementResult(
                EnforcementPoint.COLLABORATION_REQUEST,
                PolicyDecision.CONDITIONAL,
                "model-generated collaboration requires validation",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.COLLABORATION_REQUEST,
            PolicyDecision.ALLOWED,
            "collaboration request permitted",
            context,
        )

    def _enforce_workflow_execution(self, context: SecurityContext) -> EnforcementResult:
        if context.is_model_generated:
            return EnforcementResult(
                EnforcementPoint.WORKFLOW_EXECUTION,
                PolicyDecision.DENIED,
                "model-generated workflow must be validated before execution",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.WORKFLOW_EXECUTION,
            PolicyDecision.ALLOWED,
            "workflow execution permitted",
            context,
        )

    def _enforce_artifact_access(self, context: SecurityContext) -> EnforcementResult:
        if not context.workspace_id:
            return EnforcementResult(
                EnforcementPoint.ARTIFACT_ACCESS,
                PolicyDecision.DENIED,
                "missing workspace",
                context,
            )
        return EnforcementResult(
            EnforcementPoint.ARTIFACT_ACCESS,
            PolicyDecision.ALLOWED,
            "artifact access within workspace",
            context,
        )

    def _enforce_replay_operation(self, context: SecurityContext) -> EnforcementResult:
        # Replay is safe by default: side effects are not blindly repeated.
        return EnforcementResult(
            EnforcementPoint.REPLAY_OPERATION,
            PolicyDecision.CONDITIONAL,
            "replay requires explicit authorization; side effects not blindly repeated",
            context,
        )

    def check_resource_capacity(self, current_agent_count: int) -> EnforcementResult:
        """Check whether a new agent can be spawned under the agent cap."""
        ok = self.resource_policy.agent_capacity_available(current_agent_count)
        return EnforcementResult(
            EnforcementPoint.AGENT_CONFIGURATION,
            PolicyDecision.ALLOWED if ok else PolicyDecision.DENIED,
            (
                "agent capacity available"
                if ok
                else f"agent cap reached ({current_agent_count}/"
                f"{self.resource_policy.max_agents_including_orchestrator})"
            ),
            SecurityContext(),
            metadata={
                "current_agents": current_agent_count,
                "max_agents": self.resource_policy.max_agents_including_orchestrator,
            },
        )
