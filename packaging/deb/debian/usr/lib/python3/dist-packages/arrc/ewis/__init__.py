"""EWIS — Engineering Workspace & Integration System (NG4 Prompt 2).

EWIS provides the controlled engineering environment in which ARRC agents
perform software development work. It manages workspaces, file ownership,
modifications, change sets, conflicts, integration, and rollback.

EWIS is an internal subsystem of ARRC Core. It is NOT another orchestrator,
MCP server, or independent agent runtime.

The existing Orchestrator remains the execution authority. AgentRuntime
remains responsible for agent execution. M-Ma'ed remains authoritative for
collective assignment coordination. EWIS remains authoritative for workspace
and change-set integrity.

EWIS comprises:
- Workspace — isolated engineering environment per agent/task
- WorkspaceManager — workspace provisioning, lifecycle, isolation
- ResourceOwnership — file and resource ownership with locking
- ChangeSet — captured modifications with diff validation
- ConflictDetector — pre-integration conflict detection
- IntegrationEngine — controlled change integration
- RollbackManager — safe rollback of integration operations
- EWStore — SQLite persistence (additive migrations v52+)
- EWEventEmitter — observability event emission via EventRecorder
- EWOrchestratorAdapter — Orchestrator/M-Ma'ed integration layer

Non-negotiable rules:
- No second Orchestrator, MCP server, or task scheduler
- M-Ma'ed remains authoritative for collective assignment coordination
- EWIS remains authoritative for workspace and change-set integrity
- Agents must not write directly into protected shared project files
  outside authorized workspace mechanisms
- Never automatically overwrite conflicting work
- Never silently discard agent changes
- All integration operations must be traceable
- No automatic Git commit or push
- Preserve the seven-agent limit

Subsystem: ``ewis`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.ewis.change_set import (
    ChangeSet,
    ChangeSetStatus,
    FileChange,
    ChangeType,
)
from arrc.ewis.conflict import (
    ConflictRecord,
    ConflictCategory,
    ConflictSeverity,
    ConflictStatus,
    ConflictDetector,
)
from arrc.ewis.events import EWEventEmitter
from arrc.ewis.integration import (
    IntegrationPlan,
    IntegrationStatus,
    IntegrationStrategy,
    IntegrationEngine,
)
from arrc.ewis.integration_adapter import EWOrchestratorAdapter
from arrc.ewis.isolation import (
    IsolationStrategy,
    WorkspaceIsolation,
)
from arrc.ewis.ownership import (
    ResourceOwnership,
    OwnershipRecord,
    OwnershipStatus,
    LockType,
)
from arrc.ewis.rollback import (
    RollbackRecord,
    RollbackStatus,
    RollbackManager,
)
from arrc.ewis.store import EWStore, EW_SCHEMA_VERSION
from arrc.ewis.workspace import (
    Workspace,
    WorkspaceStatus,
    WorkspaceType,
    WorkspaceManager,
)

__version__ = "1.0.0-ng4-p2"

__all__ = [
    "__version__",
    "EWStore",
    "EW_SCHEMA_VERSION",
    "EWOrchestratorAdapter",
    "EWEventEmitter",
    "Workspace",
    "WorkspaceStatus",
    "WorkspaceType",
    "WorkspaceManager",
    "IsolationStrategy",
    "WorkspaceIsolation",
    "ResourceOwnership",
    "OwnershipRecord",
    "OwnershipStatus",
    "LockType",
    "ChangeSet",
    "ChangeSetStatus",
    "FileChange",
    "ChangeType",
    "ConflictRecord",
    "ConflictCategory",
    "ConflictSeverity",
    "ConflictStatus",
    "ConflictDetector",
    "IntegrationPlan",
    "IntegrationStatus",
    "IntegrationStrategy",
    "IntegrationEngine",
    "RollbackRecord",
    "RollbackStatus",
    "RollbackManager",
]
