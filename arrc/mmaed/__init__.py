"""M-Ma'ed — Collective Engineering System (NG4 Prompt 1).

M-Ma'ed is ARRC's collaboration layer that gives independently configured
agents a shared understanding of the engineering objective and their
responsibilities within it.

M-Ma'ed is an internal subsystem of ARRC Core. It is NOT another orchestrator,
MCP server, or independent agent runtime.

The existing Orchestrator remains the execution authority. AgentRuntime remains
responsible for agent execution. No second task scheduler is created.

M-Ma'ed comprises:
- CollectiveEngineeringSession — shared objective + team container
- SharedEngineeringContext — controlled, relevance-based context access
- TaskOwnership — explicit responsibility tracking on AWE workflow nodes
- CollectiveMessage / CommunicationProtocol — typed agent communication
- DecisionRecord — collective technical decision management
- TeamProgressSummary — progress derived from actual execution evidence
- CoordinationIntelligence — coordination problem detection and signals
- FailureRecovery — agent failure handoff with context preservation
- MMStore — SQLite persistence (additive migrations v42+)
- MMEventEmitter — observability event emission via EventRecorder
- MMOrchestratorAdapter — Orchestrator-facing integration layer

M-Ma'ed does not spawn agents, execute tasks, or own workflow definitions.
It coordinates, tracks, and reports — the Orchestrator authorizes changes.

Subsystem: ``mmaed`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.mmaed.communication import (
    CollectiveMessage,
    MessageAudience,
    MessageCategory,
    CommunicationProtocol,
)
from arrc.mmaed.context import (
    SharedEngineeringContext,
    ContextAccessLevel,
    ContextUpdate,
)
from arrc.mmaed.coordination import (
    CoordinationIntelligence,
    CoordinationSignal,
    CoordinationIssue,
)
from arrc.mmaed.decision import DecisionRecord, DecisionStatus
from arrc.mmaed.events import MMEventEmitter
from arrc.mmaed.integration import MMOrchestratorAdapter
from arrc.mmaed.ownership import (
    TaskOwnership,
    OwnershipState,
    OwnershipRecord,
)
from arrc.mmaed.progress import (
    ContributionRecord,
    TeamProgressSummary,
    ProgressMetric,
)
from arrc.mmaed.recovery import (
    FailureRecovery,
    HandoffRecord,
    RecoveryStatus,
)
from arrc.mmaed.session import (
    CollectiveEngineeringSession,
    SessionStatus,
    SessionMember,
    TaskAssignment,
)
from arrc.mmaed.store import MMStore, MM_SCHEMA_VERSION

__version__ = "1.0.0-ng4-p1"

__all__ = [
    "__version__",
    "MMStore",
    "MM_SCHEMA_VERSION",
    "MMOrchestratorAdapter",
    "MMEventEmitter",
    "CollectiveEngineeringSession",
    "SessionStatus",
    "SessionMember",
    "TaskAssignment",
    "SharedEngineeringContext",
    "ContextAccessLevel",
    "ContextUpdate",
    "TaskOwnership",
    "OwnershipState",
    "OwnershipRecord",
    "CollectiveMessage",
    "MessageCategory",
    "MessageAudience",
    "CommunicationProtocol",
    "DecisionRecord",
    "DecisionStatus",
    "ContributionRecord",
    "TeamProgressSummary",
    "ProgressMetric",
    "CoordinationIntelligence",
    "CoordinationSignal",
    "CoordinationIssue",
    "FailureRecovery",
    "HandoffRecord",
    "RecoveryStatus",
]
