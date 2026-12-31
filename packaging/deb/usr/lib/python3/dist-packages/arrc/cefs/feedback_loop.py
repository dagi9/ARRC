"""CEFS — Engineering Feedback Loop.

Implements the CEFS feedback loop:

1. Receive a task or change set
2. Obtain its verification plan
3. Execute applicable quality gates
4. Collect verification evidence
5. Normalize results
6. Classify failures
7. Determine whether remediation is required
8. Send structured feedback to the responsible agent or Orchestrator
9. Apply an approved corrective action
10. Re-run affected verification gates
11. Re-evaluate the change
12. Record the final verification outcome

Feedback messages contain actionable, evidence-backed information — never
vague instructions such as "fix the tests."
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ObjectiveID,
    ProjectID,
    TaskID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FeedbackPriority(str, Enum):
    """Priority of a feedback message."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class FeedbackMessage:
    """A structured feedback message sent to an agent or the Orchestrator."""

    feedback_id: str
    session_id: str
    objective_id: ObjectiveID
    project_id: ProjectID
    task_id: Optional[TaskID] = None
    change_set_id: Optional[ChangeSetID] = None
    sender: str = "cefs"
    recipient_agent_id: Optional[AgentID] = None
    recipient_orchestrator: bool = False
    priority: FeedbackPriority = FeedbackPriority.MEDIUM
    failed_gates: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    error_information: Optional[str] = None
    expected_correction: Optional[str] = None
    affected_acceptance_criteria: list[str] = field(default_factory=list)
    remediation_priority: FeedbackPriority = FeedbackPriority.MEDIUM
    required_verification_after_correction: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    acknowledged: bool = False
    resolved: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_critical(self) -> bool:
        return self.priority == FeedbackPriority.CRITICAL

    def requires_orchestrator(self) -> bool:
        return self.recipient_orchestrator or self.is_critical()

    def to_dict(self) -> dict[str, Any]:
        return {
            "feedback_id": self.feedback_id,
            "session_id": self.session_id,
            "objective_id": str(self.objective_id),
            "project_id": str(self.project_id),
            "task_id": str(self.task_id) if self.task_id else None,
            "change_set_id": str(self.change_set_id) if self.change_set_id else None,
            "sender": self.sender,
            "recipient_agent_id": str(self.recipient_agent_id) if self.recipient_agent_id else None,
            "recipient_orchestrator": self.recipient_orchestrator,
            "priority": self.priority.value,
            "failed_gates": self.failed_gates,
            "evidence_refs": self.evidence_refs,
            "error_information": self.error_information,
            "expected_correction": self.expected_correction,
            "affected_acceptance_criteria": self.affected_acceptance_criteria,
            "remediation_priority": self.remediation_priority.value,
            "required_verification_after_correction": self.required_verification_after_correction,
            "created_at": self.created_at,
            "acknowledged": self.acknowledged,
            "resolved": self.resolved,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FeedbackMessage":
        return cls(
            feedback_id=data["feedback_id"],
            session_id=data["session_id"],
            objective_id=ObjectiveID(data["objective_id"]),
            project_id=ProjectID(data["project_id"]),
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            change_set_id=ChangeSetID(data["change_set_id"]) if data.get("change_set_id") else None,
            sender=data.get("sender", "cefs"),
            recipient_agent_id=AgentID(data["recipient_agent_id"]) if data.get("recipient_agent_id") else None,
            recipient_orchestrator=bool(data.get("recipient_orchestrator", False)),
            priority=FeedbackPriority(data.get("priority", "medium")),
            failed_gates=list(data.get("failed_gates", [])),
            evidence_refs=list(data.get("evidence_refs", [])),
            error_information=data.get("error_information"),
            expected_correction=data.get("expected_correction"),
            affected_acceptance_criteria=list(data.get("affected_acceptance_criteria", [])),
            remediation_priority=FeedbackPriority(data.get("remediation_priority", "medium")),
            required_verification_after_correction=list(
                data.get("required_verification_after_correction", [])
            ),
            created_at=data.get("created_at", _now()),
            acknowledged=bool(data.get("acknowledged", False)),
            resolved=bool(data.get("resolved", False)),
            metadata=data.get("metadata", {}),
        )


class EngineeringFeedbackLoop:
    """Manages the CEFS engineering feedback loop.

    Coordinates verification results, failure classification, feedback
    generation, and re-verification after corrective actions.
    """

    def __init__(self) -> None:
        self._feedback_messages: dict[str, FeedbackMessage] = {}
        self._feedback_by_task: dict[str, list[str]] = {}  # task_id -> [feedback_id]
        self._feedback_by_session: dict[str, list[str]] = {}  # session_id -> [feedback_id]

    def create_feedback(
        self,
        session_id: str,
        objective_id: ObjectiveID,
        project_id: ProjectID,
        failed_gates: list[str],
        evidence_refs: list[str],
        error_information: Optional[str] = None,
        expected_correction: Optional[str] = None,
        affected_acceptance_criteria: Optional[list[str]] = None,
        task_id: Optional[TaskID] = None,
        change_set_id: Optional[ChangeSetID] = None,
        recipient_agent_id: Optional[AgentID] = None,
        recipient_orchestrator: bool = False,
        priority: FeedbackPriority = FeedbackPriority.MEDIUM,
        required_verification_after_correction: Optional[list[str]] = None,
    ) -> FeedbackMessage:
        """Create a structured feedback message."""
        import uuid

        feedback_id = f"feedback-{uuid.uuid4().hex[:12]}"
        message = FeedbackMessage(
            feedback_id=feedback_id,
            session_id=session_id,
            objective_id=objective_id,
            project_id=project_id,
            task_id=task_id,
            change_set_id=change_set_id,
            recipient_agent_id=recipient_agent_id,
            recipient_orchestrator=recipient_orchestrator,
            priority=priority,
            failed_gates=list(failed_gates),
            evidence_refs=list(evidence_refs),
            error_information=error_information,
            expected_correction=expected_correction,
            affected_acceptance_criteria=affected_acceptance_criteria or [],
            remediation_priority=priority,
            required_verification_after_correction=required_verification_after_correction or [],
        )
        self._feedback_messages[feedback_id] = message

        # Index by task and session
        if task_id:
            self._feedback_by_task.setdefault(str(task_id), []).append(feedback_id)
        self._feedback_by_session.setdefault(session_id, []).append(feedback_id)

        return message

    def get_feedback(self, feedback_id: str) -> Optional[FeedbackMessage]:
        return self._feedback_messages.get(feedback_id)

    def get_feedback_for_task(self, task_id: TaskID) -> list[FeedbackMessage]:
        ids = self._feedback_by_task.get(str(task_id), [])
        return [self._feedback_messages[fid] for fid in ids if fid in self._feedback_messages]

    def get_feedback_for_session(self, session_id: str) -> list[FeedbackMessage]:
        ids = self._feedback_by_session.get(session_id, [])
        return [self._feedback_messages[fid] for fid in ids if fid in self._feedback_messages]

    def get_unresolved_feedback(self) -> list[FeedbackMessage]:
        return [m for m in self._feedback_messages.values() if not m.resolved]

    def acknowledge_feedback(self, feedback_id: str) -> bool:
        msg = self._feedback_messages.get(feedback_id)
        if msg is None:
            return False
        msg.acknowledged = True
        return True

    def resolve_feedback(self, feedback_id: str) -> bool:
        msg = self._feedback_messages.get(feedback_id)
        if msg is None:
            return False
        msg.resolved = True
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            fid: m.to_dict() for fid, m in self._feedback_messages.items()
        }
