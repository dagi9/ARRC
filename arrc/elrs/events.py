"""ELRS — Event Emission.

ELRS reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Execution events are written to both:
1. `elrs_execution_events` table (full event model with causal fields)
2. `observability_events` table (via EventRecorder, for backward compatibility)

Events are emitted best-effort — never block execution.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.observability import EventRecorder
from arrc.engineering.events import EventEnvelope, EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ProjectID

from arrc.elrs.event_model import ExecutionEvent, EventCategory, new_execution_event


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class ELREventEmitter:
    """Emits ELRS execution events to the existing observability store
    and the ELRS execution events table."""

    def __init__(
        self,
        event_recorder: Optional[EventRecorder] = None,
        store: Optional[Any] = None,
    ) -> None:
        self.event_recorder = event_recorder
        self.store = store

    def emit_event(
        self,
        event: ExecutionEvent,
    ) -> Optional[str]:
        """Emit an execution event to both observability and ELRS stores.

        Returns the event id on success, or None if recording is unavailable
        (degraded operation — caller's operation continues).
        """
        event_id = str(event.event_id)

        # Record to ELRS execution events table (full model)
        if self.store is not None:
            try:
                self.store.save_event(event.to_dict())
            except Exception:
                pass  # best-effort

        # Record to Core observability (backward compatibility)
        if self.event_recorder is not None:
            try:
                envelope = EventEnvelope(
                    event_id=event.event_id,
                    event_type=event.event_type,
                    event_version=event.event_version,
                    timestamp=event.timestamp,
                    source_subsystem=event.source_subsystem,
                    project_id=ProjectID("proj-unknown"),  # placeholder; callers should set
                    objective_id=event.objective_id,
                    execution_session_id=event.session_id,
                    correlation_id=event.correlation_id,
                    payload=event.payload,
                    provenance=event.provenance,
                )
                core_event = EventEnvelopeAdapter.to_observability_event(envelope)
                if event.agent_id:
                    core_event.agent_id = str(event.agent_id)
                if event.task_id:
                    core_event.task_id = str(event.task_id)
                self.event_recorder.record(core_event)
            except Exception:
                pass  # best-effort

        return event_id

    # ------------------------------------------------------------------
    # Intent event emitters
    # ------------------------------------------------------------------

    def objective_received(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        project_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="objective.received",
            source_subsystem="elrs",
            category=EventCategory.INTENT.value,
            session_id=session_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def specification_created(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="specification.created",
            source_subsystem="elrs",
            category=EventCategory.INTENT.value,
            session_id=session_id,
            objective_id=objective_id,
            workflow_id=workflow_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Workflow event emitters
    # ------------------------------------------------------------------

    def workflow_created(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="workflow.created",
            source_subsystem="elrs",
            category=EventCategory.WORKFLOW.value,
            session_id=session_id,
            objective_id=objective_id,
            workflow_id=workflow_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def workflow_node_started(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        workflow_node_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="workflow.node.started",
            source_subsystem="elrs",
            category=EventCategory.WORKFLOW.value,
            session_id=session_id,
            objective_id=objective_id,
            workflow_id=workflow_id,
            workflow_node_id=workflow_node_id,
            task_id=task_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def workflow_node_completed(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        workflow_node_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="workflow.node.completed",
            source_subsystem="elrs",
            category=EventCategory.WORKFLOW.value,
            session_id=session_id,
            objective_id=objective_id,
            workflow_id=workflow_id,
            workflow_node_id=workflow_node_id,
            task_id=task_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Agent event emitters
    # ------------------------------------------------------------------

    def agent_configured(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        agent_configuration_snapshot_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="agent.configured",
            source_subsystem="elrs",
            category=EventCategory.AGENT_CONFIGURATION.value,
            session_id=session_id,
            agent_id=agent_id,
            agent_configuration_snapshot_id=agent_configuration_snapshot_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def agent_started(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="agent.started",
            source_subsystem="elrs",
            category=EventCategory.AGENT_LIFECYCLE.value,
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def agent_failed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="agent.failed",
            source_subsystem="elrs",
            category=EventCategory.AGENT_LIFECYCLE.value,
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Collaboration event emitters
    # ------------------------------------------------------------------

    def decision_proposed(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="collaboration.decision.proposed",
            source_subsystem="elrs",
            category=EventCategory.COLLABORATION.value,
            session_id=session_id,
            objective_id=objective_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def decision_accepted(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="collaboration.decision.accepted",
            source_subsystem="elrs",
            category=EventCategory.COLLABORATION.value,
            session_id=session_id,
            objective_id=objective_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Workspace event emitters
    # ------------------------------------------------------------------

    def change_set_created(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="workspace.change_set.created",
            source_subsystem="elrs",
            category=EventCategory.WORKSPACE.value,
            session_id=session_id,
            objective_id=objective_id,
            workspace_id=workspace_id,
            change_set_id=change_set_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Verification event emitters (CEFS integration)
    # ------------------------------------------------------------------

    def verification_plan_created(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="verification.plan.created",
            source_subsystem="elrs",
            category=EventCategory.VERIFICATION.value,
            session_id=session_id,
            objective_id=objective_id,
            workflow_id=workflow_id,
            task_id=task_id,
            change_set_id=change_set_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def quality_gate_executed(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        verification_run_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="verification.quality_gate.executed",
            source_subsystem="elrs",
            category=EventCategory.VERIFICATION.value,
            session_id=session_id,
            objective_id=objective_id,
            verification_run_id=verification_run_id,
            task_id=task_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Runtime event emitters
    # ------------------------------------------------------------------

    def process_crashed(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="runtime.process.crashed",
            source_subsystem="elrs",
            category=EventCategory.RECOVERY.value,
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def recovery_initiated(
        self,
        *,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="runtime.recovery.initiated",
            source_subsystem="elrs",
            category=EventCategory.RECOVERY.value,
            session_id=session_id,
            agent_id=agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Checkpoint event emitters
    # ------------------------------------------------------------------

    def checkpoint_created(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="checkpoint.created",
            source_subsystem="elrs",
            category=EventCategory.CHECKPOINT.value,
            session_id=session_id,
            objective_id=objective_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    # ------------------------------------------------------------------
    # Replay event emitters
    # ------------------------------------------------------------------

    def replay_requested(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="replay.requested",
            source_subsystem="elrs",
            category=EventCategory.REPLAY.value,
            session_id=session_id,
            objective_id=objective_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)

    def replay_completed(
        self,
        *,
        session_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        event = new_execution_event(
            event_type="replay.completed",
            source_subsystem="elrs",
            category=EventCategory.REPLAY.value,
            session_id=session_id,
            objective_id=objective_id,
            agent_id=agent_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=correlation_id,
            payload=payload or {},
        )
        return self.emit_event(event)
