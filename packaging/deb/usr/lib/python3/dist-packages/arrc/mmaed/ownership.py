"""M-Ma'ed — Task ownership and responsibility coordination.

Built on AWE workflow nodes as the authoritative source of planned work.
M-Ma'ed tracks ownership state, dependency readiness, and assignment
history without creating a separate workflow engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, TaskID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OwnershipState(str, Enum):
    """Ownership states for a task within a collective session."""

    UNASSIGNED = "unassigned"      # no agent assigned
    ASSIGNED = "assigned"          # assigned to an agent, not yet accepted
    ACCEPTED = "accepted"          # agent accepted the assignment
    IN_PROGRESS = "in_progress"    # agent actively working
    BLOCKED = "blocked"            # blocked by dependency or external factor
    AWAITING_REVIEW = "awaiting_review"  # completed, waiting for QA/review
    COMPLETED = "completed"        # finished and verified
    FAILED = "failed"              # execution failed permanently
    REASSIGNMENT_REQUESTED = "reassignment_requested"  # owner requested transfer


@dataclass
class AssignmentHistoryEntry:
    """A single entry in a task's assignment history."""

    agent_id: Optional[AgentID]
    state: OwnershipState
    changed_by: str
    reason: Optional[str] = None
    timestamp: str = field(default_factory=_now)


