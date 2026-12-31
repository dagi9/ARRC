"""Shared event architecture for the NG1 architecture.

Defines a typed event envelope that lets the nine subsystems communicate
without tight coupling, plus the event categories and an adapter to the
existing ARRC observability infrastructure.

Design principles:
- Every event carries a stable envelope (id, type, version, timestamp,
  source subsystem, project/objective/session/correlation IDs, payload,
  provenance).
- Events are *data*; subscription/dispatch is left to the consumer.
- The existing :class:`arrc.core.observability.EventRecorder` (SQLite,
  best-effort, secret-redacting) is reused as the durable backend. NG1
  events convert to/from it via :class:`EventEnvelopeAdapter`.
- No new event broker is introduced. Redis and SQLite remain the
  coordination and persistence foundations.
- Duplicate event_ids are handled idempotently.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ExecutionEventID,
    ExecutionSessionID,
    ObjectiveID,
    ProjectID,
    TaskID,
    WorkflowID,
    new_id,
)

def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Event categories
# ---------------------------------------------------------------------------


class EventCategory(str):
    """NG1 event categories. One category per subsystem responsibility."""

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

    @classmethod
    def all(cls) -> list[str]:
        return [
            cls.INTENT,
            cls.WORKFLOW,
            cls.PROJECT_INTELLIGENCE,
            cls.AGENT_CONFIGURATION,
            cls.AGENT_LIFECYCLE,
            cls.CAPABILITY_EXECUTION,
            cls.COLLABORATION,
            cls.WORKSPACE,
            cls.INTEGRATION,
            cls.VERIFICATION,
            cls.RECOVERY,
            cls.EXECUTION_HISTORY,
        ]


# ---------------------------------------------------------------------------
# Typed event envelope
# ---------------------------------------------------------------------------


@dataclass
class EventEnvelope:
    """Canonical typed event envelope for NG1 subsystem communication.

    Attributes:
        event_id: stable unique identifier (idempotency key).
        event_type: human-readable type within a category.
        event_version: schema version of the payload (enables migration).
        timestamp: ISO-8601 UTC when the event occurred.
        source_subsystem: owning subsystem (e.g. "ies", "awe", "pis").
        project_id: owning project.
        objective_id: owning objective.
        execution_session_id: owning execution session.
        correlation_id: cross-subsystem trace identifier.
        payload: structured event data (JSON-serializable).
        provenance: how the event data was established.
    """

    event_id: ExecutionEventID
    event_type: str
    event_version: int
    timestamp: str
    source_subsystem: str
    project_id: Optional[ProjectID] = None
    objective_id: Optional[ObjectiveID] = None
    execution_session_id: Optional[ExecutionSessionID] = None
    correlation_id: Optional[str] = None
    payload: dict[str, Any] = field(default_factory=dict)
    provenance: str = "inferred"

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": str(self.event_id),
            "event_type": self.event_type,
            "event_version": self.event_version,
            "timestamp": self.timestamp,
            "source_subsystem": self.source_subsystem,
            "project_id": str(self.project_id) if self.project_id else None,
            "objective_id": (
                str(self.objective_id) if self.objective_id else None
            ),
            "execution_session_id": (
                str(self.execution_session_id)
                if self.execution_session_id
                else None
            ),
            "correlation_id": self.correlation_id,
            "payload": self.payload,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EventEnvelope":
        return cls(
            event_id=ExecutionEventID(data["event_id"]),
            event_type=data["event_type"],
            event_version=int(data.get("event_version", 1)),
            timestamp=data.get("timestamp", _now()),
            source_subsystem=data["source_subsystem"],
            project_id=ProjectID(data["project_id"])
            if data.get("project_id")
            else None,
            objective_id=ObjectiveID(data["objective_id"])
            if data.get("objective_id")
            else None,
            execution_session_id=ExecutionSessionID(
                data["execution_session_id"]
            )
            if data.get("execution_session_id")
            else None,
            correlation_id=data.get("correlation_id"),
            payload=data.get("payload", {}),
            provenance=data.get("provenance", "inferred"),
        )


# ---------------------------------------------------------------------------
# Event construction helpers
# ---------------------------------------------------------------------------


def new_event(
    *,
    event_type: str,
    source_subsystem: str,
    project_id: Optional[ProjectID] = None,
    objective_id: Optional[ObjectiveID] = None,
    execution_session_id: Optional[ExecutionSessionID] = None,
    correlation_id: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
    event_version: int = 1,
    provenance: str = "inferred",
) -> EventEnvelope:
    """Build a new :class:`EventEnvelope` with a generated id and timestamp."""
    return EventEnvelope(
        event_id=ExecutionEventID.generate(),
        event_type=event_type,
        event_version=event_version,
        timestamp=_now(),
        source_subsystem=source_subsystem,
        project_id=project_id,
        objective_id=objective_id,
        execution_session_id=execution_session_id,
        correlation_id=correlation_id,
        payload=payload or {},
        provenance=provenance,
    )


# ---------------------------------------------------------------------------
# Adapter to existing ARRC observability infrastructure
# ---------------------------------------------------------------------------


class EventEnvelopeAdapter:
    """Converts between NG1 :class:`EventEnvelope` and the existing
    :class:`arrc.core.observability.ObservabilityEvent`.

    This lets NG1 subsystems publish durable events to the same SQLite
    observability store used by Core, without creating a duplicate event
    system.
    """

    @staticmethod
    def to_observability_event(envelope: EventEnvelope) -> Any:
        """Convert an envelope to a Core ObservabilityEvent.

        The NG1 envelope fields are folded into the Core event's
        ``metadata`` so nothing is lost, while ``event_type`` carries the
        NG1 type and ``category`` carries the NG1 category.
        """
        # Imported lazily to avoid a hard dependency cycle; Core observability
        # is an optional integration point for NG1 events.
        from arrc.core.observability import ObservabilityEvent  # noqa: PLC0415

        metadata = dict(envelope.payload)
        metadata.update(
            {
                "_ng1_event_id": str(envelope.event_id),
                "_ng1_event_version": envelope.event_version,
                "_ng1_source_subsystem": envelope.source_subsystem,
                "_ng1_provenance": envelope.provenance,
                "_ng1_category": category_for(envelope.event_type),
            }
        )
        if envelope.project_id is not None:
            metadata["_ng1_project_id"] = str(envelope.project_id)
        if envelope.objective_id is not None:
            metadata["_ng1_objective_id"] = str(envelope.objective_id)
        if envelope.execution_session_id is not None:
            metadata["_ng1_session_id"] = str(envelope.execution_session_id)
        if envelope.correlation_id is not None:
            metadata["_ng1_correlation_id"] = envelope.correlation_id

        # ObservabilityEvent.metadata is a pre-serialized, bounded JSON string.
        metadata_str = json.dumps(metadata, default=str)

        return ObservabilityEvent(
            event_id=str(envelope.event_id),
            event_type=envelope.event_type,
            category=category_for(envelope.event_type),
            task_id=None,
            agent_id=None,
            execution_id=(
                str(envelope.execution_session_id)
                if envelope.execution_session_id
                else None
            ),
            correlation_id=envelope.correlation_id,
            timestamp=envelope.timestamp,
            duration_ms=None,
            metadata=metadata_str,
        )

    @staticmethod
    def from_observability_event(event: Any) -> EventEnvelope:
        """Convert a Core ObservabilityEvent back to an NG1 envelope."""
        metadata_raw = event.metadata or {}
        if isinstance(metadata_raw, str):
            try:
                metadata = json.loads(metadata_raw)
            except (ValueError, TypeError):
                metadata = {}
        else:
            metadata = dict(metadata_raw)
        return EventEnvelope(
            event_id=ExecutionEventID(
                metadata.get("_ng1_event_id", event.event_id)
            ),
            event_type=event.event_type,
            event_version=int(metadata.get("_ng1_event_version", 1)),
            timestamp=event.timestamp,
            source_subsystem=metadata.get(
                "_ng1_source_subsystem", event.category
            ),
            project_id=ProjectID(metadata["_ng1_project_id"])
            if metadata.get("_ng1_project_id")
            else None,
            objective_id=ObjectiveID(metadata["_ng1_objective_id"])
            if metadata.get("_ng1_objective_id")
            else None,
            execution_session_id=ExecutionSessionID(
                metadata["_ng1_session_id"]
            )
            if metadata.get("_ng1_session_id")
            else None,
            correlation_id=event.correlation_id,
            payload={
                k: v
                for k, v in metadata.items()
                if not k.startswith("_ng1_")
            },
            provenance=metadata.get("_ng1_provenance", "inferred"),
        )


# ---------------------------------------------------------------------------
# Category mapping
# ---------------------------------------------------------------------------


_EVENT_TYPE_CATEGORY: dict[str, str] = {
    # Intent
    "intent.received": EventCategory.INTENT,
    "intent.specification_created": EventCategory.INTENT,
    "intent.ambiguity_detected": EventCategory.INTENT,
    # Workflow
    "workflow.planned": EventCategory.WORKFLOW,
    "workflow.adapted": EventCategory.WORKFLOW,
    "workflow.transitioned": EventCategory.WORKFLOW,
    # Project intelligence
    "project.discovered": EventCategory.PROJECT_INTELLIGENCE,
    "project.model_updated": EventCategory.PROJECT_INTELLIGENCE,
    "project.decision_recorded": EventCategory.PROJECT_INTELLIGENCE,
    # Agent configuration
    "agent_configuration.resolved": EventCategory.AGENT_CONFIGURATION,
    "agent_configuration.snapshotted": EventCategory.AGENT_CONFIGURATION,
    # Agent lifecycle
    "agent.spawned": EventCategory.AGENT_LIFECYCLE,
    "agent.assigned": EventCategory.AGENT_LIFECYCLE,
    "agent.completed": EventCategory.AGENT_LIFECYCLE,
    "agent.failed": EventCategory.AGENT_LIFECYCLE,
    # Capability execution
    "capability.registered": EventCategory.CAPABILITY_EXECUTION,
    "capability.executed": EventCategory.CAPABILITY_EXECUTION,
    # Collaboration
    "collaboration.requested": EventCategory.COLLABORATION,
    "collaboration.responded": EventCategory.COLLABORATION,
    "contribution.tracked": EventCategory.COLLABORATION,
    # Workspace
    "workspace.created": EventCategory.WORKSPACE,
    "workspace.conflict_detected": EventCategory.WORKSPACE,
    # Integration
    "integration.requested": EventCategory.INTEGRATION,
    "integration.conflict": EventCategory.INTEGRATION,
    "integration.merged": EventCategory.INTEGRATION,
    # Verification
    "verification.plan_created": EventCategory.VERIFICATION,
    "verification.run_completed": EventCategory.VERIFICATION,
    "verification.regression_found": EventCategory.VERIFICATION,
    # Recovery
    "recovery.attempted": EventCategory.RECOVERY,
    "recovery.exhausted": EventCategory.RECOVERY,
    # Execution history
    "execution.session_started": EventCategory.EXECUTION_HISTORY,
    "execution.session_completed": EventCategory.EXECUTION_HISTORY,
    "execution.checkpoint": EventCategory.EXECUTION_HISTORY,
}


def category_for(event_type: str) -> str:
    """Map an event type to its NG1 category, defaulting to execution_history."""
    return _EVENT_TYPE_CATEGORY.get(event_type, EventCategory.EXECUTION_HISTORY)
