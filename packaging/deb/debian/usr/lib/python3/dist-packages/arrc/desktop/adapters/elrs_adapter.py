"""ELRS service adapter for Desktop integration.

Connects Desktop to the NG5 Prompt 2 ELRS (Execution Ledger & Replay
System) subsystem. Provides read-only access to execution timelines,
checkpoints, provenance, replay safety, and audit data.

Desktop does not execute replay directly — it submits authorized
replay requests through ELRS service interfaces.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db
from arrc.elrs.audit import ExecutionAuditEngine
from arrc.elrs.checkpoint import ELSCheckpointManager
from arrc.elrs.provenance import ProvenanceManager
from arrc.elrs.reconstruction import StateReconstructionEngine
from arrc.elrs.replay_engine import ControlledReplayEngine
from arrc.elrs.replay_safety import ReplaySafetyValidator
from arrc.elrs.store import ELRSStore
from arrc.elrs.timeline import ExecutionTimelineService


class ELRSAdapter:
    """Read-only adapter for ELRS execution history data."""

    def __init__(self) -> None:
        self._db = get_db()
        self._store = ELRSStore(self._db)
        self._timeline = ExecutionTimelineService(self._store)
        self._checkpoint_manager = ELSCheckpointManager(self._store)
        self._provenance = ProvenanceManager(self._store)
        self._reconstruction = StateReconstructionEngine(
            self._store, self._checkpoint_manager, self._timeline
        )
        self._replay_engine = ControlledReplayEngine(self._store)
        self._safety_validator = ReplaySafetyValidator(self._store)
        self._audit = ExecutionAuditEngine(self._store)

    # ------------------------------------------------------------------
    # Timeline
    # ------------------------------------------------------------------

    def get_timeline(self, objective_id: str, causal: bool = False) -> dict:
        """Get the execution timeline for an objective."""
        try:
            if causal:
                tl = self._timeline.get_causal_timeline(objective_id)
            else:
                tl = self._timeline.get_chronological_timeline(objective_id)

            return {
                "objective_id": tl.objective_id,
                "quality_level": tl.quality.level,
                "quality_confidence": tl.quality.confidence,
                "entry_count": len(tl.entries),
                "entries": [
                    {
                        "event_id": e.event_id,
                        "event_type": e.event_type,
                        "category": e.category,
                        "timestamp": e.timestamp,
                        "source_subsystem": e.source_subsystem,
                        "task_id": e.task_id,
                        "agent_id": e.agent_id,
                        "parent_event_id": e.parent_event_id,
                        "causation_id": e.causation_id,
                        "correlation_id": e.correlation_id,
                        "payload": e.payload,
                        "provenance": e.provenance,
                        "is_inferred": e.is_inferred,
                    }
                    for e in tl.entries
                ],
                "limitations": tl.quality.limitations,
                "missing_events": tl.quality.missing_events,
            }
        except Exception as exc:
            return {
                "objective_id": objective_id,
                "error": str(exc),
                "entry_count": 0,
                "entries": [],
            }

    # ------------------------------------------------------------------
    # State reconstruction
    # ------------------------------------------------------------------

    def reconstruct_state(self, objective_id: str) -> dict:
        """Reconstruct the execution state for an objective."""
        try:
            state = self._reconstruction.reconstruct(objective_id)
            return {
                "objective_id": state.objective_id,
                "reconstruction_level": state.reconstruction_level,
                "confidence": state.confidence,
                "completed_tasks": state.completed_tasks,
                "in_progress_tasks": state.in_progress_tasks,
                "failed_tasks": state.failed_tasks,
                "blocked_tasks": state.blocked_tasks,
                "can_resume": state.can_resume(),
                "has_uncertainty": state.has_uncertainty(),
                "limitations": state.limitations,
                "missing_data": state.missing_data,
                "inferred_data": state.inferred_data,
            }
        except Exception as exc:
            return {
                "objective_id": objective_id,
                "error": str(exc),
                "reconstruction_level": "unavailable",
                "confidence": 0.0,
            }

    def get_resume_plan(self, objective_id: str) -> dict:
        """Get a resume plan for an interrupted objective."""
        try:
            return self._reconstruction.get_resume_plan(objective_id)
        except Exception as exc:
            return {
                "objective_id": objective_id,
                "error": str(exc),
                "can_resume": False,
                "warnings": [str(exc)],
            }

    # ------------------------------------------------------------------
    # Checkpoints
    # ------------------------------------------------------------------

    def list_checkpoints(self, objective_id: str) -> list[dict]:
        """List checkpoints for an objective with validation status."""
        try:
            return self._checkpoint_manager.list_valid_checkpoints(objective_id)
        except Exception:
            return []

    def inspect_checkpoint(self, checkpoint_id: str) -> dict:
        """Inspect and validate a specific checkpoint."""
        try:
            validation = self._checkpoint_manager.validate_checkpoint(checkpoint_id)
            checkpoint = self._checkpoint_manager.get_checkpoint(checkpoint_id)
            return {
                "checkpoint_id": checkpoint_id,
                "validation": validation,
                "checkpoint": checkpoint.to_dict() if checkpoint else None,
            }
        except Exception as exc:
            return {
                "checkpoint_id": checkpoint_id,
                "error": str(exc),
                "validation": {"valid": False, "classification": "CORRUPTED", "reasons": [str(exc)]},
            }

    # ------------------------------------------------------------------
    # Provenance
    # ------------------------------------------------------------------

    def trace_artifact(self, artifact_id: str) -> dict:
        """Trace an artifact back to its originating task and agent."""
        try:
            return self._provenance.trace_artifact(artifact_id)
        except Exception as exc:
            return {
                "artifact_id": artifact_id,
                "error": str(exc),
                "provenance_chain": [],
            }

    def get_provenance_for_objective(self, objective_id: str) -> list[dict]:
        """Get all provenance records for an objective."""
        try:
            return self._provenance.get_provenance_for_objective(objective_id)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Replay safety
    # ------------------------------------------------------------------

    def assess_replay_safety(
        self,
        operation_type: str,
        current_workspace_revision: Optional[str] = None,
        original_workspace_revision: Optional[str] = None,
    ) -> dict:
        """Assess whether an operation can safely be replayed."""
        try:
            assessment = self._safety_validator.validate_replay_safety(
                operation_type=operation_type,
                current_workspace_revision=current_workspace_revision,
                original_workspace_revision=original_workspace_revision,
            )
            return {
                "operation_type": assessment.operation_type,
                "classification": assessment.classification.value,
                "reason": assessment.reason,
                "can_replay_automatically": assessment.can_replay_automatically(),
                "requires_authorization": assessment.requires_explicit_authorization(),
                "is_blocked": assessment.is_blocked(),
            }
        except Exception as exc:
            return {
                "operation_type": operation_type,
                "classification": "UNKNOWN_SAFETY",
                "reason": str(exc),
                "can_replay_automatically": False,
                "requires_authorization": True,
                "is_blocked": True,
            }

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------

    def audit_objective(self, objective_id: str) -> dict:
        """Perform a comprehensive audit of an objective's execution."""
        try:
            return self._audit.audit_objective(objective_id)
        except Exception as exc:
            return {
                "objective_id": objective_id,
                "error": str(exc),
                "audit_score": 0.0,
                "total_findings": 0,
                "findings": [],
            }

    # ------------------------------------------------------------------
    # Replay requests (Desktop does not execute replay directly)
    # ------------------------------------------------------------------

    def request_replay(
        self,
        session_id: str,
        objective_id: str,
        replay_mode: str,
        requested_by: str,
        selected_operations: Optional[list[str]] = None,
        excluded_operations: Optional[list[str]] = None,
        preconditions: Optional[list[str]] = None,
        authorization_granted: bool = False,
    ) -> dict:
        """Request a replay. Returns the request record (not executed)."""
        try:
            req = self._replay_engine.request_replay(
                session_id=session_id,
                objective_id=objective_id,
                replay_mode=replay_mode,
                requested_by=requested_by,
                selected_operations=selected_operations,
                excluded_operations=excluded_operations,
                preconditions=preconditions,
                authorization_granted=authorization_granted,
            )
            return req.to_dict()
        except Exception as exc:
            return {"error": str(exc)}

    def dry_run_replay(self, request_id: str) -> dict:
        """Evaluate a proposed replay without executing."""
        try:
            return self._replay_engine.dry_run_replay(request_id)
        except Exception as exc:
            return {"error": str(exc)}
