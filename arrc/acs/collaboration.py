"""Agent Configuration System — Collaboration and Autonomy Configuration.

Defines collaboration mode, autonomy levels, execution policies, and resource
allocation requests for agents.

ResourceConfiguration is a REQUEST, not a grant. ResourceGovernor remains
authoritative - agent configurations may request resources but cannot override
runtime resource limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class CollaborationMode(str, Enum):
    """How an agent collaborates with other agents."""

    INDEPENDENT = "independent"       # works alone, reports results
    COORDINATED = "coordinated"       # shares context with team
    COLLABORATIVE = "collaborative"   # active peer-to-peer collaboration
    PEER_REVIEW = "peer_review"       # work reviewed by peer agents


class AutonomyLevel(str, Enum):
    """Autonomy levels for an agent.

    Defines what decisions an agent may make autonomously. An agent may
    NOT grant itself new permissions, alter acceptance criteria, authorize
    irreversible actions, bypass execution policy, or silently expand its
    assigned scope.
    """

    ADVISORY = "advisory"           # recommends, human executes
    SUPERVISED = "supervised"       # executes with human/approval gates
    DELEGATED = "delegated"         # executes within scope, reports outcomes
    AUTONOMOUS_WITHIN_SCOPE = "autonomous_within_scope"  # reversible, in-scope decisions


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class CollaborationConfiguration:
    """Collaboration configuration for an agent."""

    mode: CollaborationMode = CollaborationMode.INDEPENDENT
    shared_context_access: bool = False
    communication_permissions: list[str] = field(default_factory=list)
    dependency_awareness: bool = True
    reporting_requirements: list[str] = field(default_factory=list)
    contribution_format: Optional[str] = None
    escalation_conditions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "shared_context_access": self.shared_context_access,
            "communication_permissions": self.communication_permissions,
            "dependency_awareness": self.dependency_awareness,
            "reporting_requirements": self.reporting_requirements,
            "contribution_format": self.contribution_format,
            "escalation_conditions": self.escalation_conditions,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CollaborationConfiguration":
        return cls(
            mode=CollaborationMode(data.get("mode", "independent")),
            shared_context_access=data.get("shared_context_access", False),
            communication_permissions=list(
                data.get("communication_permissions", [])
            ),
            dependency_awareness=data.get("dependency_awareness", True),
            reporting_requirements=list(
                data.get("reporting_requirements", [])
            ),
            contribution_format=data.get("contribution_format"),
            escalation_conditions=list(
                data.get("escalation_conditions", [])
            ),
        )


@dataclass
class AutonomyConfiguration:
    """Autonomy and execution policy configuration."""

    level: AutonomyLevel = AutonomyLevel.SUPERVISED
    reversible_decisions_only: bool = True
    scope_locked: bool = True                # cannot silently expand scope
    require_approval_for: list[str] = field(default_factory=list)
    # e.g. ["irreversible_actions", "scope_changes", "permission_changes"]
    max_concurrent_executions: int = 1
    execution_timeout_seconds: float = 300.0
    max_retries: int = 3
    retry_policy: dict[str, Any] = field(default_factory=dict)
    checkpoint_policy: str = "on_completion" # none / on_completion / on_milestone
    reporting_frequency: str = "per_task"    # none / per_task / per_milestone / continuous

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level.value,
            "reversible_decisions_only": self.reversible_decisions_only,
            "scope_locked": self.scope_locked,
            "require_approval_for": self.require_approval_for,
            "max_concurrent_executions": self.max_concurrent_executions,
            "execution_timeout_seconds": self.execution_timeout_seconds,
            "max_retries": self.max_retries,
            "retry_policy": self.retry_policy,
            "checkpoint_policy": self.checkpoint_policy,
            "reporting_frequency": self.reporting_frequency,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AutonomyConfiguration":
        return cls(
            level=AutonomyLevel(data.get("level", "supervised")),
            reversible_decisions_only=data.get(
                "reversible_decisions_only", True
            ),
            scope_locked=data.get("scope_locked", True),
            require_approval_for=list(
                data.get("require_approval_for", [])
            ),
            max_concurrent_executions=data.get(
                "max_concurrent_executions", 1
            ),
            execution_timeout_seconds=data.get(
                "execution_timeout_seconds", 300.0
            ),
            max_retries=data.get("max_retries", 3),
            retry_policy=data.get("retry_policy", {}),
            checkpoint_policy=data.get("checkpoint_policy", "on_completion"),
            reporting_frequency=data.get(
                "reporting_frequency", "per_task"
            ),
        )


@dataclass
class ResourceConfiguration:
    """Resource configuration for an agent.

    These are REQUESTS, not grants. ResourceGovernor remains authoritative.
    Agent configurations may request resources but cannot override runtime
    resource limits.
    """

    max_concurrent_executions: int = 1
    estimated_token_budget: Optional[int] = None
    context_budget: int = 8000
    execution_timeout_seconds: float = 300.0
    priority: int = 50                       # 0-100, higher = more priority
    resource_class: str = "standard"         # standard / elevated / premium
    memory_limit_mb: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_concurrent_executions": self.max_concurrent_executions,
            "estimated_token_budget": self.estimated_token_budget,
            "context_budget": self.context_budget,
            "execution_timeout_seconds": self.execution_timeout_seconds,
            "priority": self.priority,
            "resource_class": self.resource_class,
            "memory_limit_mb": self.memory_limit_mb,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResourceConfiguration":
        return cls(
            max_concurrent_executions=data.get(
                "max_concurrent_executions", 1
            ),
            estimated_token_budget=data.get("estimated_token_budget"),
            context_budget=data.get("context_budget", 8000),
            execution_timeout_seconds=data.get(
                "execution_timeout_seconds", 300.0
            ),
            priority=data.get("priority", 50),
            resource_class=data.get("resource_class", "standard"),
            memory_limit_mb=data.get("memory_limit_mb"),
        )


# ---------------------------------------------------------------------------
# Configuration Validator
# ---------------------------------------------------------------------------


@dataclass
class ValidationResult:
    """Result of validating an agent configuration."""

    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocked_reason: Optional[str] = None


class ConfigurationValidator:
    """Validates agent configurations against ACTIS, ResourceGovernor,
    and permission constraints.

    Validation is deterministic and does not require model inference.
    """

    def __init__(
        self,
        capability_registry: Optional[Any] = None,
        tool_registry: Optional[Any] = None,
        resource_governor: Optional[Any] = None,
        permission_service: Optional[Any] = None,
        max_agents_including_orchestrator: int = 7,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry
        self.resource_governor = resource_governor
        self.permission_service = permission_service
        self.max_agents_including_orchestrator = max_agents_including_orchestrator

    def validate_configuration(
        self,
        config: Any,  # AgentConfiguration
    ) -> ValidationResult:
        """Validate an agent configuration against all constraints."""
        errors: list[str] = []
        warnings: list[str] = []

        # Required identity fields
        if not config.configuration_id:
            errors.append("configuration_id is required")
        if not config.role:
            errors.append("role is required")

        # Capabilities must be registered in ACTIS
        if self.capability_registry is not None:
            for cap in config.required_capabilities:
                cap_def = self.capability_registry.get(cap.capability_id)
                if cap_def is None:
                    errors.append(
                        f"Capability {cap.capability_id} not registered in ACTIS"
                    )
                elif not cap_def.availability_status.is_executable():
                    errors.append(
                        f"Capability {cap.capability_id} not executable "
                        f"(status: {cap_def.availability_status.value})"
                    )

        # Tools must be registered in ACTIS
        if self.tool_registry is not None:
            for tool in config.assigned_tools:
                tool_def = self.tool_registry.get(tool.tool_id)
                if tool_def is None:
                    errors.append(f"Tool {tool.tool_id} not registered in ACTIS")
                elif tool_def.availability not in ("available",):
                    errors.append(
                        f"Tool {tool.tool_id} not available "
                        f"(status: {tool_def.availability})"
                    )

        # Resource limits
        if self.resource_governor is not None:
            if config.resources.max_concurrent_executions < 1:
                errors.append("max_concurrent_executions must be >= 1")
            if config.resources.context_budget < 100:
                errors.append("context_budget must be >= 100 tokens")

        # Autonomy policy
        if config.autonomy.level == "autonomous_within_scope":
            if not config.autonomy.scope_locked:
                warnings.append(
                    "Autonomous agent should have scope_locked enabled"
                )
            if "irreversible_actions" not in config.autonomy.require_approval_for:
                warnings.append(
                    "Autonomous agent should require approval for "
                    "irreversible actions"
                )

        blocked = len(errors) > 0

        return ValidationResult(
            valid=not blocked,
            errors=errors,
            warnings=warnings,
            blocked_reason=errors[0] if errors else None,
        )

    def validate_team(
        self,
        team_configs: list[Any],  # list[AgentConfiguration]
    ) -> ValidationResult:
        """Validate a team of agent configurations."""
        all_errors: list[str] = []
        all_warnings: list[str] = []

        agent_ids: set[str] = set()
        for config in team_configs:
            result = self.validate_configuration(config)
            all_errors.extend(result.errors)
            all_warnings.extend(result.warnings)

            if config.agent_id:
                if config.agent_id in agent_ids:
                    errors.append(f"Duplicate agent_id: {config.agent_id}")
                agent_ids.add(config.agent_id)

        # Check total worker count against cap
        if len(team_configs) >= self.max_agents_including_orchestrator:
            all_errors.append(
                f"Team has {len(team_configs)} workers, exceeding cap of "
                f"{self.max_agents_including_orchestrator - 1} workers"
            )

        return ValidationResult(
            valid=len(all_errors) == 0,
            errors=all_errors,
            warnings=all_warnings,
        )