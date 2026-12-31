"""M-Ma'ed — Failure and recovery coordination.

Integrates with existing recovery mechanisms. Preserves task ownership
history, enables handoff to replacement agents, and transfers context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID, TaskID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RecoveryStatus(str, Enum):
    """Status of a recovery handoff."""

    PENDING = "pending"           # handoff awaiting replacement agent
    IN_PROGRESS = "in_progress"   # replacement agent being onboarded
    COMPLETED = "completed"       # handoff complete
    FAILED = "failed"             # handoff could not be completed
    CANCELLED = "cancelled"       # handoff cancelled


@dataclass
class HandoffRecord:
    """A recovery handoff record for a failed agent's tasks."""

    handoff_id: str
    session_id: SessionID
    failed_agent_id: AgentID
    replacement_agent_id: Optional[AgentID] = None
    tasks_transferred: list[TaskID] = field(default_factory=list)
    context_transferred: list[str] = field(default_factory=list)
    verified_findings_transferred: list[str] = field(default_factory=list)
    unverified_findings_noted: list[str] = field(default_factory=list)
    status: RecoveryStatus = RecoveryStatus.PENDING
    created_at: str = field(default_factory=_now)
    completed_at: Optional[str] = None
    notes: Optional[str] = None

    def is_verified_finding(self, finding_id: str) -> bool:
        return finding_id in self.verified_findings_transferred

    def to_dict(self) -> dict[str, Any]:
        return {
            "handoff_id": self.handoff_id,
            "session_id": str(self.session_id),
            "failed_agent_id": str(self.failed_agent_id),
            "replacement_agent_id": str(self.replacement_agent_id) if self.replacement_agent_id else None,
            "tasks_transferred": [str(t) for t in self.tasks_transferred],
            "context_transferred": self.context_transferred,
            "verified_findings_transferred": self.verified_findings_transferred,
            "unverified_findings_noted": self.unverified_findings_noted,
            "status": self.status.value,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HandoffRecord":
        return cls(
            handoff_id=data["handoff_id"],
            session_id=SessionID(data["session_id"]),
            failed_agent_id=AgentID(data["failed_agent_id"]),
            replacement_agent_id=AgentID(data["replacement_agent_id"]) if data.get("replacement_agent_id") else None,
            tasks_transferred=[TaskID(t) for t in data.get("tasks_transferred", [])],
            context_transferred=list(data.get("context_transferred", [])),
            verified_findings_transferred=list(data.get("verified_findings_transferred", [])),
            unverified_findings_noted=list(data.get("unverified_findings_noted", [])),
            status=RecoveryStatus(data.get("status", "pending")),
            created_at=data.get("created_at", _now()),
            completed_at=data.get("completed_at"),
            notes=data.get("notes"),
        )


class FailureRecovery:
    """Manages failure recovery coordination for M-Ma'ed sessions.

    Preserves task ownership history, enables handoff to replacement agents,
    and transfers verified context while isolating unverified findings.
    """

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._handoffs: dict[str, HandoffRecord] = {}
        self._failed_agents: dict[str, dict[str, Any]] = {}  # agent_id -> failure info

    def record_agent_failure(
        self,
        agent_id: AgentID,
        failed_tasks: list[TaskID],
        error: Optional[str] = None,
        failed_at: Optional[str] = None,
    ) -> str:
        """Record that an agent has failed. Returns failure record id."""
        failure_id = f"fail-{agent_id}-{_now().replace(':', '').replace('-', '')}"
        self._failed_agents[str(agent_id)] = {
            "agent_id": agent_id,
            "failed_tasks": [str(t) for t in failed_tasks],
            "error": error,
            "failed_at": failed_at or _now(),
        }
        return failure_id

    def create_handoff(
        self,
        failed_agent_id: AgentID,
        replacement_agent_id: AgentID,
        tasks_to_transfer: list[TaskID],
        context_keys: Optional[list[str]] = None,
        verified_findings: Optional[list[str]] = None,
        unverified_findings: Optional[list[str]] = None,
    ) -> HandoffRecord:
        """Create a recovery handoff from a failed agent to a replacement."""
        handoff = HandoffRecord(
            handoff_id=f"handoff-{failed_agent_id}-{_now().replace(':', '').replace('-', '')}",
            session_id=self.session_id,
            failed_agent_id=failed_agent_id,
            replacement_agent_id=replacement_agent_id,
            tasks_transferred=tasks_to_transfer,
            context_transferred=context_keys or [],
            verified_findings_transferred=verified_findings or [],
            unverified_findings_noted=unverified_findings or [],
        )
        self._handoffs[handoff.handoff_id] = handoff
        return handoff

    def get_handoff(self, handoff_id: str) -> Optional[HandoffRecord]:
        return self._handoffs.get(handoff_id)

    def list_handoffs(self) -> list[HandoffRecord]:
        return list(self._handoffs.values())

    def complete_handoff(self, handoff_id: str) -> bool:
        """Mark a handoff as completed."""
        handoff = self._handoffs.get(handoff_id)
        if handoff is None:
            return False
        handoff.status = RecoveryStatus.COMPLETED
        handoff.completed_at = _now()
        return True

    def fail_handoff(self, handoff_id: str, reason: Optional[str] = None) -> bool:
        """Mark a handoff as failed."""
        handoff = self._handoffs.get(handoff_id)
        if handoff is None:
            return False
        handoff.status = RecoveryStatus.FAILED
        handoff.completed_at = _now()
        handoff.notes = reason
        return True

    def get_failed_agent_info(self, agent_id: AgentID) -> Optional[dict[str, Any]]:
        return self._failed_agents.get(str(agent_id))

    def is_unverified_finding_isolated(self, finding_id: str) -> bool:
        """Check that an unverified finding is not treated as established fact."""
        for handoff in self._handoffs.values():
            if finding_id in handoff.unverified_findings_noted:
                if finding_id in handoff.verified_findings_transferred:
                    return False  # unverified finding leaked into verified
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "failed_agents": {k: v for k, v in self._failed_agents.items()},
            "handoffs": {h.handoff_id: h.to_dict() for h in self._handoffs.values()},
            "handoff_count": len(self._handoffs),
        }
