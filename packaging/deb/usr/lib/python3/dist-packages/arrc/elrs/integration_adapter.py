"""ELRS — Orchestrator Integration Adapter.

Bridges ELRS to the existing Orchestrator and subsystem execution authorities.
The Orchestrator retains execution authority — ELRS provides reconstruction,
resume information, and audit data as advisory input.

Does not modify Orchestrator, AgentRuntime, or any execution pathway directly.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.orchestrator import Orchestrator
from arrc.engineering.identifiers import ObjectiveID

from arrc.elrs.audit import ExecutionAuditEngine
from arrc.elrs.checkpoint import ELSCheckpointManager
from arrc.elrs.events import ELREventEmitter
from arrc.elrs.ledger import ExecutionLedger
from arrc.elrs.provenance import ProvenanceManager
from arrc.elrs.reconstruction import StateReconstructionEngine
from arrc.elrs.replay_engine import ControlledReplayEngine
from arrc.elrs.replay_safety import ReplaySafetyValidator
from arrc.elrs.store import ELRSStore
from arrc.elrs.timeline import ExecutionTimelineService


class ELRSOrchestratorAdapter:
    """Adapts ELRS capabilities for the Orchestrator and subsystem consumers.

    Provides:
    - Execution timeline queries for investigation
    - Checkpoint validation and resume planning
    - State reconstruction after interruption
    - Replay request coordination
    - Provenance and audit
    """

    def __init__(
        self,
        store: ELRSStore,
        ledger: ExecutionLedger,
        emitter: ELREventEmitter,
        timeline: ExecutionTimelineService,
        provenance: ProvenanceManager,
        checkpoint_manager: ELSCheckpointManager,
        reconstruction: StateReconstructionEngine,
        replay_engine: ControlledReplayEngine,
        safety_validator: ReplaySafetyValidator,
        audit_engine: ExecutionAuditEngine,
        orchestrator: Optional[Orchestrator] = None,
    ) -> None:
        self.store = store
        self.ledger = ledger
        self.emitter = emitter
        self.timeline = timeline
        self.provenance = provenance
        self.checkpoint_manager = checkpoint_manager
        self.reconstruction = reconstruction
        self.replay_engine = replay_engine
        self.safety_validator = safety_validator
        self.audit_engine = audit_engine
        self.orchestrator = orchestrator

    # ------------------------------------------------------------------
    # Timeline queries (read-only)
    # ------------------------------------------------------------------

    def get_timeline(
        self,
        objective_id: str,
        causal: bool = False,
    ) -> dict[str, Any]:
        """Get the execution timeline for an objective.

        If causal=True, returns a causal timeline (why things happened).
        Otherwise returns a chronological timeline (what happened, when).
        """
        if causal:
            tl = self.timeline.get_causal_timeline(objective_id)
        else:
            tl = self.timeline.get_chronological_timeline(objective_id)

        return {
            "objective_id": tl.objective_id,
            "session_id": tl.session_id,
            "quality": {
                "level": tl.quality.level,
                "confidence": tl.quality.confidence,
                "missing_events": tl.quality.missing_events,
                "unresolved_references": tl.quality.unresolved_references,
                "limitations": tl.quality.limitations,
            },
            "entries": [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "category": e.category,
                    "timestamp": e.timestamp,
                    "source_subsystem": e.source_subsystem,
                    "sequence_number": e.sequence_number,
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
            "causal_chains": tl.causal_chains if causal else {},
        }

    def reconstruct_state(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Reconstruct the execution state for an objective.

        Returns a structured representation with explicit uncertainty
        when data is missing.
        """
        state = self.reconstruction.reconstruct(objective_id)
        return {
            "objective_id": state.objective_id,
            "session_id": state.session_id,
            "reconstruction_level": state.reconstruction_level,
            "confidence": state.confidence,
            "completed_tasks": state.completed_tasks,
            "in_progress_tasks": state.in_progress_tasks,
            "failed_tasks": state.failed_tasks,
            "blocked_tasks": state.blocked_tasks,
            "workflow_id": state.workflow_id,
            "completed_nodes": state.completed_nodes,
            "pending_nodes": state.pending_nodes,
            "blocked_nodes": state.blocked_nodes,
            "latest_checkpoint_id": state.latest_checkpoint_id,
            "checkpoint_valid": state.checkpoint_valid,
            "checkpoint_classification": state.checkpoint_classification,
            "verified_artifacts": state.verified_artifacts,
            "unverified_artifacts": state.unverified_artifacts,
            "verification_plans": state.verification_plans,
            "verification_runs": state.verification_runs,
            "stale_evidence": state.stale_evidence,
            "active_agents": state.active_agents,
            "failed_agents": state.failed_agents,
            "eligible_resume_points": state.eligible_resume_points,
            "resume_from_checkpoint_id": state.resume_from_checkpoint_id,
            "resume_can_proceed": state.resume_can_proceed,
            "has_uncertainty": state.has_uncertainty(),
            "missing_data": state.missing_data,
            "inferred_data": state.inferred_data,
            "limitations": state.limitations,
        }

    def get_resume_plan(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Get a resume plan for an interrupted objective."""
        return self.reconstruction.get_resume_plan(objective_id)

    # ------------------------------------------------------------------
    # Checkpoint management
    # ------------------------------------------------------------------

    def create_checkpoint(
        self,
        *,
        checkpoint_type: str,
        objective_id: str,
        execution_session: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Create an extended checkpoint."""
        cp = self.checkpoint_manager.create_checkpoint(
            checkpoint_type=checkpoint_type,
            objective_id=objective_id,
            execution_session=execution_session,
            **kwargs,
        )
        return cp.to_dict()

    def validate_checkpoint(
        self,
        checkpoint_id: str,
    ) -> dict[str, Any]:
        """Validate a checkpoint's integrity and recoverability."""
        return self.checkpoint_manager.validate_checkpoint(checkpoint_id)

    def list_valid_checkpoints(
        self,
        objective_id: str,
    ) -> list[dict[str, Any]]:
        """List all checkpoints for an objective with validation status."""
        return self.checkpoint_manager.list_valid_checkpoints(objective_id)

    # ------------------------------------------------------------------
    # Replay coordination
    # ------------------------------------------------------------------

    def request_replay(
        self,
        *,
        session_id: str,
        objective_id: str,
        replay_mode: str,
        requested_by: str,
        selected_operations: Optional[list[str]] = None,
        excluded_operations: Optional[list[str]] = None,
        preconditions: Optional[list[str]] = None,
        authorization_granted: bool = False,
    ) -> dict[str, Any]:
        """Request a replay. Returns the request record."""
        req = self.replay_engine.request_replay(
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

    def authorize_replay(
        self,
        request_id: str,
        authorized: bool,
    ) -> bool:
        """Authorize or deny a replay request."""
        return self.replay_engine.authorize_replay(request_id, authorized)

    def dry_run_replay(
        self,
        request_id: str,
    ) -> dict[str, Any]:
        """Evaluate a proposed replay without executing."""
        return self.replay_engine.dry_run_replay(request_id)

    def execute_replay(
        self,
        request_id: str,
    ) -> dict[str, Any]:
        """Execute an authorized replay request."""
        return self.replay_engine.execute_replay(request_id)

    def assess_replay_safety(
        self,
        operation_type: str,
        operation_context: Optional[dict[str, Any]] = None,
        current_workspace_revision: Optional[str] = None,
        original_workspace_revision: Optional[str] = None,
    ) -> dict[str, Any]:
        """Assess whether an operation can safely be replayed."""
        assessment = self.safety_validator.validate_replay_safety(
            operation_type=operation_type,
            operation_context=operation_context,
            current_workspace_revision=current_workspace_revision,
            original_workspace_revision=original_workspace_revision,
        )
        return {
            "operation_id": assessment.operation_id,
            "operation_type": assessment.operation_type,
            "classification": assessment.classification.value,
            "reason": assessment.reason,
            "can_replay_automatically": assessment.can_replay_automatically(),
            "requires_authorization": assessment.requires_explicit_authorization(),
            "is_blocked": assessment.is_blocked(),
            "idempotent": assessment.idempotent,
            "external_side_effects": assessment.external_side_effects,
            "filesystem_impact": assessment.filesystem_impact,
            "database_mutations": assessment.database_mutations,
            "network_operations": assessment.network_operations,
            "requires_permission": assessment.requires_permission,
            "state_compatible": assessment.state_compatible,
            "duplicate_risk": assessment.duplicate_risk,
            "assessed_at": assessment.assessed_at,
        }

    # ------------------------------------------------------------------
    # Provenance
    # ------------------------------------------------------------------

    def link_provenance(
        self,
        *,
        objective_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Create a provenance record linking an action to its origin."""
        record = self.provenance.link_action(objective_id=objective_id, **kwargs)
        return record.to_dict()

    def trace_artifact(
        self,
        artifact_id: str,
    ) -> dict[str, Any]:
        """Trace an artifact back to its originating task and agent."""
        return self.provenance.trace_artifact(artifact_id)

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------

    def audit_objective(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Perform a comprehensive audit of an objective's execution."""
        return self.audit_engine.audit_objective(objective_id)

    def investigate_event(
        self,
        event_id: str,
    ) -> dict[str, Any]:
        """Investigate a specific event — trace causes and effects."""
        return self.audit_engine.investigate_incident(event_id)

    # ------------------------------------------------------------------
    # CEFS integration
    # ------------------------------------------------------------------

    def link_verification_evidence(
        self,
        objective_id: str,
        verification_plan_id: str,
        verification_evidence_id: str,
        change_set_id: str,
        agent_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Link CEFS verification evidence to a specific change set revision.

        This ensures evidence is tied to the exact code revision it verifies.
        """
        record = self.provenance.link_action(
            objective_id=objective_id,
            agent_id=agent_id,
            verification_plan_id=verification_plan_id,
            verification_evidence_id=verification_evidence_id,
            change_set_id=change_set_id,
        )
        return record.to_dict()

    def verify_evidence_for_revision(
        self,
        verification_evidence_id: str,
        change_set_id: str,
    ) -> dict[str, Any]:
        """Check whether verification evidence is linked to a specific
        change set (i.e., verifies that exact revision)."""
        return self.provenance.verify_evidence_link(
            verification_evidence_id=verification_evidence_id,
            change_set_id=change_set_id,
        )
