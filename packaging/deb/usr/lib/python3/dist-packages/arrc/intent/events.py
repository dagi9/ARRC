"""IES event emission.

IES reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- intent.submitted
- intent.specification_generated
- intent.clarification_required
- intent.specification_revised
- intent.specification_approved
- intent.specification.superseded
- intent.specification.rejected
- intent.specification.completed
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class ISEventEmitter:
    """Emits IES events to the existing ARRC observability store."""

    def __init__(self, event_recorder=None) -> None:
        self.event_recorder = event_recorder

    def emit_event(
        self,
        event_type: str,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "intent_engine",
    ) -> Optional[str]:
        """Emit an IES event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="ies",
                project_id=ProjectID(project_id) if project_id else None,
                objective_id=objective_id,  # type: ignore[arg-type]
                correlation_id=correlation_id,
                payload=payload or {},
                provenance=provenance,
            )
            core_event = EventEnvelopeAdapter.to_observability_event(env)
            self.event_recorder.record(core_event)
            return core_event.event_id
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Convenience emitters
    # ------------------------------------------------------------------

    def intent_submitted(
        self,
        *,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.submitted",
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_generated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification_generated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def clarification_required(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.clarification_required",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_revised(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification_revised",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_approved(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification_approved",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_superseded(
        self,
        *,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification.superseded",
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_rejected(
        self,
        *,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification.rejected",
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def specification_completed(
        self,
        *,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "intent.specification.completed",
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
