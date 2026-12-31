"""EWIS — Event Emission.

EWIS reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- workspace.provisioned
- workspace.ready
- workspace.activated
- workspace.awaiting_integration
- workspace.integrating
- workspace.integrated
- workspace.conflicted
- workspace.suspended
- workspace.failed
- workspace.archived
- workspace.cleaned
- ownership.acquired
- ownership.released
- ownership.transferred
- change_set.created
- change_set.submitted
- change_set.validated
- change_set.rejected
- conflict.detected
- conflict.resolved
- integration.authorized
- integration.started
- integration.completed
- integration.failed
- rollback.started
- rollback.completed
- rollback.blocked
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class EWEventEmitter:
    """Emits EWIS events to the existing ARRC observability store."""

    def __init__(self, event_recorder=None) -> None:
        self.event_recorder = event_recorder

    def emit_event(
        self,
        event_type: str,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "ewis",
    ) -> Optional[str]:
        """Emit an EWIS event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="ewis",
                project_id=ProjectID(project_id) if project_id else None,
                correlation_id=correlation_id,
                payload=payload or {},
                provenance=provenance,
            )
            core_event = EventEnvelopeAdapter.to_observability_event(env)
            if agent_id:
                core_event.agent_id = agent_id
            if task_id:
                core_event.task_id = task_id
            self.event_recorder.record(core_event)
            return core_event.event_id
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Workspace lifecycle emitters
    # ------------------------------------------------------------------

    def workspace_provisioned(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workspace.provisioned",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workspace_activated(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workspace.activated",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workspace_failed(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workspace.failed",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def workspace_archived(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "workspace.archived",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Ownership emitters
    # ------------------------------------------------------------------

    def ownership_acquired(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "ownership.acquired",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def ownership_released(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "ownership.released",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def ownership_transferred(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "ownership.transferred",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Change set emitters
    # ------------------------------------------------------------------

    def change_set_created(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "change_set.created",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def change_set_submitted(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "change_set.submitted",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def change_set_validated(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "change_set.validated",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Conflict emitters
    # ------------------------------------------------------------------

    def conflict_detected(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "conflict.detected",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def conflict_resolved(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "conflict.resolved",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Integration emitters
    # ------------------------------------------------------------------

    def integration_authorized(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "integration.authorized",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def integration_started(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "integration.started",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def integration_completed(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "integration.completed",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def integration_failed(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "integration.failed",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Rollback emitters
    # ------------------------------------------------------------------

    def rollback_started(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "rollback.started",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def rollback_completed(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "rollback.completed",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def rollback_blocked(
        self,
        *,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "rollback.blocked",
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
