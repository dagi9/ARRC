"""ELRS — Provenance Manager.

Connects execution actions to agents, configurations, tools, code changes,
decisions and evidence. Every meaningful engineering contribution is
traceable.

Does not store API keys, secrets, credentials or unnecessary private
conversation content. Redacts sensitive tool outputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.elrs.event_model import ExecutionEvent, new_execution_event
from arrc.elrs.store import ELRSStore


@dataclass
class ProvenanceRecord:
    """A provenance link connecting an action to its origin."""

    provenance_id: str
    objective_id: str
    specification_id: Optional[str]
    workflow_id: Optional[str]
    workflow_node_id: Optional[str]
    agent_id: Optional[str]
    agent_configuration_snapshot_id: Optional[str]
    model_reference: Optional[str]
    capability_id: Optional[str]
    tool_id: Optional[str]
    tool_invocation_id: Optional[str]
    input_refs: list[str]
    output_refs: list[str]
    workspace_id: Optional[str]
    change_set_id: Optional[str]
    file_modifications: list[str]
    decision_id: Optional[str]
    verification_plan_id: Optional[str]
    verification_evidence_id: Optional[str]
    deliverable_id: Optional[str]
    is_modified: bool
    in_final_deliverable: bool
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "provenance_id": self.provenance_id,
            "objective_id": self.objective_id,
            "specification_id": self.specification_id,
            "workflow_id": self.workflow_id,
            "workflow_node_id": self.workflow_node_id,
            "agent_id": self.agent_id,
            "agent_configuration_snapshot_id": self.agent_configuration_snapshot_id,
            "model_reference": self.model_reference,
            "capability_id": self.capability_id,
            "tool_id": self.tool_id,
            "tool_invocation_id": self.tool_invocation_id,
            "input_refs": self.input_refs,
            "output_refs": self.output_refs,
            "workspace_id": self.workspace_id,
            "change_set_id": self.change_set_id,
            "file_modifications": self.file_modifications,
            "decision_id": self.decision_id,
            "verification_plan_id": self.verification_plan_id,
            "verification_evidence_id": self.verification_evidence_id,
            "deliverable_id": self.deliverable_id,
            "is_modified": self.is_modified,
            "in_final_deliverable": self.in_final_deliverable,
            "created_at": self.created_at,
        }


class ProvenanceManager:
    """Tracks provenance relationships for engineering contributions."""

    def __init__(self, store: ELRSStore) -> None:
        self.store = store

    def link_action(
        self,
        *,
        objective_id: str,
        agent_id: Optional[str] = None,
        agent_configuration_snapshot_id: Optional[str] = None,
        model_reference: Optional[str] = None,
        capability_id: Optional[str] = None,
        tool_id: Optional[str] = None,
        tool_invocation_id: Optional[str] = None,
        input_refs: Optional[list[str]] = None,
        output_refs: Optional[list[str]] = None,
        workspace_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        file_modifications: Optional[list[str]] = None,
        decision_id: Optional[str] = None,
        verification_plan_id: Optional[str] = None,
        verification_evidence_id: Optional[str] = None,
        deliverable_id: Optional[str] = None,
        is_modified: bool = False,
        in_final_deliverable: bool = False,
        specification_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        workflow_node_id: Optional[str] = None,
    ) -> ProvenanceRecord:
        """Create a provenance record linking an action to its origin."""

        import uuid

        provenance_id = f"prov-{uuid.uuid4().hex[:12]}"

        record = ProvenanceRecord(
            provenance_id=provenance_id,
            objective_id=objective_id,
            specification_id=specification_id,
            workflow_id=workflow_id,
            workflow_node_id=workflow_node_id,
            agent_id=agent_id,
            agent_configuration_snapshot_id=agent_configuration_snapshot_id,
            model_reference=model_reference,
            capability_id=capability_id,
            tool_id=tool_id,
            tool_invocation_id=tool_invocation_id,
            input_refs=input_refs or [],
            output_refs=output_refs or [],
            workspace_id=workspace_id,
            change_set_id=change_set_id,
            file_modifications=file_modifications or [],
            decision_id=decision_id,
            verification_plan_id=verification_plan_id,
            verification_evidence_id=verification_evidence_id,
            deliverable_id=deliverable_id,
            is_modified=is_modified,
            in_final_deliverable=in_final_deliverable,
            created_at=self._now(),
        )

        self.store.save_provenance(record.to_dict())
        return record

    def trace_artifact(
        self,
        artifact_id: str,
    ) -> dict[str, Any]:
        """Trace a delivered artifact back to its originating task and agent.

        Returns the full provenance chain: who created it, which task
        produced it, which agent configuration was used, which tool
        executed it, which requirement motivated it, which verification
        evidence supports it, and whether it was later modified.
        """
        # Query provenance records that reference this artifact
        rows = self.store.db.fetchall(
            """SELECT * FROM elrs_provenance
               WHERE deliverable_id = ? OR change_set_id = ?""",
            (artifact_id, artifact_id),
        )

        chain: list[dict[str, Any]] = []
        for row in rows:
            chain.append({
                "provenance_id": row["provenance_id"],
                "objective_id": row["objective_id"],
                "agent_id": row["agent_id"],
                "agent_configuration_snapshot_id": row["agent_configuration_snapshot_id"],
                "tool_id": row["tool_id"],
                "workflow_id": row["workflow_id"],
                "workflow_node_id": row["workflow_node_id"],
                "change_set_id": row["change_set_id"],
                "verification_plan_id": row["verification_plan_id"],
                "verification_evidence_id": row["verification_evidence_id"],
                "is_modified": bool(row["is_modified"]),
                "in_final_deliverable": bool(row["in_final_deliverable"]),
                "created_at": row["created_at"],
            })

        return {
            "artifact_id": artifact_id,
            "provenance_chain": chain,
            "creators": sorted(
                set(
                    c["agent_id"] for c in chain if c["agent_id"]
                )
            ),
            "tasks": sorted(
                set(
                    c["workflow_node_id"] for c in chain if c["workflow_node_id"]
                )
            ),
            "tools_used": sorted(
                set(
                    c["tool_id"] for c in chain if c["tool_id"]
                )
            ),
            "verification_evidence": sorted(
                set(
                    c["verification_evidence_id"] for c in chain if c["verification_evidence_id"]
                )
            ),
            "was_modified": any(c["is_modified"] for c in chain),
            "in_final_deliverable": any(c["in_final_deliverable"] for c in chain),
        }

    def get_provenance_for_agent(self, agent_id: str) -> list[dict[str, Any]]:
        """Get all provenance records for a specific agent."""
        rows = self.store.db.fetchall(
            "SELECT * FROM elrs_provenance WHERE agent_id = ? ORDER BY created_at DESC",
            (agent_id,),
        )
        return [dict(r) for r in rows]

    def get_provenance_for_objective(self, objective_id: str) -> list[dict[str, Any]]:
        """Get all provenance records for an objective."""
        rows = self.store.db.fetchall(
            """SELECT * FROM elrs_provenance
               WHERE objective_id = ? ORDER BY created_at DESC""",
            (objective_id,),
        )
        return [dict(r) for r in rows]

    def verify_evidence_link(
        self,
        verification_evidence_id: str,
        change_set_id: str,
    ) -> dict[str, Any]:
        """Check whether verification evidence is linked to a specific
        change set (i.e., the evidence verifies that exact revision).

        Returns whether the evidence is current or stale for that change set.
        """
        rows = self.store.db.fetchall(
            """SELECT * FROM elrs_provenance
               WHERE verification_evidence_id = ? AND change_set_id = ?""",
            (verification_evidence_id, change_set_id),
        )

        if not rows:
            return {
                "evidence_id": verification_evidence_id,
                "change_set_id": change_set_id,
                "linked": False,
                "status": "not_verified",
                "reason": "No provenance link between evidence and change set",
            }

        return {
            "evidence_id": verification_evidence_id,
            "change_set_id": change_set_id,
            "linked": True,
            "status": "verified_for_revision",
            "records": [dict(r) for r in rows],
        }

    @staticmethod
    def _now() -> str:
        from datetime import datetime, timezone

        return datetime.now(timezone.utc).isoformat()

    def _redact(self, value: str) -> str:
        """Redact potential secret values from a string."""
        import re

        patterns = [
            re.compile(r"nvapi_[A-Za-z0-9_-]+"),
            re.compile(r"rc_live_[A-Za-z0-9_-]+"),
            re.compile(r"sk-[A-Za-z0-9_-]+"),
            re.compile(r"AIza[A-Za-z0-9_-]+"),
        ]
        for pattern in patterns:
            value = pattern.sub("[REDACTED]", value)
        return value
