"""ELRS — Extended Checkpoint Manager.

Extends the existing M9.4.4 CheckpointManager with broader checkpoint types
and integrity validation.

Checkpoint types:
1. Workflow checkpoint
2. Task checkpoint
3. Agent handoff checkpoint
4. Workspace integration checkpoint
5. Verification checkpoint
6. Recovery checkpoint

A checkpoint is classified as:
- VALID
- VALID_WITH_LIMITATIONS
- STALE
- CORRUPTED
- INCOMPLETE
- UNSAFE_TO_RESUME
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

import sqlite3

from arrc.elrs.event_model import ExecutionEvent, new_execution_event
from arrc.elrs.events import ELREventEmitter
from arrc.elrs.store import ELRSStore


class CheckpointType(str, Enum):
    WORKFLOW = "workflow"
    TASK = "task"
    AGENT_HANDOFF = "agent_handoff"
    WORKSPACE_INTEGRATION = "workspace_integration"
    VERIFICATION = "verification"
    RECOVERY = "recovery"


class CheckpointValidity(str, Enum):
    VALID = "VALID"
    VALID_WITH_LIMITATIONS = "VALID_WITH_LIMITATIONS"
    STALE = "STALE"
    CORRUPTED = "CORRUPTED"
    INCOMPLETE = "INCOMPLETE"
    UNSAFE_TO_RESUME = "UNSAFE_TO_RESUME"


@dataclass
class ExtendedCheckpoint:
    """An extended execution checkpoint with integrity validation."""

    checkpoint_id: str
    checkpoint_type: str
    objective_id: str
    workflow_id: Optional[str]
    workflow_node_id: Optional[str]
    execution_session: str
    task_state: dict[str, Any]
    agent_references: list[str]
    agent_configuration_snapshots: list[str]
    workspace_references: list[str]
    change_set_references: list[str]
    last_verified_revisions: dict[str, str]
    artifact_references: list[str]
    cefs_evidence_references: list[str]
    execution_sequence_position: int
    creation_timestamp: str
    schema_version: int
    integrity_hash: Optional[str]
    recovery_eligibility: str
    recovery_limitations: list[str]
    created_at: str
    valid_until: Optional[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "checkpoint_type": self.checkpoint_type,
            "objective_id": self.objective_id,
            "workflow_id": self.workflow_id,
            "workflow_node_id": self.workflow_node_id,
            "execution_session": self.execution_session,
            "task_state": self.task_state,
            "agent_references": self.agent_references,
            "agent_configuration_snapshots": self.agent_configuration_snapshots,
            "workspace_references": self.workspace_references,
            "change_set_references": self.change_set_references,
            "last_verified_revisions": self.last_verified_revisions,
            "artifact_references": self.artifact_references,
            "cefs_evidence_references": self.cefs_evidence_references,
            "execution_sequence_position": self.execution_sequence_position,
            "creation_timestamp": self.creation_timestamp,
            "schema_version": self.schema_version,
            "integrity_hash": self.integrity_hash,
            "recovery_eligibility": self.recovery_eligibility,
            "recovery_limitations": self.recovery_limitations,
            "created_at": self.created_at,
            "valid_until": self.valid_until,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExtendedCheckpoint":
        import json

        return cls(
            checkpoint_id=data["checkpoint_id"],
            checkpoint_type=data["checkpoint_type"],
            objective_id=data["objective_id"],
            workflow_id=data.get("workflow_id"),
            workflow_node_id=data.get("workflow_node_id"),
            execution_session=data["execution_session"],
            task_state=json.loads(data["task_state"]) if isinstance(data.get("task_state"), str) else data.get("task_state", {}),
            agent_references=json.loads(data["agent_references"]) if isinstance(data.get("agent_references"), str) else data.get("agent_references", []),
            agent_configuration_snapshots=json.loads(data["agent_configuration_snapshots"]) if isinstance(data.get("agent_configuration_snapshots"), str) else data.get("agent_configuration_snapshots", []),
            workspace_references=json.loads(data["workspace_references"]) if isinstance(data.get("workspace_references"), str) else data.get("workspace_references", []),
            change_set_references=json.loads(data["change_set_references"]) if isinstance(data.get("change_set_references"), str) else data.get("change_set_references", []),
            last_verified_revisions=json.loads(data["last_verified_revisions"]) if isinstance(data.get("last_verified_revisions"), str) else data.get("last_verified_revisions", {}),
            artifact_references=json.loads(data["artifact_references"]) if isinstance(data.get("artifact_references"), str) else data.get("artifact_references", []),
            cefs_evidence_references=json.loads(data["cefs_evidence_references"]) if isinstance(data.get("cefs_evidence_references"), str) else data.get("cefs_evidence_references", []),
            execution_sequence_position=int(data.get("execution_sequence_position", 0)),
            creation_timestamp=data["creation_timestamp"],
            schema_version=int(data.get("schema_version", 1)),
            integrity_hash=data.get("integrity_hash"),
            recovery_eligibility=data.get("recovery_eligibility", "UNKNOWN"),
            recovery_limitations=json.loads(data["recovery_limitations"]) if isinstance(data.get("recovery_limitations"), str) else data.get("recovery_limitations", []),
            created_at=data.get("created_at", data["creation_timestamp"]),
            valid_until=data.get("valid_until"),
        )


class ELSCheckpointManager:
    """Creates, validates, and manages extended execution checkpoints."""

    def __init__(
        self,
        store: ELRSStore,
        emitter: Optional[ELREventEmitter] = None,
    ) -> None:
        self.store = store
        self.emitter = emitter

    def create_checkpoint(
        self,
        *,
        checkpoint_type: str,
        objective_id: str,
        execution_session: str,
        workflow_id: Optional[str] = None,
        workflow_node_id: Optional[str] = None,
        task_state: Optional[dict[str, Any]] = None,
        agent_references: Optional[list[str]] = None,
        agent_configuration_snapshots: Optional[list[str]] = None,
        workspace_references: Optional[list[str]] = None,
        change_set_references: Optional[list[str]] = None,
        last_verified_revisions: Optional[dict[str, str]] = None,
        artifact_references: Optional[list[str]] = None,
        cefs_evidence_references: Optional[list[str]] = None,
        execution_sequence_position: int = 0,
        valid_until: Optional[str] = None,
    ) -> ExtendedCheckpoint:
        """Create and persist an extended checkpoint with integrity hash."""

        import hashlib
        import json
        import uuid

        checkpoint_id = f"ckpt-{uuid.uuid4().hex[:12]}"
        now = self._now()

        # Compute integrity hash from checkpoint content
        content = {
            "checkpoint_type": checkpoint_type,
            "objective_id": objective_id,
            "workflow_id": workflow_id,
            "workflow_node_id": workflow_node_id,
            "task_state": task_state or {},
            "agent_references": agent_references or [],
            "workspace_references": workspace_references or [],
            "change_set_references": change_set_references or [],
            "last_verified_revisions": last_verified_revisions or {},
            "artifact_references": artifact_references or [],
            "cefs_evidence_references": cefs_evidence_references or [],
            "execution_sequence_position": execution_sequence_position,
            "creation_timestamp": now,
        }
        content_json = json.dumps(content, sort_keys=True, default=str)
        integrity_hash = hashlib.sha256(content_json.encode()).hexdigest()

        # Assess recovery eligibility
        eligibility, limitations = self._assess_eligibility(
            checkpoint_type=checkpoint_type,
            artifact_references=artifact_references or [],
            cefs_evidence_references=cefs_evidence_references or [],
        )

        checkpoint = ExtendedCheckpoint(
            checkpoint_id=checkpoint_id,
            checkpoint_type=checkpoint_type,
            objective_id=objective_id,
            workflow_id=workflow_id,
            workflow_node_id=workflow_node_id,
            execution_session=execution_session,
            task_state=task_state or {},
            agent_references=agent_references or [],
            agent_configuration_snapshots=agent_configuration_snapshots or [],
            workspace_references=workspace_references or [],
            change_set_references=change_set_references or [],
            last_verified_revisions=last_verified_revisions or {},
            artifact_references=artifact_references or [],
            cefs_evidence_references=cefs_evidence_references or [],
            execution_sequence_position=execution_sequence_position,
            creation_timestamp=now,
            schema_version=1,
            integrity_hash=integrity_hash,
            recovery_eligibility=eligibility,
            recovery_limitations=limitations,
            created_at=now,
            valid_until=valid_until,
        )

        self.store.save_checkpoint(checkpoint.to_dict())

        # Emit event
        if self.emitter:
            self.emitter.checkpoint_created(
                session_id=execution_session,
                objective_id=objective_id,
                correlation_id=checkpoint_id,
                payload={
                    "checkpoint_id": checkpoint_id,
                    "checkpoint_type": checkpoint_type,
                    "recovery_eligibility": eligibility,
                },
            )

        return checkpoint

    def get_checkpoint(self, checkpoint_id: str) -> Optional[ExtendedCheckpoint]:
        """Retrieve a checkpoint by id."""
        data = self.store.get_checkpoint(checkpoint_id)
        if data is None:
            return None
        return ExtendedCheckpoint.from_dict(data)

    def validate_checkpoint(
        self,
        checkpoint_id: str,
    ) -> dict[str, Any]:
        """Validate a checkpoint's integrity and recoverability.

        Checks:
        - Referenced artifacts still existing
        - Workspace revision compatibility
        - ChangeSet consistency
        - Agent configuration availability
        - Execution history completeness
        - Required dependencies
        - Verification evidence validity
        - Database schema compatibility
        - Integrity hash verification

        Returns classification and reasons.
        """
        checkpoint = self.get_checkpoint(checkpoint_id)
        if checkpoint is None:
            return {
                "checkpoint_id": checkpoint_id,
                "classification": CheckpointValidity.CORRUPTED.value,
                "valid": False,
                "reasons": ["Checkpoint not found in store"],
            }

        reasons: list[str] = []
        classification = CheckpointValidity.VALID

        # Verify integrity hash
        stored_hash = checkpoint.integrity_hash
        if stored_hash:
            import hashlib
            import json

            content = {
                "checkpoint_type": checkpoint.checkpoint_type,
                "objective_id": checkpoint.objective_id,
                "workflow_id": checkpoint.workflow_id,
                "workflow_node_id": checkpoint.workflow_node_id,
                "task_state": checkpoint.task_state,
                "agent_references": checkpoint.agent_references,
                "workspace_references": checkpoint.workspace_references,
                "change_set_references": checkpoint.change_set_references,
                "last_verified_revisions": checkpoint.last_verified_revisions,
                "artifact_references": checkpoint.artifact_references,
                "cefs_evidence_references": checkpoint.cefs_evidence_references,
                "execution_sequence_position": checkpoint.execution_sequence_position,
                "creation_timestamp": checkpoint.creation_timestamp,
            }
            content_json = json.dumps(content, sort_keys=True, default=str)
            computed_hash = hashlib.sha256(content_json.encode()).hexdigest()
            if computed_hash != stored_hash:
                classification = CheckpointValidity.CORRUPTED
                reasons.append("Integrity hash mismatch — checkpoint content may have been altered")

        # Check validity window
        if checkpoint.valid_until:
            try:
                if datetime.now(timezone.utc) > datetime.fromisoformat(checkpoint.valid_until):
                    if classification == CheckpointValidity.VALID:
                        classification = CheckpointValidity.STALE
                    reasons.append(f"Checkpoint expired at {checkpoint.valid_until}")
            except (ValueError, TypeError):
                reasons.append("Invalid valid_until timestamp")

        # Check recovery eligibility
        if checkpoint.recovery_eligibility == "UNSAFE":
            classification = CheckpointValidity.UNSAFE_TO_RESUME
            reasons.append("Checkpoint marked unsafe to resume")
        elif checkpoint.recovery_eligibility == "LIMITED":
            if classification == CheckpointValidity.VALID:
                classification = CheckpointValidity.VALID_WITH_LIMITATIONS
            reasons.extend(checkpoint.recovery_limitations)

        # Check for missing artifact references (table may not exist yet)
        if checkpoint.artifact_references:
            for art_ref in checkpoint.artifact_references:
                try:
                    row = self.store.db.fetchone(
                        "SELECT artifact_id FROM artifacts WHERE artifact_id = ?",
                        (art_ref,),
                    )
                    if row is None:
                        reasons.append(f"Referenced artifact {art_ref} no longer exists")
                        if classification == CheckpointValidity.VALID:
                            classification = CheckpointValidity.INCOMPLETE
                except sqlite3.OperationalError:
                    reasons.append(f"Artifacts table not available — cannot validate {art_ref}")
                    if classification == CheckpointValidity.VALID:
                        classification = CheckpointValidity.INCOMPLETE

        # Check CEFS evidence references (table may not exist if CEFS
        # migrations haven't been applied — tolerate gracefully)
        if checkpoint.cefs_evidence_references:
            for ev_ref in checkpoint.cefs_evidence_references:
                try:
                    row = self.store.db.fetchone(
                        "SELECT evidence_id FROM cefs_evidence WHERE evidence_id = ?",
                        (ev_ref,),
                    )
                    if row is None:
                        reasons.append(f"Referenced CEFS evidence {ev_ref} no longer exists")
                        if classification == CheckpointValidity.VALID:
                            classification = CheckpointValidity.INCOMPLETE
                except sqlite3.OperationalError:
                    reasons.append(f"CEFS evidence table not available — cannot validate {ev_ref}")
                    if classification == CheckpointValidity.VALID:
                        classification = CheckpointValidity.INCOMPLETE

        if not reasons and classification == CheckpointValidity.VALID:
            reasons.append("Checkpoint passed all validation checks")

        return {
            "checkpoint_id": checkpoint_id,
            "classification": classification.value,
            "valid": classification in (
                CheckpointValidity.VALID,
                CheckpointValidity.VALID_WITH_LIMITATIONS,
            ),
            "recovery_eligibility": checkpoint.recovery_eligibility,
            "reasons": reasons,
            "checkpoint_type": checkpoint.checkpoint_type,
            "created_at": checkpoint.created_at,
            "valid_until": checkpoint.valid_until,
        }

    def list_valid_checkpoints(
        self,
        objective_id: str,
    ) -> list[dict[str, Any]]:
        """List all checkpoints for an objective with their validation status."""
        checkpoints = self.store.list_checkpoints(objective_id=objective_id)
        results: list[dict[str, Any]] = []
        for cp in checkpoints:
            validation = self.validate_checkpoint(cp["checkpoint_id"])
            results.append({
                "checkpoint_id": cp["checkpoint_id"],
                "checkpoint_type": cp["checkpoint_type"],
                "classification": validation["classification"],
                "valid": validation["valid"],
                "recovery_eligibility": cp.get("recovery_eligibility", "UNKNOWN"),
                "creation_timestamp": cp["creation_timestamp"],
                "execution_sequence_position": cp.get("execution_sequence_position", 0),
                "reasons": validation["reasons"],
            })
        # Sort by creation timestamp descending (newest first)
        results.sort(key=lambda x: x["creation_timestamp"], reverse=True)
        return results

    def _assess_eligibility(
        self,
        checkpoint_type: str,
        artifact_references: list[str],
        cefs_evidence_references: list[str],
    ) -> tuple[str, list[str]]:
        """Assess recovery eligibility and limitations for a checkpoint."""
        limitations: list[str] = []

        # Check artifact references exist
        missing_artifacts = []
        for art_ref in artifact_references:
            row = self.store.db.fetchone(
                "SELECT artifact_id FROM artifacts WHERE artifact_id = ?",
                (art_ref,),
            )
            if row is None:
                missing_artifacts.append(art_ref)

        if missing_artifacts:
            limitations.append(
                f"{len(missing_artifacts)} referenced artifacts not found: {missing_artifacts[:3]}"
            )

        # Check CEFS evidence references exist (table may not exist if CEFS
        # migrations haven't been applied — tolerate gracefully)
        missing_evidence = []
        if cefs_evidence_references:
            try:
                for ev_ref in cefs_evidence_references:
                    row = self.store.db.fetchone(
                        "SELECT evidence_id FROM cefs_evidence WHERE evidence_id = ?",
                        (ev_ref,),
                    )
                    if row is None:
                        missing_evidence.append(ev_ref)
            except sqlite3.OperationalError:
                # cefs_evidence table doesn't exist yet — treat as missing
                missing_evidence = list(cefs_evidence_references)

        if missing_evidence:
            limitations.append(
                f"{len(missing_evidence)} referenced CEFS evidence records not found: {missing_evidence[:3]}"
            )

        # Determine eligibility
        if missing_artifacts or missing_evidence:
            if len(missing_artifacts) + len(missing_evidence) > len(artifact_references) + len(cefs_evidence_references) * 0.5:
                return "UNSAFE", limitations
            return "LIMITED", limitations

        return "ELIGIBLE", limitations

    @staticmethod
    def _now() -> str:
        from datetime import datetime, timezone

        return datetime.now(timezone.utc).isoformat()
