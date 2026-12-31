"""ARRC Next-Generation (NG1) engineering foundation.

This package establishes the architectural foundation for ARRC's evolution
into an autonomous collective software engineering system. It provides:

- Strongly-typed shared identifiers (:mod:`arrc.engineering.identifiers`)
- Shared engineering data contracts (:mod:`arrc.engineering.data_models`)
- A shared typed event architecture (:mod:`arrc.engineering.events`)
- Explicit contracts for the nine NG1 subsystems
  (:mod:`arrc.engineering.contracts`)
- Lifecycle stages and an explicit ownership matrix
  (:mod:`arrc.engineering.lifecycle`)
- Security and resource governance enforcement contracts
  (:mod:`arrc.engineering.governance`)
- Persistence and migration strategy (:mod:`arrc.engineering.persistence`)
- A performance baseline methodology (:mod:`arrc.engineering.performance`)

Design principles:
- The existing ARRC Core Orchestrator remains the central execution and
  coordination authority. No second Orchestrator, MCP server, or inference
  gateway is introduced.
- LiteLLM remains the sole inference gateway ($0 inference policy).
- PermissionService and ResourceGovernor remain authoritative controls.
- No Docker or Kubernetes.
- All models are plain dataclasses with validation; no external dependency.

The nine subsystems (IES, AWE, PIS, ACTIS, ACS, M-Ma'ed, EWIS, CEFS, ELRS)
are *contracted* here, not fully implemented. Prompt 2 completes integration
and hardening.
"""

from __future__ import annotations

__version__ = "1.0.0-ng1"

from arrc.engineering.contracts import (  # noqa: F401
    ALL_SUBSYSTEM_CONTRACTS,
    SubsystemContract,
    SUBSYSTEM_SHORT_NAMES,
    IES_CONTRACT,
    AWE_CONTRACT,
    PIS_CONTRACT,
    ACTIS_CONTRACT,
    ACS_CONTRACT,
    MMAED_CONTRACT,
    EWIS_CONTRACT,
    CEFS_CONTRACT,
    ELRS_CONTRACT,
)
from arrc.engineering.data_models import (  # noqa: F401
    EngineeringSpecification,
    WorkflowGraph,
    AgentConfiguration,
    AgentConfigurationSnapshot,
    EngineeringTeam,
    VerificationRun,
    ExecutionEvent,
    ExecutionSession,
)
from arrc.engineering.events import (  # noqa: F401
    EventEnvelope,
    EventCategory,
    new_event,
    EventEnvelopeAdapter,
)
from arrc.engineering.identifiers import (  # noqa: F401
    EngineeringID,
    ProjectID,
    ObjectiveID,
    SpecificationID,
    WorkflowID,
    TaskID,
    TeamID,
    AgentID,
    AgentConfigurationID,
    ConfigurationSnapshotID,
    CapabilityID,
    ToolID,
    WorkspaceID,
    ChangeSetID,
    VerificationRunID,
    VerificationPlanID,
    QualityGateID,
    VerificationEvidenceID,
    ExecutionSessionID,
    ExecutionEventID,
    SessionID,
    CheckpointID,
    ArtifactID,
    new_id,
)
from arrc.engineering.lifecycle import (  # noqa: F401
    OWNERSHIP_MATRIX,
    COMPONENT_RESPONSIBILITIES,
    validate_assignment,
    audit_assignments,
    unauthorized_assignments,
    MAX_AGENTS_INCLUDING_ORCHESTRATOR,
    MAX_WORKER_AGENTS,
    ObjectiveLifecycle,
    AgentLifecycle,
    WorkspaceLifecycle,
)
from arrc.engineering.governance import (  # noqa: F401
    SecurityPolicy,
    ResourcePolicy,
    SecurityContext,
    EnforcementPoint,
    PolicyDecision,
    EnforcementResult,
    GovernanceEngine,
)
from arrc.engineering.persistence import (  # noqa: F401
    PersistencePlan,
    PlannedMigration,
    default_persistence_plan,
    tier_for,
    PERSISTENCE_OWNERSHIP,
    MIGRATION_PRINCIPLES,
)
from arrc.engineering.performance import (  # noqa: F401
    TargetEnvironment,
    Measurement,
    BenchmarkResult,
    BenchmarkRunner,
    MEASUREMENT_DIMENSIONS,
)

__all__ = [
    "__version__",
]