@dataclass
class OwnershipRecord:
    """Ownership record for a task within a collective session."""

    task_id: TaskID
    workflow_node_id: str
    primary_owner: Optional[AgentID] = None
    contributors: list[AgentID] = field(default_factory=list)
    state: OwnershipState = OwnershipState.UNASSIGNED
    responsibility: str = ""
    dependencies: list[str] = field(default_factory=list)
    expected_outputs: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    completion_evidence: Optional[str] = None
    assignment_history: list[AssignmentHistoryEntry] = field(default_factory=list)
    dependency_status: dict[str, str] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def assign(
        self,
        agent_id: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Assign a primary owner to this task."""
        if self.state == OwnershipState.COMPLETED:
            return False
        # Prevent double ownership: if already owned by a different agent, reject
        if self.primary_owner is not None and self.primary_owner != agent_id:
            return False
        old_owner = self.primary_owner
        self.primary_owner = agent_id
        if agent_id not in self.contributors:
            self.contributors.append(agent_id)
        self.state = OwnershipState.ASSIGNED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.ASSIGNED,
                changed_by=changed_by,
                reason=reason,
            )
        )
        return True

    def accept(self, agent_id: AgentID, changed_by: str) -> bool:
        """Agent accepts the assignment."""
        if self.primary_owner != agent_id:
            return False
        if self.state not in (OwnershipState.ASSIGNED, OwnershipState.UNASSIGNED):
            return False
        self.state = OwnershipState.ACCEPTED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.ACCEPTED,
                changed_by=changed_by,
            )
        )
        return True

    def start(self, agent_id: AgentID, changed_by: str) -> bool:
        """Agent starts working on the task."""
        if self.primary_owner != agent_id:
            return False
        if self.state != OwnershipState.ACCEPTED:
            return False
        self.state = OwnershipState.IN_PROGRESS
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.IN_PROGRESS,
                changed_by=changed_by,
            )
        )
        return True

    def block(self, agent_id: Optional[AgentID], changed_by: str, reason: str) -> bool:
        """Mark the task as blocked."""
        if self.state in (OwnershipState.COMPLETED, OwnershipState.FAILED):
            return False
        self.state = OwnershipState.BLOCKED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.BLOCKED,
                changed_by=changed_by,
                reason=reason,
            )
        )
        return True

    def complete(
        self,
        agent_id: AgentID,
        changed_by: str,
        evidence: Optional[str] = None,
    ) -> bool:
        """Mark the task as completed."""
        if self.primary_owner != agent_id:
            return False
        if self.state != OwnershipState.IN_PROGRESS:
            return False
        self.state = OwnershipState.COMPLETED
        self.completion_evidence = evidence
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.COMPLETED,
                changed_by=changed_by,
            )
        )
        return True

    def fail(self, agent_id: Optional[AgentID], changed_by: str, error: Optional[str] = None) -> bool:
        """Mark the task as failed."""
        if self.state in (OwnershipState.COMPLETED, OwnershipState.FAILED):
            return False
        self.state = OwnershipState.FAILED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.FAILED,
                changed_by=changed_by,
                reason=error,
            )
        )
        return True

    def request_reassignment(
        self,
        agent_id: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Request reassignment of this task."""
        if self.primary_owner != agent_id:
            return False
        self.state = OwnershipState.REASSIGNMENT_REQUESTED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=agent_id,
                state=OwnershipState.REASSIGNMENT_REQUESTED,
                changed_by=changed_by,
                reason=reason,
            )
        )
        return True

    def reassign(
        self,
        new_owner: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Reassign the task to a new owner (Orchestrator-authorized)."""
        old_owner = self.primary_owner
        self.primary_owner = new_owner
        if new_owner not in self.contributors:
            self.contributors.append(new_owner)
        self.state = OwnershipState.ASSIGNED
        self.updated_at = _now()
        self.assignment_history.append(
            AssignmentHistoryEntry(
                agent_id=new_owner,
                state=OwnershipState.ASSIGNED,
                changed_by=changed_by,
                reason=reason or f"reassigned from {old_owner}",
            )
        )
        return True

    def add_contributor(self, agent_id: AgentID) -> None:
        """Add a contributor to this task."""
        if agent_id not in self.contributors:
            self.contributors.append(agent_id)

    def is_owned_by(self, agent_id: AgentID) -> bool:
        return self.primary_owner == agent_id

    def is_active_work(self) -> bool:
        return self.state in (
            OwnershipState.ASSIGNED,
            OwnershipState.ACCEPTED,
            OwnershipState.IN_PROGRESS,
        )

    def is_terminal(self) -> bool:
        return self.state in (
            OwnershipState.COMPLETED,
            OwnershipState.FAILED,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": str(self.task_id),
            "workflow_node_id": self.workflow_node_id,
            "primary_owner": str(self.primary_owner) if self.primary_owner else None,
            "contributors": [str(c) for c in self.contributors],
            "state": self.state.value,
            "responsibility": self.responsibility,
            "dependencies": self.dependencies,
            "expected_outputs": self.expected_outputs,
            "acceptance_criteria": self.acceptance_criteria,
            "completion_evidence": self.completion_evidence,
            "assignment_history": [
                {
                    "agent_id": str(h.agent_id) if h.agent_id else None,
                    "state": h.state.value,
                    "changed_by": h.changed_by,
                    "reason": h.reason,
                    "timestamp": h.timestamp,
                }
                for h in self.assignment_history
            ],
            "dependency_status": self.dependency_status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OwnershipRecord":
        record = cls(
            task_id=TaskID(data["task_id"]),
            workflow_node_id=data["workflow_node_id"],
            primary_owner=AgentID(data["primary_owner"]) if data.get("primary_owner") else None,
            contributors=[AgentID(c) for c in data.get("contributors", [])],
            state=OwnershipState(data.get("state", "unassigned")),
            responsibility=data.get("responsibility", ""),
            dependencies=list(data.get("dependencies", [])),
            expected_outputs=list(data.get("expected_outputs", [])),
            acceptance_criteria=list(data.get("acceptance_criteria", [])),
            completion_evidence=data.get("completion_evidence"),
            dependency_status=data.get("dependency_status", {}),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
        )
        for h in data.get("assignment_history", []):
            record.assignment_history.append(
                AssignmentHistoryEntry(
                    agent_id=AgentID(h["agent_id"]) if h.get("agent_id") else None,
                    state=OwnershipState(h["state"]),
                    changed_by=h["changed_by"],
                    reason=h.get("reason"),
                    timestamp=h.get("timestamp", _now()),
                )
            )
        return record


class TaskOwnership:
    """Manages task ownership and responsibility coordination within a session.

    Uses AWE workflow nodes as the authoritative source of planned work.
    Prevents double ownership and enables explicit reassignment.
    """

    def __init__(self) -> None:
        self._records: dict[str, OwnershipRecord] = {}

    def create_record(
        self,
        task_id: TaskID,
        workflow_node_id: str,
        responsibility: str = "",
        dependencies: Optional[list[str]] = None,
        expected_outputs: Optional[list[str]] = None,
        acceptance_criteria: Optional[list[str]] = None,
    ) -> OwnershipRecord:
        """Create a new ownership record for a task."""
        record = OwnershipRecord(
            task_id=task_id,
            workflow_node_id=workflow_node_id,
            responsibility=responsibility,
            dependencies=dependencies or [],
            expected_outputs=expected_outputs or [],
            acceptance_criteria=acceptance_criteria or [],
        )
        self._records[str(task_id)] = record
        return record

    def get_record(self, task_id: TaskID) -> Optional[OwnershipRecord]:
        return self._records.get(str(task_id))

    def list_records(self) -> list[OwnershipRecord]:
        return list(self._records.values())

    def assign(
        self,
        task_id: TaskID,
        agent_id: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Assign a task to an agent. Prevents double ownership."""
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.assign(agent_id, changed_by, reason)

    def accept(self, task_id: TaskID, agent_id: AgentID, changed_by: str) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.accept(agent_id, changed_by)

    def start(self, task_id: TaskID, agent_id: AgentID, changed_by: str) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.start(agent_id, changed_by)

    def block(
        self,
        task_id: TaskID,
        agent_id: Optional[AgentID],
        changed_by: str,
        reason: str,
    ) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.block(agent_id, changed_by, reason)

    def complete(
        self,
        task_id: TaskID,
        agent_id: AgentID,
        changed_by: str,
        evidence: Optional[str] = None,
    ) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.complete(agent_id, changed_by, evidence)

    def fail(
        self,
        task_id: TaskID,
        agent_id: Optional[AgentID],
        changed_by: str,
        error: Optional[str] = None,
    ) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.fail(agent_id, changed_by, error)

    def request_reassignment(
        self,
        task_id: TaskID,
        agent_id: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.request_reassignment(agent_id, changed_by, reason)

    def reassign(
        self,
        task_id: TaskID,
        new_owner: AgentID,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Orchestrator-authorized reassignment."""
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.reassign(new_owner, changed_by, reason)

    def update_dependency_status(
        self,
        task_id: TaskID,
        dependency_task_id: str,
        status: str,
    ) -> bool:
        """Update the status of a dependency for a task."""
        record = self.get_record(task_id)
        if record is None:
            return False
        record.dependency_status[dependency_task_id] = status
        record.updated_at = _now()
        return True

    def get_blocked_tasks(self) -> list[OwnershipRecord]:
        return [r for r in self._records.values() if r.state == OwnershipState.BLOCKED]

    def get_unassigned_tasks(self) -> list[OwnershipRecord]:
        return [r for r in self._records.values() if r.state == OwnershipState.UNASSIGNED]

    def get_tasks_by_owner(self, agent_id: AgentID) -> list[OwnershipRecord]:
        return [
            r for r in self._records.values() if r.is_owned_by(agent_id)
        ]

    def is_double_ownership(
        self,
        task_id: TaskID,
        agent_id: AgentID,
    ) -> bool:
        """Check if assigning this agent would create double ownership."""
        record = self.get_record(task_id)
        if record is None:
            return False
        return record.primary_owner is not None and record.primary_owner != agent_id

    def to_dict(self) -> dict[str, Any]:
        return {
            str(tid): r.to_dict() for tid, r in self._records.items()
        }
