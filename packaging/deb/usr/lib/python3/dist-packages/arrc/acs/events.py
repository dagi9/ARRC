"""Agent Configuration System — Event Emission.

ACS reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- agent.configuration.registered
- agent.configuration.validated
- agent.configuration.snapshotted
- agent.configuration.activated
- agent.configuration.retired
- agent.configuration.rejected
- agent.team.generated
- agent.team.composition_validated
- agent.lifecycle.started
- agent.lifecycle.spawned
- agent.lifecycle.assigned
- agent.lifecycle.running
- agent.lifecycle.completed
- agent.lifecycle.failed
- agent.lifecycle.stopped
- agent.evaluation.completed
- agent.recommendation.generated
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class ACSEventEmitter:
    """Emits ACS events to the existing ARRC observability store."""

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
        provenance: str = "acs",
    ) -> Optional[str]:
        """Emit an ACS event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="acs",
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

    def configuration_registered(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.registered",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def configuration_validated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.validated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def configuration_snapshotted(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.snapshotted",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def configuration_activated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.activated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def configuration_retired(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.retired",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def configuration_rejected(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.configuration.rejected",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def team_generated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.team.generated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def team_composition_validated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.team.composition_validated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_started(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.started",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_spawned(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.spawned",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_assigned(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.assigned",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_running(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.running",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_completed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.completed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_failed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.failed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def lifecycle_stopped(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.lifecycle.stopped",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def evaluation_completed(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.evaluation.completed",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def recommendation_generated(
        self,
        *,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.recommendation.generated",
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )