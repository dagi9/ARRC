"""Observability event model and recorder for ARRC M9.2.

Provides a centralized, durable lifecycle event store backed by SQLite.
Events are recorded best-effort: an observability failure never corrupts
task execution and never raises to the caller.

Event categories: task, agent, delegation, execution, qa, recovery, resource.
Every event carries a correlation_id so a single task is traceable across
planning -> delegation -> agent execution -> tool execution -> artifact
creation -> QA -> final result.

Metadata is bounded and redacted to avoid storing secrets or unbounded
payloads.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


_SECRET_PATTERNS = [
    re.compile(r"nvapi_[A-Za-z0-9_-]+"),
    re.compile(r"rc_live_[A-Za-z0-9_-]+"),
    re.compile(r"sk-[A-Za-z0-9_-]+"),
    re.compile(r"AIza[A-Za-z0-9_-]+"),
]


def _redact(value: str) -> str:
    """Redact potential secret values from a string."""
    if not value:
        return value
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("[REDACTED]", value)
    return value


def _redact_dict(data: Any) -> Any:
    """Recursively redact secrets in JSON-serializable data."""
    if isinstance(data, dict):
        return {k: _redact_dict(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_redact_dict(v) for v in data]
    if isinstance(data, str):
        return _redact(data)
    return data


def _bounded_metadata(metadata: Optional[dict[str, Any]], max_chars: int = 2000) -> Optional[str]:
    """Serialize metadata to a bounded, redacted JSON string.

    Returns None when metadata is empty. When the serialized payload exceeds
    max_chars, returns a bounded valid-JSON summary (never truncated mid-JSON
    so the stored value always round-trips through json.loads).
    """
    if not metadata:
        return None
    try:
        redacted = _redact_dict(metadata)
        payload = json.dumps(redacted, default=str)
    except (TypeError, ValueError):
        return json.dumps({"_redacted": "unserializable_metadata"}, default=str)
    if len(payload) <= max_chars:
        return payload
    return json.dumps({"_truncated": True, "size_chars": len(payload)}, default=str)


class EventCategory(str):
    """Observability event category."""
    TASK = "task"
    AGENT = "agent"
    DELEGATION = "delegation"
    EXECUTION = "execution"
    QA = "qa"
    RECOVERY = "recovery"
    RESOURCE = "resource"


@dataclass
class ObservabilityEvent:
    """A single observability lifecycle event."""

    event_id: str
    event_type: str
    category: str
    task_id: Optional[str] = None
    agent_id: Optional[str] = None
    execution_id: Optional[str] = None
    correlation_id: Optional[str] = None
    timestamp: str = field(default_factory=_now)
    duration_ms: Optional[float] = None
    metadata: Optional[str] = None  # pre-serialized, bounded JSON

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "category": self.category,
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "execution_id": self.execution_id,
            "correlation_id": self.correlation_id,
            "timestamp": self.timestamp,
            "duration_ms": self.duration_ms,
            "metadata": self.metadata,
        }


class EventRecorder:
    """Records observability events to SQLite, best-effort.

    All recording failures are swallowed so that observability can never
    interfere with task execution. Duplicate event_ids are ignored
    (idempotent re-recording).
    """

    def __init__(self, db: Database) -> None:
        self.db = db

    def record(self, event: ObservabilityEvent) -> None:
        """Record an observability event. Never raises.

        Transaction safety: the EventRecorder shares the application's single
        SQLite connection (autocommit mode, isolation_level=None). It performs
        one INSERT and never calls commit() or rollback(), so it cannot
        prematurely commit or roll back unrelated pending application work
        (task writes, agent state, etc.) that may be in an explicit
        BEGIN IMMEDIATE transaction on the same connection. A single INSERT
        in autocommit mode is atomic by itself; if an application transaction
        is in progress the insert joins it and persists atomically with the
        task work, which is acceptable and desirable.
        """
        try:
            self.db.execute(
                """INSERT OR IGNORE INTO observability_events
                   (event_id, event_type, category, task_id, agent_id,
                    execution_id, correlation_id, timestamp, duration_ms, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event.event_id,
                    event.event_type,
                    event.category,
                    event.task_id,
                    event.agent_id,
                    event.execution_id,
                    event.correlation_id,
                    event.timestamp,
                    event.duration_ms,
                    event.metadata,
                ),
            )
        except Exception:  # pragma: no cover - observability must not break execution
            # Observability failure must not corrupt task execution, and must
            # not touch the application's transaction state (no rollback).
            pass


def task_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    execution_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a task-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.TASK,
        task_id=task_id,
        agent_id=agent_id,
        execution_id=execution_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def agent_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    execution_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build an agent-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.AGENT,
        task_id=task_id,
        agent_id=agent_id,
        execution_id=execution_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def delegation_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a delegation-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.DELEGATION,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def execution_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    execution_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build an execution-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.EXECUTION,
        task_id=task_id,
        agent_id=agent_id,
        execution_id=execution_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def qa_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a QA-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.QA,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def recovery_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a recovery-category observability event."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.RECOVERY,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


# ------------------------------------------------------------------
# M9.3: intelligent orchestration event builders
# ------------------------------------------------------------------


def assessment_event(
    *,
    task_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a task.assessed observability event (M9.3.1)."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type="task.assessed",
        category=EventCategory.TASK,
        task_id=task_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def orchestration_event(
    event_type: str,
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build an orchestration-category observability event (M9.3.6)."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type=event_type,
        category=EventCategory.TASK,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        duration_ms=duration_ms,
        metadata=_bounded_metadata(metadata),
    )


def delegation_planned_event(
    *,
    task_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a delegation.planned observability event (M9.3.4)."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type="delegation.planned",
        category=EventCategory.DELEGATION,
        task_id=task_id,
        correlation_id=correlation_id,
        metadata=_bounded_metadata(metadata),
    )


def delegation_replanned_event(
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a delegation.replanned observability event (M9.3.5)."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type="delegation.replanned",
        category=EventCategory.DELEGATION,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        metadata=_bounded_metadata(metadata),
    )


def delegation_retry_requested_event(
    *,
    task_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ObservabilityEvent:
    """Build a delegation.retry_requested observability event (M9.3.5)."""
    return ObservabilityEvent(
        event_id=_new_id("evt"),
        event_type="delegation.retry_requested",
        category=EventCategory.DELEGATION,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id,
        metadata=_bounded_metadata(metadata),
    )

