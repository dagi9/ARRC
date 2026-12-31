"""ELRS — Execution Event Model.

Canonical execution event model for durable, traceable engineering history.

All important events are traceable to their origin. Event schema versioning
is preserved for compatibility. Large artifacts and model conversations are
referenced, not stored inline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ExecutionEventID,
    ExecutionSessionID,
    ObjectiveID,
    ProjectID,
    TaskID,
    VerificationRunID,
    WorkflowID,
    WorkspaceID,
)


class EventCategory(str, Enum):
    """ELRS event categories (superset of NG1 categories)."""

    INTENT = "intent"
    WORKFLOW = "workflow"
    PROJECT_INTELLIGENCE = "project_intelligence"
    AGENT_CONFIGURATION = "agent_configuration"
    AGENT_LIFECYCLE = "agent_lifecycle"
    CAPABILITY_EXECUTION = "capability_execution"
    COLLABORATION = "collaboration"
    WORKSPACE = "workspace"
    INTEGRATION = "integration"
    VERIFICATION = "verification"
    RECOVERY = "recovery"
    EXECUTION_HISTORY = "execution_history"
    REPLAY = "replay"
    CHECKPOINT = "checkpoint"
    PROVENANCE = "provenance"

    @classmethod
    def all(cls) -> list[str]:
        return [c.value for c in cls]


class ExecutionEventType(str, Enum):
    """Canonical execution event types."""

    # Intent events
    OBJECTIVE_RECEIVED = "objective.received"
    SPECIFICATION_CREATED = "specification.created"
    SPECIFICATION_REVISED = "specification.revised"
    ACCEPTANCE_CRITERIA_UPDATED = "acceptance_criteria.updated"

    # Workflow events
    WORKFLOW_CREATED = "workflow.created"
    WORKFLOW_REVISED = "workflow.revised"
    WORKFLOW_NODE_STARTED = "workflow.node.started"
    WORKFLOW_NODE_COMPLETED = "workflow.node.completed"
    WORKFLOW_BRANCH_SELECTED = "workflow.branch.selected"
    WORKFLOW_BLOCKED = "workflow.blocked"
    WORKFLOW_ADAPTED = "workflow.adapted"

    # Agent events
    AGENT_CONFIGURED = "agent.configured"
    AGENT_INSTANTIATED = "agent.instantiated"
    AGENT_STARTED = "agent.started"
    AGENT_ACTIVITY_RECORDED = "agent.activity.recorded"
    AGENT_HANDED_OFF = "agent.handoff"
    AGENT_FAILED = "agent.failed"
    AGENT_TERMINATED = "agent.terminated"

    # Collaboration events
    COLLECTIVE_SESSION_CREATED = "collaboration.session.created"
    MESSAGE_EXCHANGED = "collaboration.message.exchanged"
    FINDING_PUBLISHED = "collaboration.finding.published"
    DECISION_PROPOSED = "collaboration.decision.proposed"
    DECISION_ACCEPTED = "collaboration.decision.accepted"
    DECISION_REJECTED = "collaboration.decision.rejected"
    OWNERSHIP_ASSIGNED = "collaboration.ownership.assigned"
    OWNERSHIP_TRANSFERRED = "collaboration.ownership.transferred"

    # Workspace events
    WORKSPACE_CREATED = "workspace.created"
    FILE_OWNERSHIP_ACQUIRED = "workspace.file_ownership.acquired"
    CHANGE_SET_CREATED = "workspace.change_set.created"
    CHANGE_RECORDED = "workspace.change.recorded"
    CONFLICT_DETECTED = "workspace.conflict.detected"
    INTEGRATION_PERFORMED = "workspace.integration.performed"
    ROLLBACK_PERFORMED = "workspace.rollback.performed"

    # Verification events
    VERIFICATION_PLAN_CREATED = "verification.plan.created"
    QUALITY_GATE_EXECUTED = "verification.quality_gate.executed"
    EVIDENCE_RECORDED = "verification.evidence.recorded"
    FAILURE_CLASSIFIED = "verification.failure.classified"
    FEEDBACK_ISSUED = "verification.feedback.issued"
    REMEDIATION_PERFORMED = "verification.remediation.performed"
    RE_VERIFICATION_COMPLETED = "verification.re_verification.completed"

    # Runtime events
    RUNTIME_STARTED = "runtime.started"
    RUNTIME_STOPPED = "runtime.stopped"
    PROVIDER_FAILURE = "runtime.provider.failure"
    RESOURCE_LIMIT_REACHED = "runtime.resource.limit_reached"
    PROCESS_CRASHED = "runtime.process.crashed"
    RECOVERY_INITIATED = "runtime.recovery.initiated"
    RECOVERY_COMPLETED = "runtime.recovery.completed"

    # Checkpoint events
    CHECKPOINT_CREATED = "checkpoint.created"
    CHECKPOINT_VALIDATED = "checkpoint.validated"
    CHECKPOINT_RESTORED = "checkpoint.restored"

    # Replay events
    REPLAY_REQUESTED = "replay.requested"
    REPLAY_EXECUTED = "replay.executed"
    REPLAY_COMPLETED = "replay.completed"
    REPLAY_REJECTED = "replay.rejected"

    # Provenance events
    PROVENANCE_LINKED = "provenance.linked"


@dataclass
class ExecutionEvent:
    """A single durable execution event.

    Fields are optional where they don't apply to a particular event type.
    For example, agent_id is None for system-originated events.
    """

    event_id: ExecutionEventID
    event_type: str
    event_version: int
    timestamp: str
    source_subsystem: str
    category: str

    # Scoping identifiers (optional — not every event has all of them)
    objective_id: Optional[ObjectiveID] = None
    workflow_id: Optional[WorkflowID] = None
    workflow_node_id: Optional[str] = None
    task_id: Optional[TaskID] = None
    agent_id: Optional[AgentID] = None
    agent_configuration_snapshot_id: Optional[str] = None
    session_id: Optional[ExecutionSessionID] = None
    workspace_id: Optional[WorkspaceID] = None
    change_set_id: Optional[ChangeSetID] = None
    verification_run_id: Optional[VerificationRunID] = None

    # Causal chain fields (optional — root events have no parent/causation)
    parent_event_id: Optional[ExecutionEventID] = None
    correlation_id: Optional[str] = None
    causation_id: Optional[str] = None
    sequence_number: Optional[int] = None

    # Payload and provenance
    payload: dict[str, Any] = field(default_factory=dict)
    provenance: str = "inferred"

    # Artifact references (secure references, not embedded content)
    artifact_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": str(self.event_id),
            "event_type": self.event_type,
            "event_version": self.event_version,
            "timestamp": self.timestamp,
            "source_subsystem": self.source_subsystem,
            "category": self.category,
            "objective_id": str(self.objective_id) if self.objective_id else None,
            "workflow_id": str(self.workflow_id) if self.workflow_id else None,
            "workflow_node_id": self.workflow_node_id,
            "task_id": str(self.task_id) if self.task_id else None,
            "agent_id": str(self.agent_id) if self.agent_id else None,
            "agent_configuration_snapshot_id": self.agent_configuration_snapshot_id,
            "session_id": str(self.session_id) if self.session_id else None,
            "workspace_id": str(self.workspace_id) if self.workspace_id else None,
            "change_set_id": str(self.change_set_id) if self.change_set_id else None,
            "verification_run_id": str(self.verification_run_id) if self.verification_run_id else None,
            "parent_event_id": str(self.parent_event_id) if self.parent_event_id else None,
            "correlation_id": self.correlation_id,
            "causation_id": self.causation_id,
            "sequence_number": self.sequence_number,
            "payload": self.payload,
            "provenance": self.provenance,
            "artifact_refs": self.artifact_refs,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionEvent":
        return cls(
            event_id=ExecutionEventID(data["event_id"]),
            event_type=data["event_type"],
            event_version=int(data.get("event_version", 1)),
            timestamp=data.get("timestamp", _now()),
            source_subsystem=data["source_subsystem"],
            category=data.get("category", EventCategory.EXECUTION_HISTORY.value),
            objective_id=ObjectiveID(data["objective_id"]) if data.get("objective_id") else None,
            workflow_id=WorkflowID(data["workflow_id"]) if data.get("workflow_id") else None,
            workflow_node_id=data.get("workflow_node_id"),
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            agent_id=AgentID(data["agent_id"]) if data.get("agent_id") else None,
            agent_configuration_snapshot_id=data.get("agent_configuration_snapshot_id"),
            session_id=ExecutionSessionID(data["session_id"]) if data.get("session_id") else None,
            workspace_id=WorkspaceID(data["workspace_id"]) if data.get("workspace_id") else None,
            change_set_id=ChangeSetID(data["change_set_id"]) if data.get("change_set_id") else None,
            verification_run_id=VerificationRunID(data["verification_run_id"]) if data.get("verification_run_id") else None,
            parent_event_id=ExecutionEventID(data["parent_event_id"]) if data.get("parent_event_id") else None,
            correlation_id=data.get("correlation_id"),
            causation_id=data.get("causation_id"),
            sequence_number=int(data["sequence_number"]) if data.get("sequence_number") is not None else None,
            payload=data.get("payload", {}),
            provenance=data.get("provenance", "inferred"),
            artifact_refs=list(data.get("artifact_refs", [])),
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_execution_event(
    *,
    event_type: str,
    source_subsystem: str,
    category: str = EventCategory.EXECUTION_HISTORY.value,
    event_version: int = 1,
    objective_id: Optional[ObjectiveID] = None,
    workflow_id: Optional[WorkflowID] = None,
    workflow_node_id: Optional[str] = None,
    task_id: Optional[TaskID] = None,
    agent_id: Optional[AgentID] = None,
    agent_configuration_snapshot_id: Optional[str] = None,
    session_id: Optional[ExecutionSessionID] = None,
    workspace_id: Optional[WorkspaceID] = None,
    change_set_id: Optional[ChangeSetID] = None,
    verification_run_id: Optional[VerificationRunID] = None,
    parent_event_id: Optional[ExecutionEventID] = None,
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
    sequence_number: Optional[int] = None,
    payload: Optional[dict[str, Any]] = None,
    provenance: str = "inferred",
    artifact_refs: Optional[list[str]] = None,
) -> ExecutionEvent:
    """Build a new ExecutionEvent with a generated id and timestamp."""
    return ExecutionEvent(
        event_id=ExecutionEventID.generate(),
        event_type=event_type,
        event_version=event_version,
        timestamp=_now(),
        source_subsystem=source_subsystem,
        category=category,
        objective_id=objective_id,
        workflow_id=workflow_id,
        workflow_node_id=workflow_node_id,
        task_id=task_id,
        agent_id=agent_id,
        agent_configuration_snapshot_id=agent_configuration_snapshot_id,
        session_id=session_id,
        workspace_id=workspace_id,
        change_set_id=change_set_id,
        verification_run_id=verification_run_id,
        parent_event_id=parent_event_id,
        correlation_id=correlation_id,
        causation_id=causation_id,
        sequence_number=sequence_number,
        payload=payload or {},
        provenance=provenance,
        artifact_refs=artifact_refs or [],
    )
