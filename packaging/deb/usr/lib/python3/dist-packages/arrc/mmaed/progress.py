"""M-Ma'ed — Collective progress and accountability.

Progress is derived from actual task and execution state, not from
agent-reported percentages. Contributions have provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID, TaskID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProgressMetric(str, Enum):
    """Types of progress metrics tracked for a team."""

    ASSIGNED = "assigned"           # tasks assigned
    ACCEPTED = "accepted"           # assignments accepted
    ACTIVE = "active"               # tasks in progress
    BLOCKED = "blocked"             # blocked tasks
    COMPLETED = "completed"         # completed tasks
    FAILED = "failed"               # failed tasks
    PENDING_REVIEW = "pending_review"  # awaiting review
    OUTSTANDING_DEPS = "outstanding_deps"  # unresolved dependencies
    ACCEPTED_DECISIONS = "accepted_decisions"
    UNRESOLVED_BLOCKERS = "unresolved_blockers"
    VERIFIED_CONTRIBUTIONS = "verified_contributions"


@dataclass
class ContributionRecord:
    """A tracked contribution by an agent to a shared objective."""

    contribution_id: str
    session_id: SessionID
    agent_id: AgentID
    task_id: Optional[TaskID] = None
    objective_id: Optional[str] = None
    description: str = ""
    artifacts: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    accepted_decisions: list[str] = field(default_factory=list)
    verification_status: str = "pending"  # pending/verified/rejected
    integration_status: str = "pending"   # pending/integrated/conflicted
    rework_count: int = 0
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_verified(self) -> bool:
        return self.verification_status == "verified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "contribution_id": self.contribution_id,
            "session_id": str(self.session_id),
            "agent_id": str(self.agent_id),
            "task_id": str(self.task_id) if self.task_id else None,
            "objective_id": self.objective_id,
            "description": self.description,
            "artifacts": self.artifacts,
            "findings": self.findings,
            "accepted_decisions": self.accepted_decisions,
            "verification_status": self.verification_status,
            "integration_status": self.integration_status,
            "rework_count": self.rework_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContributionRecord":
        return cls(
            contribution_id=data["contribution_id"],
            session_id=SessionID(data["session_id"]),
            agent_id=AgentID(data["agent_id"]),
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            objective_id=data.get("objective_id"),
            description=data.get("description", ""),
            artifacts=list(data.get("artifacts", [])),
            findings=list(data.get("findings", [])),
            accepted_decisions=list(data.get("accepted_decisions", [])),
            verification_status=data.get("verification_status", "pending"),
            integration_status=data.get("integration_status", "pending"),
            rework_count=int(data.get("rework_count", 0)),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
        )


@dataclass
class TeamProgressSummary:
    """Team-level progress derived from actual execution evidence.

    Progress is computed from task states, not agent self-reports.
    """

    session_id: SessionID
    total_tasks: int = 0
    assigned_tasks: int = 0
    accepted_tasks: int = 0
    active_tasks: int = 0
    blocked_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    pending_review: int = 0
    outstanding_dependencies: int = 0
    accepted_decisions: int = 0
    unresolved_blockers: int = 0
    verified_contributions: int = 0
    total_contributions: int = 0
    last_updated: str = field(default_factory=_now)

    @property
    def completion_rate(self) -> float:
        if self.total_tasks == 0:
            return 0.0
        return self.completed_tasks / self.total_tasks

    @property
    def is_stalled(self) -> bool:
        """True if there are active tasks but no completed work and blocked tasks exist."""
        return self.active_tasks > 0 and self.completed_tasks == 0 and self.blocked_tasks > 0

    @property
    def has_blockers(self) -> bool:
        return self.blocked_tasks > 0 or self.unresolved_blockers > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "total_tasks": self.total_tasks,
            "assigned_tasks": self.assigned_tasks,
            "accepted_tasks": self.accepted_tasks,
            "active_tasks": self.active_tasks,
            "blocked_tasks": self.blocked_tasks,
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "pending_review": self.pending_review,
            "outstanding_dependencies": self.outstanding_dependencies,
            "accepted_decisions": self.accepted_decisions,
            "unresolved_blockers": self.unresolved_blockers,
            "verified_contributions": self.verified_contributions,
            "total_contributions": self.total_contributions,
            "completion_rate": self.completion_rate,
            "is_stalled": self.is_stalled,
            "has_blockers": self.has_blockers,
            "last_updated": self.last_updated,
        }
