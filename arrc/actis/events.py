"""ACTIS event emission.

ACTIS reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`) as the durable backend — no
duplicate event system.

Events emitted (best-effort, never block execution):
- capability.registered / capability.validated / capability.enabled /
  capability.disabled / capability.deprecated
- tool.registered / tool.validation_failed / tool.discovered
- compatibility.evaluated
- agent.capability_profile.created / agent.capability_profile.changed
- tool.execution.requested / tool.execution.authorized /
  tool.execution.rejected / tool.execution.started /
  tool.execution.completed / tool.execution.failed
"""

from __future__ import annotations

from typing import Any, Optional


class ACTISEventEmitter:
    """Emits ACTIS events to the existing ARRC observability store."""

    def __init__(self, event_recorder=None) -> None:
        self.event_recorder = event_recorder

    def emit_event(
        self,
        event_type: str,
        *,
        source_subsystem: str = "actis",
        project_id: Optional[str] = None,
        objective_id: Optional[str] = None,
        execution_session_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "observed",
    ) -> Optional[str]:
        """Emit an ACTIS event to the observability store.

        Returns the Core event id on success, or None if recording is
        unavailable (degraded operation — caller's operation continues).
        """
        if self.event_recorder is None:
            return None
        try:
            from arrc.engineering.events import (
                EventEnvelope,
                EventEnvelopeAdapter,
                ExecutionEventID,
                ExecutionSessionID,
                ObjectiveID,
                ProjectID,
            )

            env = EventEnvelope(
                event_id=ExecutionEventID.generate(),
                event_type=event_type,
                event_version=1,
                timestamp=_now(),
                source_subsystem=source_subsystem,
                project_id=ProjectID(project_id) if project_id else None,
                objective_id=ObjectiveID(objective_id) if objective_id else None,
                execution_session_id=ExecutionSessionID(
                    execution_session_id
                )
                if execution_session_id
                else None,
                correlation_id=correlation_id,
                payload=payload or {},
                provenance=provenance,
            )
            core_event = EventEnvelopeAdapter.to_observability_event(env)
            self.event_recorder.record(core_event)
            return core_event.event_id
        except Exception:
            return None


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
