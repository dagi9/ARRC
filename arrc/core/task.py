"""Task model and lifecycle management for ARRC Core.

Task lifecycle states:
  pending         — created, not yet assigned
  assigned        — assigned to an agent
  running         — agent is actively working
  awaiting_review — completed by agent, waiting for QA review
  rejected        — QA rejected the deliverable
  retry_pending   — task queued for retry after rejection
  completed       — successfully finished and verified
  failed          — execution failed permanently
  cancelled       — cancelled before completion
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class TaskStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    ASSIGNED = "assigned"
    RUNNING = "running"
    AWAITING_REVIEW = "awaiting_review"
    REJECTED = "rejected"
    RETRY_PENDING = "retry_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


# Valid transitions: from_status -> set of allowed to_statuses
VALID_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PENDING: {TaskStatus.ASSIGNED, TaskStatus.READY, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
    TaskStatus.READY: {TaskStatus.ASSIGNED, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
    TaskStatus.ASSIGNED: {TaskStatus.RUNNING, TaskStatus.CANCELLED},
    TaskStatus.RUNNING: {TaskStatus.AWAITING_REVIEW, TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.AWAITING_REVIEW: {TaskStatus.COMPLETED, TaskStatus.REJECTED, TaskStatus.CANCELLED},
    TaskStatus.REJECTED: {TaskStatus.RETRY_PENDING, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.RETRY_PENDING: {TaskStatus.ASSIGNED, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.BLOCKED: {TaskStatus.READY, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.COMPLETED: set(),  # terminal
    TaskStatus.FAILED: set(),     # terminal
    TaskStatus.CANCELLED: set(),  # terminal
}


class TaskPriority(int, Enum):
    BACKGROUND = 10
    LOW = 25
    NORMAL = 50
    HIGH = 75
    CRITICAL = 100


@dataclass
class Task:
    """A unit of work in the ARRC system."""

    task_id: str
    title: str
    description: str = ""
    status: TaskStatus = TaskStatus.PENDING
    priority: int = int(TaskPriority.NORMAL)
    role_required: str | None = None
    model_assigned: str | None = None
    dependencies: list[str] = field(default_factory=list)
    assigned_agent_id: str | None = None
    parent_task_id: str | None = None
    result: dict[str, Any] | None = None
    error_message: str | None = None
    correlation_id: str = ""
    execution_id: str | None = None
    acceptance_criteria: list[str] = field(default_factory=list)
    deliverable_refs: list[str] = field(default_factory=list)
    project_id: str | None = None
    workspace_root: str | None = None
    created_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    completed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "description": self.description,
            "status": self.status.value,
            "priority": self.priority,
            "role_required": self.role_required,
            "model_assigned": self.model_assigned,
            "dependencies": self.dependencies,
            "assigned_agent_id": self.assigned_agent_id,
            "parent_task_id": self.parent_task_id,
            "result": self.result,
            "error_message": self.error_message,
            "correlation_id": self.correlation_id,
            "execution_id": self.execution_id,
            "acceptance_criteria": self.acceptance_criteria,
            "deliverable_refs": self.deliverable_refs,
            "project_id": self.project_id,
            "workspace_root": self.workspace_root,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Task":
        return cls(
            task_id=data["task_id"],
            title=data["title"],
            description=data.get("description", ""),
            status=TaskStatus(data.get("status", "pending")),
            priority=int(data.get("priority", 50)),
            role_required=data.get("role_required"),
            model_assigned=data.get("model_assigned"),
            dependencies=data.get("dependencies", []),
            assigned_agent_id=data.get("assigned_agent_id"),
            parent_task_id=data.get("parent_task_id"),
            result=data.get("result"),
            error_message=data.get("error_message"),
            correlation_id=data.get("correlation_id", ""),
            execution_id=data.get("execution_id"),
            acceptance_criteria=data.get("acceptance_criteria", []),
            deliverable_refs=data.get("deliverable_refs", []),
            project_id=data.get("project_id"),
            workspace_root=data.get("workspace_root"),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            completed_at=data.get("completed_at"),
        )

    def can_transition(self, new_status: TaskStatus) -> bool:
        """Check if a transition to new_status is valid from current status."""
        return new_status in VALID_TRANSITIONS.get(self.status, set())

    def transition(self, new_status: TaskStatus, changed_by: str = "system") -> None:
        """Transition to a new status with validation and timestamp updates.

        Raises ValueError if the transition is invalid.
        """
        if not self.can_transition(new_status):
            raise ValueError(
                f"Invalid task transition: {self.status.value} -> {new_status.value}"
            )
        self.status = new_status
        self.updated_at = _now()
        if new_status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
            self.completed_at = _now()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
