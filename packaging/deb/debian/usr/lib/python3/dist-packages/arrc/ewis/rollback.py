"""EWIS — Rollback and recovery.

Implements safe rollback of EWIS-managed integration operations based on
actual recorded integration operations. Never implements a dangerous
generic "restore any project file" operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    SessionID,
    TaskID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RollbackStatus(str, Enum):
    """Rollback operation status."""

    PENDING = "pending"
    ELIGIBLE = "eligible"          # safe to rollback
    INELIGIBLE = "ineligible"      # subsequent work prevents safe rollback
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"            # rollback blocked by conflicts


@dataclass
class RollbackRecord:
    """A rollback record for an integration operation."""

    rollback_id: str
    session_id: SessionID
    integration_plan_id: str
    original_revision: str
    applied_change_sets: list[ChangeSetID]
    integration_target: str
    backup_reference: Optional[str] = None
    resulting_revision: Optional[str] = None
    rollback_eligible: bool = True
    status: RollbackStatus = RollbackStatus.PENDING
    rollback_history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    completed_at: Optional[str] = None
    error_details: Optional[str] = None
    notes: Optional[str] = None

    def _record_history(
        self,
        action: str,
        changed_by: str,
        details: Optional[str] = None,
    ) -> None:
        self.rollback_history.append(
            {
                "action": action,
                "changed_by": changed_by,
                "timestamp": _now(),
                "details": details,
            }
        )

    def check_eligibility(
        self,
        current_target_revision: str,
        subsequent_modifications: bool = False,
    ) -> bool:
        """Check if rollback is still eligible.

        Rollback is ineligible if:
        - The target has been modified since integration (would lose work)
        - Subsequent work depends on the integrated changes
        """
        if current_target_revision != self.original_revision and \
           current_target_revision != self.resulting_revision:
            # Target has been modified — rollback would overwrite later work
            self.rollback_eligible = False
            self.status = RollbackStatus.INELIGIBLE
            self._record_history("eligibility_check", "system",
                                 "target modified since integration")
            return False

        if subsequent_modifications:
            self.rollback_eligible = False
            self.status = RollbackStatus.INELIGIBLE
            self._record_history("eligibility_check", "system",
                                 "subsequent modifications detected")
            return False

        self.rollback_eligible = True
        self.status = RollbackStatus.ELIGIBLE
        self._record_history("eligibility_check", "system", "rollback eligible")
        return True

    def start(self, changed_by: str) -> bool:
        """Start a rollback operation."""
        if self.status != RollbackStatus.ELIGIBLE:
            return False
        self.status = RollbackStatus.IN_PROGRESS
        self._record_history("rollback_started", changed_by)
        return True

    def complete(
        self,
        changed_by: str,
        restored_revision: str,
        notes: Optional[str] = None,
    ) -> bool:
        """Complete a rollback."""
        if self.status != RollbackStatus.IN_PROGRESS:
            return False
        self.status = RollbackStatus.COMPLETED
        self.resulting_revision = restored_revision
        self.completed_at = _now()
        self.notes = notes
        self._record_history("rollback_completed", changed_by,
                             f"restored to {restored_revision}")
        return True

    def fail(self, changed_by: str, error: str) -> bool:
        """Mark rollback as failed."""
        if self.status != RollbackStatus.IN_PROGRESS:
            return False
        self.status = RollbackStatus.FAILED
        self.completed_at = _now()
        self.error_details = error
        self._record_history("rollback_failed", changed_by, error)
        return True

    def block(self, changed_by: str, reason: str) -> bool:
        """Block rollback (e.g., unsafe due to subsequent changes)."""
        if self.status == RollbackStatus.COMPLETED:
            return False
        self.status = RollbackStatus.BLOCKED
        self.error_details = reason
        self._record_history("rollback_blocked", changed_by, reason)
        return True

    def is_terminal(self) -> bool:
        return self.status in (
            RollbackStatus.COMPLETED,
            RollbackStatus.FAILED,
            RollbackStatus.BLOCKED,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "rollback_id": self.rollback_id,
            "session_id": str(self.session_id),
            "integration_plan_id": self.integration_plan_id,
            "original_revision": self.original_revision,
            "applied_change_sets": [str(cs) for cs in self.applied_change_sets],
            "integration_target": self.integration_target,
            "backup_reference": self.backup_reference,
            "resulting_revision": self.resulting_revision,
            "rollback_eligible": self.rollback_eligible,
            "status": self.status.value,
            "rollback_history": self.rollback_history,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "error_details": self.error_details,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RollbackRecord":
        return cls(
            rollback_id=data["rollback_id"],
            session_id=SessionID(data["session_id"]),
            integration_plan_id=data["integration_plan_id"],
            original_revision=data["original_revision"],
            applied_change_sets=[ChangeSetID(cs) for cs in data.get("applied_change_sets", [])],
            integration_target=data["integration_target"],
            backup_reference=data.get("backup_reference"),
            resulting_revision=data.get("resulting_revision"),
            rollback_eligible=data.get("rollback_eligible", True),
            status=RollbackStatus(data.get("status", "pending")),
            rollback_history=list(data.get("rollback_history", [])),
            created_at=data.get("created_at", _now()),
            completed_at=data.get("completed_at"),
            error_details=data.get("error_details"),
            notes=data.get("notes"),
        )


class RollbackManager:
    """Manages rollback of EWIS-managed integration operations."""

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._rollbacks: dict[str, RollbackRecord] = {}

    def create_rollback_record(
        self,
        integration_plan_id: str,
        original_revision: str,
        applied_change_sets: list[ChangeSetID],
        integration_target: str,
        backup_reference: Optional[str] = None,
    ) -> RollbackRecord:
        import uuid

        rollback_id = f"rollback-{uuid.uuid4().hex[:12]}"
        record = RollbackRecord(
            rollback_id=rollback_id,
            session_id=self.session_id,
            integration_plan_id=integration_plan_id,
            original_revision=original_revision,
            applied_change_sets=applied_change_sets,
            integration_target=integration_target,
            backup_reference=backup_reference,
        )
        self._rollbacks[rollback_id] = record
        return record

    def get_rollback(self, rollback_id: str) -> Optional[RollbackRecord]:
        return self._rollbacks.get(rollback_id)

    def list_rollbacks(self) -> list[RollbackRecord]:
        return list(self._rollbacks.values())

    def check_eligibility(
        self,
        rollback_id: str,
        current_target_revision: str,
        subsequent_modifications: bool = False,
    ) -> bool:
        record = self.get_rollback(rollback_id)
        if record is None:
            return False
        return record.check_eligibility(current_target_revision, subsequent_modifications)

    def start_rollback(self, rollback_id: str, changed_by: str) -> bool:
        record = self.get_rollback(rollback_id)
        if record is None:
            return False
        return record.start(changed_by)

    def complete_rollback(
        self,
        rollback_id: str,
        changed_by: str,
        restored_revision: str,
        notes: Optional[str] = None,
    ) -> bool:
        record = self.get_rollback(rollback_id)
        if record is None:
            return False
        return record.complete(changed_by, restored_revision, notes)

    def fail_rollback(self, rollback_id: str, changed_by: str, error: str) -> bool:
        record = self.get_rollback(rollback_id)
        if record is None:
            return False
        return record.fail(changed_by, error)

    def block_rollback(self, rollback_id: str, changed_by: str, reason: str) -> bool:
        record = self.get_rollback(rollback_id)
        if record is None:
            return False
        return record.block(changed_by, reason)

    def get_eligible_rollbacks(self) -> list[RollbackRecord]:
        return [r for r in self._rollbacks.values() if r.rollback_eligible and not r.is_terminal()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "rollbacks": {rid: r.to_dict() for rid, r in self._rollbacks.items()},
            "rollback_count": len(self._rollbacks),
        }
