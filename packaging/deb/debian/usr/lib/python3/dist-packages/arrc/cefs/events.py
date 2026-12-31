"""CEFS — Event Emission.

CEFS reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- verification.plan.created
- verification.plan.revised
- verification.started
- gate.completed
- evidence.recorded
- failure.detected
- feedback.issued
- remediation.started
- remediation.completed
- re-verification.started
- verification.completed
- escalation.triggered
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class CEFEventEmitter:
    """Emits CEFS events to the existing ARRC observability store."""

    def __init__(self, event_recorder=None) -> None:
        self.event_recorder = event_recorder

    def emit_event(
        self,
        event_type: str,
        *,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "cefs",
    ) -> Optional[str]:
        """Emit a CEFS event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            env = new_event(
                event_type=event_type,
                source_subsystem="cefs",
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
    # Plan lifecycle emitters
    # ------------------------------------------------------------------

    def plan_created(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "verification.plan.created",
            session_id=session_id,
            plan_id=plan_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def plan_revised(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "verification.plan.revised",
            session_id=session_id,
            plan_id=plan_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Verification emitters
    # ------------------------------------------------------------------

    def verification_started(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "verification.started",
            session_id=session_id,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def gate_completed(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "gate.completed",
            session_id=session_id,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def evidence_recorded(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "evidence.recorded",
            session_id=session_id,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def failure_detected(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "failure.detected",
            session_id=session_id,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Feedback emitters
    # ------------------------------------------------------------------

    def feedback_issued(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "feedback.issued",
            session_id=session_id,
            plan_id=plan_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Remediation emitters
    # ------------------------------------------------------------------

    def remediation_started(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "remediation.started",
            session_id=session_id,
            plan_id=plan_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def remediation_completed(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "remediation.completed",
            session_id=session_id,
            plan_id=plan_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Re-verification emitters
    # ------------------------------------------------------------------

    def re_verification_started(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        run_id: Optional[str] = None,
        gate_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "re-verification.started",
            session_id=session_id,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    # ------------------------------------------------------------------
    # Completion emitters
    # ------------------------------------------------------------------

    def verification_completed(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "verification.completed",
            session_id=session_id,
            plan_id=plan_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )

    def escalation_triggered(
        self,
        *,
        session_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.emit_event(
            "escalation.triggered",
            session_id=session_id,
            plan_id=plan_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
