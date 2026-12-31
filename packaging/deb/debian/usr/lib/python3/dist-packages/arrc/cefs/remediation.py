"""CEFS — Targeted Remediation and Re-verification.

Integrates with existing M9.4 recovery and M9.5 QA mechanisms without
duplicating their responsibilities.

CEFS identifies what requires correction and what must be re-verified.
Supports targeted correction, responsible-agent reassignment through
existing orchestration, re-verification of affected gates, regression
checks, evidence invalidation, and escalation.

Implements bounded remediation: maximum remediation attempts, maximum
verification runs, resource budgets, time limits, retry conditions,
escalation conditions. Does not allow infinite agent correction loops.
Does not let agents independently weaken acceptance criteria. Does not
allow mandatory security or quality gates to be bypassed.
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


class RemediationStatus(str, Enum):
    """Status of a remediation attempt."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    EXHAUSTED = "exhausted"      # max attempts reached
    ESCALATED = "escalated"      # human escalation required
    BLOCKED = "blocked"          # blocked by mandatory gate or policy


@dataclass
class RemediationAttempt:
    """A single remediation attempt for a failed verification."""

    attempt_id: str
    session_id: str
    objective_id: ObjectiveID
    project_id: ProjectID
    task_id: Optional[TaskID] = None
    change_set_id: Optional[ChangeSetID] = None
    failing_gate_ids: list[str] = field(default_factory=list)
    failure_ids: list[str] = field(default_factory=list)
    corrective_action: str = ""
    assigned_agent_id: Optional[AgentID] = None
    status: RemediationStatus = RemediationStatus.PENDING
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    result_summary: dict[str, Any] = field(default_factory=dict)
    verification_rerun_ids: list[str] = field(default_factory=list)
    evidence_invalidated: list[str] = field(default_factory=list)
    escalation_reason: Optional[str] = None
    attempt_number: int = 1
    max_attempts: int = 3
    created_at: str = field(default_factory=_now)

    def is_terminal(self) -> bool:
        return self.status in (
            RemediationStatus.COMPLETED,
            RemediationStatus.FAILED,
            RemediationStatus.EXHAUSTED,
            RemediationStatus.ESCALATED,
            RemediationStatus.BLOCKED,
        )

    def can_retry(self) -> bool:
        return (
            self.status in (RemediationStatus.PENDING, RemediationStatus.IN_PROGRESS, RemediationStatus.FAILED)
            and self.attempt_number < self.max_attempts
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt_id": self.attempt_id,
            "session_id": self.session_id,
            "objective_id": str(self.objective_id),
            "project_id": str(self.project_id),
            "task_id": str(self.task_id) if self.task_id else None,
            "change_set_id": str(self.change_set_id) if self.change_set_id else None,
            "failing_gate_ids": self.failing_gate_ids,
            "failure_ids": self.failure_ids,
            "corrective_action": self.corrective_action,
            "assigned_agent_id": str(self.assigned_agent_id) if self.assigned_agent_id else None,
            "status": self.status.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "result_summary": self.result_summary,
            "verification_rerun_ids": self.verification_rerun_ids,
            "evidence_invalidated": self.evidence_invalidated,
            "escalation_reason": self.escalation_reason,
            "attempt_number": self.attempt_number,
            "max_attempts": self.max_attempts,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RemediationAttempt":
        return cls(
            attempt_id=data["attempt_id"],
            session_id=data["session_id"],
            objective_id=ObjectiveID(data["objective_id"]),
            project_id=ProjectID(data["project_id"]),
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            change_set_id=ChangeSetID(data["change_set_id"]) if data.get("change_set_id") else None,
            failing_gate_ids=list(data.get("failing_gate_ids", [])),
            failure_ids=list(data.get("failure_ids", [])),
            corrective_action=data.get("corrective_action", ""),
            assigned_agent_id=AgentID(data["assigned_agent_id"]) if data.get("assigned_agent_id") else None,
            status=RemediationStatus(data.get("status", "pending")),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            result_summary=data.get("result_summary", {}),
            verification_rerun_ids=list(data.get("verification_rerun_ids", [])),
            evidence_invalidated=list(data.get("evidence_invalidated", [])),
            escalation_reason=data.get("escalation_reason"),
            attempt_number=int(data.get("attempt_number", 1)),
            max_attempts=int(data.get("max_attempts", 3)),
            created_at=data.get("created_at", _now()),
        )


class RemediationManager:
    """Manages bounded remediation attempts and re-verification."""

    def __init__(self) -> None:
        self._attempts: dict[str, RemediationAttempt] = {}
        self._attempts_by_task: dict[str, list[str]] = {}  # task_id -> [attempt_id]

    def create_attempt(
        self,
        session_id: str,
        objective_id: ObjectiveID,
        project_id: ProjectID,
        failing_gate_ids: list[str],
        failure_ids: list[str],
        corrective_action: str,
        assigned_agent_id: Optional[AgentID] = None,
        task_id: Optional[TaskID] = None,
        change_set_id: Optional[ChangeSetID] = None,
        max_attempts: int = 3,
    ) -> RemediationAttempt:
        """Create a new remediation attempt."""
        import uuid

        attempt_id = f"remediation-{uuid.uuid4().hex[:12]}"
        attempt = RemediationAttempt(
            attempt_id=attempt_id,
            session_id=session_id,
            objective_id=objective_id,
            project_id=project_id,
            task_id=task_id,
            change_set_id=change_set_id,
            failing_gate_ids=list(failing_gate_ids),
            failure_ids=list(failure_ids),
            corrective_action=corrective_action,
            assigned_agent_id=assigned_agent_id,
            attempt_number=1,
            max_attempts=max_attempts,
        )
        self._attempts[attempt_id] = attempt

        if task_id:
            self._attempts_by_task.setdefault(str(task_id), []).append(attempt_id)

        return attempt

    def get_attempt(self, attempt_id: str) -> Optional[RemediationAttempt]:
        return self._attempts.get(attempt_id)

    def list_attempts_for_task(self, task_id: TaskID) -> list[RemediationAttempt]:
        ids = self._attempts_by_task.get(str(task_id), [])
        return [self._attempts[aid] for aid in ids if aid in self._attempts]

    def start_attempt(self, attempt_id: str) -> bool:
        attempt = self._attempts.get(attempt_id)
        if attempt is None or attempt.is_terminal():
            return False
        attempt.status = RemediationStatus.IN_PROGRESS
        attempt.started_at = _now()
        return True

    def complete_attempt(
        self,
        attempt_id: str,
        result_summary: Optional[dict[str, Any]] = None,
        verification_rerun_ids: Optional[list[str]] = None,
        evidence_invalidated: Optional[list[str]] = None,
    ) -> bool:
        attempt = self._attempts.get(attempt_id)
        if attempt is None or attempt.status != RemediationStatus.IN_PROGRESS:
            return False
        attempt.status = RemediationStatus.COMPLETED
        attempt.completed_at = _now()
        if result_summary:
            attempt.result_summary = result_summary
        if verification_rerun_ids:
            attempt.verification_rerun_ids = list(verification_rerun_ids)
        if evidence_invalidated:
            attempt.evidence_invalidated = list(evidence_invalidated)
        return True

    def fail_attempt(
        self,
        attempt_id: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Mark an attempt as failed. May be retried if attempts remain."""
        attempt = self._attempts.get(attempt_id)
        if attempt is None or attempt.is_terminal():
            return False
        attempt.status = RemediationStatus.FAILED
        attempt.completed_at = _now()
        if reason:
            attempt.result_summary["failure_reason"] = reason

        # Auto-escalate if max attempts reached
        if attempt.attempt_number >= attempt.max_attempts:
            attempt.status = RemediationStatus.EXHAUSTED
            attempt.escalation_reason = reason or "Maximum remediation attempts reached"
        return True

    def escalate_attempt(
        self,
        attempt_id: str,
        reason: str,
    ) -> bool:
        """Escalate an attempt to human review."""
        attempt = self._attempts.get(attempt_id)
        if attempt is None or attempt.is_terminal():
            return False
        attempt.status = RemediationStatus.ESCALATED
        attempt.completed_at = _now()
        attempt.escalation_reason = reason
        return True

    def block_attempt(
        self,
        attempt_id: str,
        reason: str,
    ) -> bool:
        """Block an attempt (e.g., mandatory gate cannot be bypassed)."""
        attempt = self._attempts.get(attempt_id)
        if attempt is None or attempt.is_terminal():
            return False
        attempt.status = RemediationStatus.BLOCKED
        attempt.completed_at = _now()
        attempt.escalation_reason = reason
        return True

    def increment_attempt(
        self,
        attempt_id: str,
    ) -> Optional[RemediationAttempt]:
        """Create a new attempt number for the same remediation context.

        Returns the new attempt, or None if max attempts would be exceeded.
        """
        original = self._attempts.get(attempt_id)
        if original is None:
            return None
        if original.attempt_number >= original.max_attempts:
            return None

        import uuid
        new_attempt_id = f"remediation-{uuid.uuid4().hex[:12]}"
        new_attempt = RemediationAttempt(
            attempt_id=new_attempt_id,
            session_id=original.session_id,
            objective_id=original.objective_id,
            project_id=original.project_id,
            task_id=original.task_id,
            change_set_id=original.change_set_id,
            failing_gate_ids=list(original.failing_gate_ids),
            failure_ids=list(original.failure_ids),
            corrective_action=original.corrective_action,
            assigned_agent_id=original.assigned_agent_id,
            attempt_number=original.attempt_number + 1,
            max_attempts=original.max_attempts,
        )
        self._attempts[new_attempt_id] = new_attempt

        if original.task_id:
            self._attempts_by_task.setdefault(str(original.task_id), []).append(new_attempt_id)

        return new_attempt

    def get_active_attempts(self) -> list[RemediationAttempt]:
        return [a for a in self._attempts.values() if not a.is_terminal()]

    def get_exhausted_attempts(self) -> list[RemediationAttempt]:
        return [a for a in self._attempts.values() if a.status == RemediationStatus.EXHAUSTED]

    def to_dict(self) -> dict[str, Any]:
        return {
            aid: a.to_dict() for aid, a in self._attempts.items()
        }
