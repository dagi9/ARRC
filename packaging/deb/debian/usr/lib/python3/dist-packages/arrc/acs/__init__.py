"""Agent Configuration System (ACS) — NG3 Prompt 2.

ACS gives ARRC the ability to autonomously generate, configure, validate,
instantiate, manage, and evaluate specialized AI agents based on
engineering objectives and execution requirements.

ACS is an internal subsystem of ARRC Core. It is NOT another orchestrator,
MCP server, or independent agent runtime.

The existing Orchestrator remains the execution authority. AgentRuntime
remains responsible for agent execution.

ACS comprises:
- AgentConfiguration — strongly typed, versioned agent configuration
  (identity, role, model, capabilities, tools, context, collaboration,
  autonomy, resources)
- AgentTemplate / RoleProfile — reusable, versioned templates and role
  definitions
- AgentGenerationEngine — autonomous agent team generation from workflows
- ModelSelectionEngine — model compatibility evaluation via LiteLLM catalog
- CapabilityToolResolver — capability/tool resolution via ACTIS
- ContextBuilder — bounded context assembly using PIS intelligence
- CollaborationConfiguration / AutonomyConfiguration / ResourceConfiguration
  — collaboration, autonomy, and resource controls
- ConfigurationValidator — deterministic validation against ACTIS,
  PermissionService, ResourceGovernor
- AgentConfigurationSnapshot — immutable execution snapshots
- AgentLifecycleManager / AgentLifecycleRecord — agent lifecycle tracking
- AgentEvaluator — evidence-based agent evaluation
- ACSStore — SQLite persistence (additive migrations v41+)
- ACSEventEmitter — observability event emission via EventRecorder
- ACSRuntimeAdapter — Orchestrator/AgentRuntime integration

ACS does not spawn agents itself — it produces configuration snapshots
that the Orchestrator/AgentRuntime use for instantiation.

Subsystem: ``acs`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.acs.collaboration import (
    AutonomyConfiguration,
    CollaborationConfiguration,
    ConfigurationValidator,
    ResourceConfiguration,
    ValidationResult,
)
from arrc.acs.config_model import (
    AgentConfiguration,
    CapabilityAssignment,
    ModelConfiguration,
    ToolAssignment,
)
from arrc.acs.evaluation import (
    AgentEvaluation,
    AgentEvaluator,
    EvaluationOutcome,
    EvaluationSignal,
    agent_evaluator,
)
from arrc.acs.events import ACSEventEmitter
from arrc.acs.generation import (
    AgentGenerationEngine,
    AgentSpecification,
    TeamComposition,
)
from arrc.acs.integration import ACSRuntimeAdapter
from arrc.acs.lifecycle import (
    AgentLifecycleManager,
    AgentLifecycleRecord,
    AgentLifecycleState,
    lifecycle_manager,
)
from arrc.acs.model_selection import (
    ModelCompatibilityResult,
    ModelCompatibilityStatus,
    ModelSelectionEngine,
    default_model_selector,
)
from arrc.acs.store import ACSStore, ACS_SCHEMA_VERSION
from arrc.acs.snapshots import (
    AgentConfigurationSnapshot,
    ConfigurationSnapshotRegistry,
    snapshot_registry,
)
from arrc.acs.templates import (
    AgentTemplate,
    RoleProfile,
    RoleProfileStatus,
    TemplateLifecycle,
    TemplateRegistry,
    RoleProfileRegistry,
    template_registry,
    role_profile_registry,
)

__version__ = "1.0.0-ng3-p2"

__all__ = [
    "__version__",
    "ACSStore",
    "ACS_SCHEMA_VERSION",
    "ACSRuntimeAdapter",
    "ACSEventEmitter",
    "AgentGenerationEngine",
    "AgentSpecification",
    "TeamComposition",
    "AgentConfiguration",
    "AgentConfigurationSnapshot",
    "CapabilityAssignment",
    "ToolAssignment",
    "ModelConfiguration",
    "ResourceConfiguration",
    "CollaborationConfiguration",
    "AutonomyConfiguration",
    "ConfigurationValidator",
    "ValidationResult",
    "AgentLifecycleManager",
    "AgentLifecycleRecord",
    "AgentLifecycleState",
    "AgentEvaluator",
    "AgentEvaluation",
    "EvaluationOutcome",
    "EvaluationSignal",
    "ModelSelectionEngine",
    "ModelCompatibilityResult",
    "ModelCompatibilityStatus",
    "default_model_selector",
    "AgentTemplate",
    "RoleProfile",
    "RoleProfileStatus",
    "TemplateLifecycle",
    "TemplateRegistry",
    "RoleProfileRegistry",
    "snapshot_registry",
    "lifecycle_manager",
    "agent_evaluator",
    "default_model_selector",
    "template_registry",
    "role_profile_registry",
]