"""AWE event emission.

AWE reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- workflow.classified
- workflow.constructed
- workflow.validated
- workflow.adapted
- workflow.blocked
- workflow.completed
- workflow.failed
- node.completed
- node.failed
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ObjectiveID, ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class AWEEventEmitter:
    """Emits AWE events to the existing ARRC observability store."""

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
        provenance: str = "awe_planner",
    ) -> Optional[str]:
        """Emit an AWE event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="awe",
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

    def workflow_classified(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.classified",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_constructed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.constructed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_validated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.validated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_adapted(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.adapted",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_blocked(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.blocked",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_completed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.completed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workflow_failed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workflow.failed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def node_completed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "node.completed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def node_failed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "node.failed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
