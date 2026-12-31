"""ELRS — State Reconstruction Engine.

Reconstructs execution state from:
1. Latest valid checkpoint
2. Subsequent execution events
3. Referenced artifacts
4. Workspace and ChangeSet records
5. Relevant verification evidence
6. Durable agent and task records

Distinguishes:
- Fully reconstructed state
- Partially reconstructed state
- Inferred state
- Unavailable state

Never fabricates missing historical data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.elrs.checkpoint import ExtendedCheckpoint, ELSCheckpointManager
from arrc.elrs.store import ELRSStore
from arrc.elrs.timeline import ExecutionTimelineService


@dataclass
class ReconstructionState:
    """Structured representation of a recovered execution state."""

    objective_id: str
    session_id: Optional[str] = None
    reconstruction_level: str = "unavailable"
    confidence: float = 0.0

    # Task states
    completed_tasks: list[str] = field(default_factory=list)
    in_progress_tasks: list[str] = field(default_factory=list)
    failed_tasks: list[str] = field(default_factory=list)
    blocked_tasks: list[str] = field(default_factory=list)

    # Workflow state
    workflow_id: Optional[str] = None
    completed_nodes: list[str] = field(default_factory=list)
    pending_nodes: list[str] = field(default_factory=list)
    blocked_nodes: list[str] = field(default_factory=list)

    # Checkpoint state
    latest_checkpoint_id: Optional[str] = None
    checkpoint_valid: bool = False
    checkpoint_classification: Optional[str] = None
    checkpoint_limitations: list[str] = field(default_factory=list)

    # Artifact state
    verified_artifacts: list[str] = field(default_factory=list)
    unverified_artifacts: list[str] = field(default_factory=list)

    # Verification state
    verification_plans: list[str] = field(default_factory=list)
    verification_runs: list[str] = field(default_factory=list)
    stale_evidence: list[str] = field(default_factory=list)

    # Agent state
    active_agents: list[str] = field(default_factory=list)
    failed_agents: list[str] = field(default_factory=list)

    # Workspace state
    workspace_references: list[str] = field(default_factory=list)
    change_set_references: list[str] = field(default_factory=list)

    # Resume information
    eligible_resume_points: list[str] = field(default_factory=list)
    resume_from_checkpoint_id: Optional[str] = None
    resume_can_proceed: bool = False

    # Uncertainty
    missing_data: list[str] = field(default_factory=list)
    inferred_data: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def is_fully_reconstructed(self) -> bool:
        return self.reconstruction_level == "fully_reconstructed"

    def can_resume(self) -> bool:
        return self.resume_can_proceed and self.checkpoint_valid

    def has_uncertainty(self) -> bool:
        return self.reconstruction_level != "fully_reconstructed"


class StateReconstructionEngine:
    """Reconstructs execution state from checkpoints and subsequent events."""

    def __init__(
        self,
        store: ELRSStore,
        checkpoint_manager: ELSCheckpointManager,
        timeline_service: ExecutionTimelineService,
    ) -> None:
        self.store = store
        self.checkpoint_manager = checkpoint_manager
        self.timeline_service = timeline_service

    def reconstruct(
        self,
        objective_id: str,
    ) -> ReconstructionState:
        """Reconstruct the execution state for an objective.

        Uses:
        1. Latest valid checkpoint as the baseline
        2. Subsequent execution events to advance the state
        3. Referenced artifacts, workspace, ChangeSet records
        4. Verification evidence from CEFS

        Never fabricates missing data — returns explicit uncertainty.
        """
        state = ReconstructionState(
            objective_id=objective_id,
            reconstruction_level="unavailable",
            confidence=0.0,
        )

        # Get all events for this objective
        events = self.store.list_events(objective_id=objective_id, limit=10000)

        if not events:
            state.reconstruction_level = "unavailable"
            state.confidence = 0.0
            state.limitations.append("No execution events recorded for this objective")
            state.missing_data.append("all_events")
            return state

        # Get session ID from first event
        state.session_id = events[0].get("session_id")

        # Find latest valid checkpoint
        valid_checkpoints = self.checkpoint_manager.list_valid_checkpoints(objective_id)
        latest_valid = None
        for cp in valid_checkpoints:
            if cp["valid"]:
                latest_valid = cp
                break

        if latest_valid:
            state.latest_checkpoint_id = latest_valid["checkpoint_id"]
            state.checkpoint_valid = True
            state.checkpoint_classification = latest_valid["classification"]
            state.checkpoint_limitations = latest_valid.get("reasons", [])
            state.resume_from_checkpoint_id = latest_valid["checkpoint_id"]

            # Check if checkpoint is eligible for resume
            if latest_valid["classification"] in ("VALID", "VALID_WITH_LIMITATIONS"):
                state.resume_can_proceed = True
                state.eligible_resume_points.append(latest_valid["checkpoint_id"])

        # Process events chronologically
        for ev in events:
            etype = ev["event_type"]
            payload = self._parse_json(ev.get("payload"))

            if etype == "workflow.created":
                state.workflow_id = ev.get("workflow_id")
            elif etype == "workflow.node.completed":
                node_id = ev.get("workflow_node_id")
                if node_id:
                    state.completed_nodes.append(node_id)
                    if node_id in state.pending_nodes:
                        state.pending_nodes.remove(node_id)
            elif etype == "workflow.node.started":
                node_id = ev.get("workflow_node_id")
                if node_id and node_id not in state.completed_nodes:
                    state.pending_nodes.append(node_id)
            elif etype == "workflow.blocked":
                node_id = ev.get("workflow_node_id")
                if node_id:
                    state.blocked_nodes.append(node_id)

            # Task state
            tid = ev.get("task_id")
            if etype == "workflow.node.completed" and tid:
                if tid in state.in_progress_tasks:
                    state.in_progress_tasks.remove(tid)
                state.completed_tasks.append(tid)
            elif etype == "workflow.node.started" and tid:
                if tid not in state.completed_tasks:
                    state.in_progress_tasks.append(tid)
            elif etype == "agent.failed" and tid:
                state.failed_tasks.append(tid)
                if tid in state.in_progress_tasks:
                    state.in_progress_tasks.remove(tid)
            elif etype == "workflow.blocked" and tid:
                state.blocked_tasks.append(tid)

            # Agent state
            aid = ev.get("agent_id")
            if aid:
                if etype == "agent.failed":
                    if aid not in state.failed_agents:
                        state.failed_agents.append(aid)
                    if aid in state.active_agents:
                        state.active_agents.remove(aid)
                elif etype == "agent.started":
                    if aid not in state.active_agents:
                        state.active_agents.append(aid)

            # Workspace and ChangeSet
            ws = ev.get("workspace_id")
            if ws and ws not in state.workspace_references:
                state.workspace_references.append(ws)
            cs = ev.get("change_set_id")
            if cs and cs not in state.change_set_references:
                state.change_set_references.append(cs)

            # Verification
            if etype == "verification.plan.created":
                vp_id = payload.get("plan_id") or ev.get("event_id")
                if vp_id and vp_id not in state.verification_plans:
                    state.verification_plans.append(vp_id)
            if etype == "verification.quality_gate.executed":
                vr_id = ev.get("verification_run_id")
                if vr_id and vr_id not in state.verification_runs:
                    state.verification_runs.append(vr_id)
                status = payload.get("status", "")
                if status != "passed":
                    evidence_id = payload.get("evidence_id")
                    if evidence_id:
                        state.stale_evidence.append(evidence_id)

        # Remove completed from in-progress
        state.in_progress_tasks = [t for t in state.in_progress_tasks if t not in state.completed_tasks]

        # Assess reconstruction quality
        total_events = len(events)
        has_checkpoint = latest_valid is not None
        has_verification = len(state.verification_runs) > 0

        if has_checkpoint and has_verification:
            state.reconstruction_level = "fully_reconstructed"
            state.confidence = 0.9
        elif has_checkpoint:
            state.reconstruction_level = "partially_reconstructed"
            state.confidence = 0.7
        elif has_verification:
            state.reconstruction_level = "partially_reconstructed"
            state.confidence = 0.6
        else:
            state.reconstruction_level = "inferred"
            state.confidence = 0.4
            state.inferred_data.append("state inferred from events without checkpoint baseline")

        # Identify missing data
        if not has_checkpoint:
            state.missing_data.append("checkpoint_baseline")
            state.limitations.append("No valid checkpoint — state reconstruction depends entirely on event replay")
        if not has_verification:
            state.missing_data.append("verification_evidence")
            state.limitations.append("No verification evidence — cannot confirm change validity")

        # Check for inferred provenance
        inferred_events = [e for e in events if e.get("provenance") == "inferred"]
        if inferred_events:
            state.inferred_data.append(f"{len(inferred_events)} events have inferred provenance")
            state.limitations.append("Some events were not directly observed — reconstruction may be incomplete")

        return state

    def reconstruct_from_checkpoint(
        self,
        checkpoint_id: str,
    ) -> ReconstructionState:
        """Reconstruct state starting from a specific checkpoint.

        Replays events that occurred after the checkpoint's creation
        timestamp to advance the state beyond the checkpoint baseline.
        """
        checkpoint = self.checkpoint_manager.get_checkpoint(checkpoint_id)
        if checkpoint is None:
            return ReconstructionState(
                objective_id="",
                reconstruction_level="unavailable",
                confidence=0.0,
                limitations=[f"Checkpoint {checkpoint_id} not found"],
            )

        objective_id = checkpoint.objective_id

        # Get events after the checkpoint
        events = self.store.list_events(
            objective_id=objective_id,
            limit=10000,
        )

        # Filter to events after checkpoint creation (by sequence number or timestamp)
        checkpoint_seq = checkpoint.execution_sequence_position
        post_checkpoint_events = [
            e for e in events
            if e.get("sequence_number", 0) > checkpoint_seq
        ]

        # Start with checkpoint-based state
        state = self.reconstruct(objective_id)

        # Override with checkpoint data
        state.latest_checkpoint_id = checkpoint_id
        state.checkpoint_valid = True
        state.checkpoint_classification = checkpoint.recovery_eligibility
        state.resume_from_checkpoint_id = checkpoint_id

        if checkpoint.recovery_eligibility == "ELIGIBLE":
            state.resume_can_proceed = True
            state.eligible_resume_points.append(checkpoint_id)

        # Merge checkpoint's task state
        checkpoint_task_state = checkpoint.task_state
        if checkpoint_task_state:
            # Add checkpoint's completed tasks that might not be in events
            cp_completed = checkpoint_task_state.get("completed_tasks", [])
            for tid in cp_completed:
                if tid not in state.completed_tasks:
                    state.completed_tasks.append(tid)

        # Apply post-checkpoint events
        for ev in post_checkpoint_events:
            etype = ev["event_type"]
            tid = ev.get("task_id")
            if etype == "workflow.node.completed" and tid:
                if tid not in state.completed_tasks:
                    state.completed_tasks.append(tid)
            elif etype == "agent.failed" and tid:
                if tid not in state.failed_tasks:
                    state.failed_tasks.append(tid)

        # Adjust confidence based on checkpoint validity
        if checkpoint.recovery_eligibility == "ELIGIBLE":
            state.confidence = min(state.confidence + 0.1, 0.95)
        elif checkpoint.recovery_eligibility == "LIMITED":
            state.confidence = min(state.confidence, 0.7)
            state.limitations.append("Checkpoint has limitations — resume may be partial")

        return state

    def get_resume_plan(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Get a resume plan for an interrupted objective.

        Identifies:
        - Where to resume from (checkpoint)
        - What still needs to be done
        - What can be skipped (already completed)
        - What needs re-verification
        - What is unsafe to resume
        """
        state = self.reconstruct(objective_id)

        resume_plan = {
            "objective_id": objective_id,
            "can_resume": state.can_resume(),
            "resume_from_checkpoint": state.resume_from_checkpoint_id,
            "checkpoint_valid": state.checkpoint_valid,
            "checkpoint_classification": state.checkpoint_classification,
            "reconstruction_level": state.reconstruction_level,
            "confidence": state.confidence,

            # What's already done
            "completed_tasks": state.completed_tasks,
            "completed_nodes": state.completed_nodes,
            "verified_artifacts": state.verified_artifacts,

            # What remains
            "in_progress_tasks": state.in_progress_tasks,
            "pending_nodes": state.pending_nodes,
            "blocked_tasks": state.blocked_tasks,
            "blocked_nodes": state.blocked_nodes,
            "failed_tasks": state.failed_tasks,
            "unverified_artifacts": state.unverified_artifacts,
            "stale_evidence": state.stale_evidence,

            # Resume guidance
            "eligible_resume_points": state.eligible_resume_points,
            "resume_can_proceed": state.resume_can_proceed,
            "requires_re_verification": state.stale_evidence,
            "requires_manual_review": state.failed_tasks or state.blocked_tasks,

            # Uncertainty
            "has_uncertainty": state.has_uncertainty(),
            "missing_data": state.missing_data,
            "inferred_data": state.inferred_data,
            "limitations": state.limitations,
        }

        # Add warnings
        warnings: list[str] = []
        if state.has_uncertainty():
            warnings.append("State reconstruction is not fully verified — proceed with caution")
        if state.stale_evidence:
            warnings.append(f"{len(state.stale_evidence)} evidence records are stale — re-verification required before relying on results")
        if state.checkpoint_limitations:
            warnings.append(f"Checkpoint has {len(state.checkpoint_limitations)} limitation(s)")
        if not state.resume_can_proceed:
            warnings.append("Resume cannot proceed automatically — manual review required")

        resume_plan["warnings"] = warnings
        return resume_plan

    @staticmethod
    def _parse_json(value: Any) -> Any:
        if value is None or value == "":
            return {}
        if isinstance(value, dict):
            return value
        try:
            import json
            return json.loads(value)
        except (ValueError, TypeError):
            return {}
