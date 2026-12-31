"""M-Ma'ed — Event Emission.

M-Ma'ed reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- collective.session.created
- collective.session.formed
- collective.session.activated
- collective.session.blocked
- collective.session.completed
- collective.session.failed
- collective.session.cancelled
- collective.session.archived
- agent.joined
- agent.departed
- context.updated
- context.verified
- context.rejected
- task.assigned
- task.accepted
- task.started
- task.blocked
- task.completed
- task.failed
- task.handoffed
- message.submitted
- message.delivered
- message.acknowledged
- decision.proposed
- decision.under_review
- decision.accepted
- decision.rejected
- decision.superseded
- decision.requires_user_approval
- contribution.recorded
- contribution.verified
- coordination.issue_detected
- coordination.signal_raised
- recovery.handoff_created
- recovery.handoff_completed
- recovery.handoff_failed
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class MMEventEmitter:
    """Emits M-Ma'ed events to the existing ARRC observability store."""

    def __init__(self, event_recorder=None) -> None:
        self.event_recorder = event_recorder

    def emit_event(
        self,
        event_type: str,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "mmaed",
    ) -> Optional[str]:
        """Emit an M-Ma'ed event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="mmaed",
                project_id=ProjectID(project_id) if project_id else None,
                objective_id=objective_id,
                correlation_id=correlation_id,
                payload=payload or {},
                provenance=provenance,
            )
            core_event = EventEnvelopeAdapter.to_observability_event(env)
            # Override agent_id/task_id if provided
            if agent_id:
                core_event.agent_id = agent_id
            if task_id:
                core_event.task_id = task_id
            self.event_recorder.record(core_event)
            return core_event.event_id
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Session lifecycle emitters
    # ------------------------------------------------------------------

    def session_created(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.created",
            session_id=session_id,
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_formed(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.formed",
            session_id=session_id,
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_activated(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.activated",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_blocked(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.blocked",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_completed(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.completed",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_failed(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.failed",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_cancelled(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.cancelled",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def session_archived(
        self,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "collective.session.archived",
            session_id=session_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Agent membership emitters
    # ------------------------------------------------------------------

    def agent_joined(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.joined",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def agent_departed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "agent.departed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Context emitters
    # ------------------------------------------------------------------

    def context_updated(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "context.updated",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def context_verified(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "context.verified",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def context_rejected(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "context.rejected",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Task ownership emitters
    # ------------------------------------------------------------------

    def task_assigned(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.assigned",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_accepted(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.accepted",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_started(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.started",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_blocked(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.blocked",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_completed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.completed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_failed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.failed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def task_handoffed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "task.handoffed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Message emitters
    # ------------------------------------------------------------------

    def message_submitted(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "message.submitted",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def message_delivered(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "message.delivered",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def message_acknowledged(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "message.acknowledged",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Decision emitters
    # ------------------------------------------------------------------

    def decision_proposed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.proposed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def decision_under_review(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.under_review",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def decision_accepted(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.accepted",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def decision_rejected(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.rejected",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def decision_superseded(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.superseded",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def decision_requires_user_approval(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "decision.requires_user_approval",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Contribution emitters
    # ------------------------------------------------------------------

    def contribution_recorded(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "contribution.recorded",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def contribution_verified(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "contribution.verified",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Coordination emitters
    # ------------------------------------------------------------------

    def coordination_issue_detected(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "coordination.issue_detected",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def coordination_signal_raised(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "coordination.signal_raised",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Recovery emitters
    # ------------------------------------------------------------------

    def recovery_handoff_created(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "recovery.handoff_created",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def recovery_handoff_completed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "recovery.handoff_completed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def recovery_handoff_failed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "recovery.handoff_failed",
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
