"""Agent Configuration System — Agent Configuration Model.

Strongly typed, versioned configuration model for ARRC agents.

An AgentConfiguration defines what an agent is, what it can do, which
model it uses, what tools and capabilities it has access to, what
permissions it holds, how much autonomy it has, and what resources it
may consume. Configurations are versioned and immutable once snapshotted
for execution.

Security boundaries:
- Role defines responsibility, NOT capabilities. Capabilities must be
  explicitly registered in ACTIS and explicitly assigned.
- Tool assignments must reference ACTIS-registered tools.
- Model selection uses the actual LiteLLM model catalog.
- Resource allocation requests are subject to ResourceGovernor limits.
- Autonomy levels define what decisions an agent may make autonomously;
  agents cannot grant themselves new permissions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ConfigurationLifecycle(str, Enum):
    """Lifecycle states for an agent configuration."""

    PROPOSED = "proposed"        # created but not yet validated
    VALIDATED = "validated"      # passed validation against ACTIS/resources
    SNAPSHOTTED = "snapshotted"  # immutable snapshot created for execution
    ACTIVE = "active"            # currently assigned to a running agent
    RETIRED = "retired"          # no longer used for new agents
    REJECTED = "rejected"        # failed validation, not usable
    DEPRECATED = "deprecated"    # retained but not for new assignments


class AutonomyLevel(str, Enum):
    """Explicit autonomy levels for an agent.

    Defines what decisions an agent may make autonomously. An agent may
    NOT grant itself new permissions, alter acceptance criteria, authorize
    irreversible actions, bypass execution policy, or silently expand its
    assigned scope.
    """

    ADVISORY = "advisory"           # recommends, human executes
    SUPERVISED = "supervised"       # executes with human/approval gates
    DELEGATED = "delegated"         # executes within scope, reports outcomes
    AUTONOMOUS_WITHIN_SCOPE = "autonomous_within_scope"  # reversible, in-scope decisions


class ModelSelectionStrategy(str, Enum):
    """How a model is selected for an agent."""

    CATALOG_DEFAULT = "catalog_default"      # use catalog default for role
    TASK_OPTIMIZED = "task_optimized"        # selected for task characteristics
    COST_OPTIMIZED = "cost_optimized"        # lowest cost meeting requirements
    PERFORMANCE_OPTIMIZED = "performance_optimized"  # best performance
    SPECIFIED = "specified"                  # explicitly specified model alias


class CollaborationMode(str, Enum):
    """Collaboration mode for an agent."""

    INDEPENDENT = "independent"              # works alone, reports results
    COORDINATED = "coordinated"              # shares context with team
    COLLABORATIVE = "collaborative"          # active peer-to-peer collaboration
    PEER_REVIEW = "peer_review"              # work reviewed by peer agents


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class ModelConfiguration:
    """Model selection and inference configuration for an agent."""

    provider: str = "litellm"                # must be "litellm" (sole gateway)
    model_alias: str = "default"             # alias from model catalog
    model_requirements: dict[str, Any] = field(default_factory=dict)
    # e.g. {"supports_tools": true, "supports_structured_output": true,
    #      "context_window": 128000}
    reasoning_config: dict[str, Any] = field(default_factory=dict)
    # e.g. {"effort": "high", "summary": "auto"}
    generation_params: dict[str, Any] = field(default_factory=dict)
    # e.g. {"temperature": 0.2, "top_p": 0.9}
    timeout_seconds: float = 120.0
    inference_budget: Optional[float] = None  # optional token/cost budget
    selection_strategy: ModelSelectionStrategy = ModelSelectionStrategy.CATALOG_DEFAULT
    fallback_allowed: bool = False           # fallback to another compatible model
    fallback_models: list[str] = field(default_factory=list)


@dataclass
class CapabilityAssignment:
    """A capability assigned to an agent."""

    capability_id: str
    capability_name: str
    required: bool = True
    arguments: dict[str, Any] = field(default_factory=dict)
    # Tool-specific configuration overrides for this capability


@dataclass
class CapabilityAssignment:
    """A capability assigned to an agent."""

    capability_id: str
    capability_name: str
    required: bool = True
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolAssignment:
    """A tool assigned to an agent."""

    tool_id: str
    tool_name: str
    configuration: dict[str, Any] = field(default_factory=dict)
    # Tool-specific runtime configuration
    permission_scope: str = "scoped"         # scoped / full (scoped default)


@dataclass
class ContextConfiguration:
    """Context configuration for an agent - what information it receives."""

    include_task_specification: bool = True
    include_project_intelligence: bool = True
    include_engineering_knowledge: bool = True
    include_architecture_context: bool = True
    include_dependency_outputs: bool = True
    include_shared_team_context: bool = False
    include_prior_execution_evidence: bool = True
    context_budget: int = 8000               # max tokens
    retrieval_strategy: str = "targeted"     # targeted / full / summary


@dataclass
class CollaborationConfiguration:
    """Collaboration configuration for an agent."""

    mode: CollaborationMode = CollaborationMode.INDEPENDENT
    shared_context_access: bool = False
    communication_permissions: list[str] = field(default_factory=list)
    # e.g. ["team_channel", "direct_messages"]
    dependency_awareness: bool = True
    reporting_requirements: list[str] = field(default_factory=list)
    # e.g. ["progress_updates", "blocker_notifications", "completion_reports"]
    contribution_format: Optional[str] = None
    escalation_conditions: list[str] = field(default_factory=list)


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


@dataclass
class ResourceConfiguration:
    """Resource configuration for an agent.

    These are requests, not grants. ResourceGovernor remains authoritative.
    """

    max_concurrent_executions: int = 1
    estimated_token_budget: Optional[int] = None
    context_budget: int = 8000
    execution_timeout_seconds: float = 300.0
    priority: int = 50                       # 0-100, higher = more priority
    resource_class: str = "standard"         # standard / elevated / premium
    memory_limit_mb: Optional[int] = None


@dataclass
class AgentConfiguration:
    """Strongly typed, versioned agent configuration.

    Defines what an agent is, what it can do, which model it uses, what
    tools and capabilities it has access to, what permissions it holds,
    how much autonomy it has, and what resources it may consume.

    Configurations are versioned. Once snapshotted for execution, they
    are immutable - changes to a template or configuration do not affect
    already-running agents.
    """

    configuration_id: str
    agent_id: Optional[str] = None           # assigned at instantiation
    display_name: str = ""
    description: str = ""
    specialization: str = ""
    version: str = "1.0.0"
    originating_template: Optional[str] = None
    created_at: str = field(default_factory=_now)

    # Role
    role: str = "builder"
    role_profile: Optional[str] = None       # references an approved template
    role_responsibilities: list[str] = field(default_factory=list)

    # Model
    model: ModelConfiguration = field(default_factory=ModelConfiguration)

    # Capabilities and tools (must be registered in ACTIS)
    required_capabilities: list[CapabilityAssignment] = field(default_factory=list)
    optional_capabilities: list[CapabilityAssignment] = field(default_factory=list)
    assigned_tools: list[ToolAssignment] = field(default_factory=list)
    tool_access: list[str] = field(default_factory=list)
    permission_profile: dict[str, Any] = field(default_factory=dict)

    # Context
    context: ContextConfiguration = field(default_factory=ContextConfiguration)

    # Collaboration
    collaboration: CollaborationConfiguration = field(default_factory=CollaborationConfiguration)

    # Autonomy
    autonomy: AutonomyConfiguration = field(default_factory=AutonomyConfiguration)

    # Resources
    resources: ResourceConfiguration = field(default_factory=ResourceConfiguration)

    # Validation and lifecycle
    validation_status: str = "pending"       # pending / validated / invalid / blocked
    validation_errors: list[str] = field(default_factory=list)
    lifecycle_state: ConfigurationLifecycle = ConfigurationLifecycle.PROPOSED

    # Metadata
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "configuration_id": self.configuration_id,
            "agent_id": self.agent_id,
            "display_name": self.display_name,
            "description": self.description,
            "specialization": self.specialization,
            "version": self.version,
            "originating_template": self.originating_template,
            "created_at": self.created_at,
            "role": self.role,
            "role_profile": self.role_profile,
            "role_responsibilities": self.role_responsibilities,
            "model": {
                "provider": self.model.provider,
                "model_alias": self.model.model_alias,
                "model_requirements": self.model.model_requirements,
                "reasoning_config": self.model.reasoning_config,
                "generation_params": self.model.generation_params,
                "timeout_seconds": self.model.timeout_seconds,
                "inference_budget": self.model.inference_budget,
                "selection_strategy": self.model.selection_strategy.value,
                "fallback_allowed": self.model.fallback_allowed,
                "fallback_models": self.model.fallback_models,
            },
            "required_capabilities": [
                {
                    "capability_id": c.capability_id,
                    "capability_name": c.capability_name,
                    "required": c.required,
                    "arguments": c.arguments,
                }
                for c in self.required_capabilities
            ],
            "optional_capabilities": [
                {
                    "capability_id": c.capability_id,
                    "capability_name": c.capability_name,
                    "required": c.required,
                    "arguments": c.arguments,
                }
                for c in self.optional_capabilities
            ],
            "assigned_tools": [
                {
                    "tool_id": t.tool_id,
                    "tool_name": t.tool_name,
                    "configuration": t.configuration,
                    "permission_scope": t.permission_scope,
                }
                for t in self.assigned_tools
            ],
            "tool_access": self.tool_access,
            "permission_profile": self.permission_profile,
            "context": {
                "include_task_specification": self.context.include_task_specification,
                "include_project_intelligence": self.context.include_project_intelligence,
                "include_engineering_knowledge": self.context.include_engineering_knowledge,
                "include_architecture_context": self.context.include_architecture_context,
                "include_dependency_outputs": self.context.include_dependency_outputs,
                "include_shared_team_context": self.context.include_shared_team_context,
                "include_prior_execution_evidence": self.context.include_prior_execution_evidence,
                "context_budget": self.context.context_budget,
                "retrieval_strategy": self.context.retrieval_strategy,
            },
            "collaboration": {
                "mode": self.collaboration.mode.value,
                "shared_context_access": self.collaboration.shared_context_access,
                "communication_permissions": self.collaboration.communication_permissions,
                "dependency_awareness": self.collaboration.dependency_awareness,
                "reporting_requirements": self.collaboration.reporting_requirements,
                "contribution_format": self.collaboration.contribution_format,
                "escalation_conditions": self.collaboration.escalation_conditions,
            },
            "autonomy": {
                "level": self.autonomy.level.value,
                "reversible_decisions_only": self.autonomy.reversible_decisions_only,
                "scope_locked": self.autonomy.scope_locked,
                "require_approval_for": self.autonomy.require_approval_for,
                "max_concurrent_executions": self.autonomy.max_concurrent_executions,
                "execution_timeout_seconds": self.autonomy.execution_timeout_seconds,
                "max_retries": self.autonomy.max_retries,
                "retry_policy": self.autonomy.retry_policy,
                "checkpoint_policy": self.autonomy.checkpoint_policy,
                "reporting_frequency": self.autonomy.reporting_frequency,
            },
            "resources": {
                "max_concurrent_executions": self.resources.max_concurrent_executions,
                "estimated_token_budget": self.resources.estimated_token_budget,
                "context_budget": self.resources.context_budget,
                "execution_timeout_seconds": self.resources.execution_timeout_seconds,
                "priority": self.resources.priority,
                "resource_class": self.resources.resource_class,
                "memory_limit_mb": self.resources.memory_limit_mb,
            },
            "validation_status": self.validation_status,
            "validation_errors": self.validation_errors,
            "lifecycle_state": self.lifecycle_state.value,
            "metadata": self.metadata,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfiguration":
        model_data = data.get("model", {})
        model = ModelConfiguration(
            provider=model_data.get("provider", "litellm"),
            model_alias=model_data.get("model_alias", "default"),
            model_requirements=model_data.get("model_requirements", {}),
            reasoning_config=model_data.get("reasoning_config", {}),
            generation_params=model_data.get("generation_params", {}),
            timeout_seconds=model_data.get("timeout_seconds", 120.0),
            inference_budget=model_data.get("inference_budget"),
            selection_strategy=ModelSelectionStrategy(
                model_data.get("selection_strategy", "catalog_default")
            ),
            fallback_allowed=model_data.get("fallback_allowed", False),
            fallback_models=model_data.get("fallback_models", []),
        )

        context_data = data.get("context", {})
        context = ContextConfiguration(
            include_task_specification=context_data.get(
                "include_task_specification", True
            ),
            include_project_intelligence=context_data.get(
                "include_project_intelligence", True
            ),
            include_engineering_knowledge=context_data.get(
                "include_engineering_knowledge", True
            ),
            include_architecture_context=context_data.get(
                "include_architecture_context", True
            ),
            include_dependency_outputs=context_data.get(
                "include_dependency_outputs", True
            ),
            include_shared_team_context=context_data.get(
                "include_shared_team_context", False
            ),
            include_prior_execution_evidence=context_data.get(
                "include_prior_execution_evidence", True
            ),
            context_budget=context_data.get("context_budget", 8000),
            retrieval_strategy=context_data.get("retrieval_strategy", "targeted"),
        )

        collab_data = data.get("collaboration", {})
        collaboration = CollaborationConfiguration(
            mode=CollaborationMode(collab_data.get("mode", "independent")),
            shared_context_access=collab_data.get("shared_context_access", False),
            communication_permissions=list(
                collab_data.get("communication_permissions", [])
            ),
            dependency_awareness=collab_data.get("dependency_awareness", True),
            reporting_requirements=list(
                collab_data.get("reporting_requirements", [])
            ),
            contribution_format=collab_data.get("contribution_format"),
            escalation_conditions=list(
                collab_data.get("escalation_conditions", [])
            ),
        )

        autonomy_data = data.get("autonomy", {})
        autonomy = AutonomyConfiguration(
            level=AutonomyLevel(autonomy_data.get("level", "supervised")),
            reversible_decisions_only=autonomy_data.get(
                "reversible_decisions_only", True
            ),
            scope_locked=autonomy_data.get("scope_locked", True),
            require_approval_for=list(
                autonomy_data.get("require_approval_for", [])
            ),
            max_concurrent_executions=autonomy_data.get(
                "max_concurrent_executions", 1
            ),
            execution_timeout_seconds=autonomy_data.get(
                "execution_timeout_seconds", 300.0
            ),
            max_retries=autonomy_data.get("max_retries", 3),
            retry_policy=autonomy_data.get("retry_policy", {}),
            checkpoint_policy=autonomy_data.get("checkpoint_policy", "on_completion"),
            reporting_frequency=autonomy_data.get(
                "reporting_frequency", "per_task"
            ),
        )

        resources_data = data.get("resources", {})
        resources = ResourceConfiguration(
            max_concurrent_executions=resources_data.get(
                "max_concurrent_executions", 1
            ),
            estimated_token_budget=resources_data.get(
                "estimated_token_budget"
            ),
            context_budget=resources_data.get("context_budget", 8000),
            execution_timeout_seconds=resources_data.get(
                "execution_timeout_seconds", 300.0
            ),
            priority=resources_data.get("priority", 50),
            resource_class=resources_data.get("resource_class", "standard"),
            memory_limit_mb=resources_data.get("memory_limit_mb"),
        )

        return cls(
            configuration_id=data["configuration_id"],
            agent_id=data.get("agent_id"),
            display_name=data.get("display_name", ""),
            description=data.get("description", ""),
            specialization=data.get("specialization", ""),
            version=data.get("version", "1.0.0"),
            originating_template=data.get("originating_template"),
            created_at=data.get("created_at", _now()),
            role=data.get("role", "builder"),
            role_profile=data.get("role_profile"),
            role_responsibilities=list(data.get("role_responsibilities", [])),
            model=model,
            required_capabilities=[
                CapabilityAssignment(
                    capability_id=c["capability_id"],
                    capability_name=c.get("capability_name", ""),
                    required=c.get("required", True),
                    arguments=c.get("arguments", {}),
                )
                for c in data.get("required_capabilities", [])
            ],
            optional_capabilities=[
                CapabilityAssignment(
                    capability_id=c["capability_id"],
                    capability_name=c.get("capability_name", ""),
                    required=c.get("required", False),
                    arguments=c.get("arguments", {}),
                )
                for c in data.get("optional_capabilities", [])
            ],
            assigned_tools=[
                ToolAssignment(
                    tool_id=t["tool_id"],
                    tool_name=t["tool_name"],
                    configuration=t.get("configuration", {}),
                    permission_scope=t.get("permission_scope", "scoped"),
                )
                for t in data.get("assigned_tools", [])
            ],
            tool_access=list(data.get("tool_access", [])),
            permission_profile=data.get("permission_profile", {}),
            context=context,
            collaboration=collaboration,
            autonomy=autonomy,
            resources=resources,
            validation_status=data.get("validation_status", "pending"),
            validation_errors=list(data.get("validation_errors", [])),
            lifecycle_state=ConfigurationLifecycle(
                data.get("lifecycle_state", "proposed")
            ),
            metadata=data.get("metadata", {}),
            tags=list(data.get("tags", [])),
        )

    def is_validated(self) -> bool:
        return self.validation_status == "validated"

    def is_snapshotted(self) -> bool:
        return self.lifecycle_state == ConfigurationLifecycle.SNAPSHOTTED

    def is_active(self) -> bool:
        return self.lifecycle_state == ConfigurationLifecycle.ACTIVE

    def can_be_snapshotted(self) -> bool:
        return self.validation_status == "validated" and self.lifecycle_state in (
            ConfigurationLifecycle.VALIDATED,
            ConfigurationLifecycle.PROPOSED,
        )