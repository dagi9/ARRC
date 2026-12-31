"""M-Ma'ed — Collective engineering session model.

A session represents one engineering objective and its associated team.
It provides explicit boundaries, isolation between sessions, and
authorization-aware access.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ObjectiveID,
    ProjectID,
    SessionID,
    TaskID,
    WorkflowID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionStatus(str, Enum):
    """Lifecycle states for a collective engineering session."""

    FORMING = "forming"        # session created, agents being onboarded
    ACTIVE = "active"          # team collaborating on the objective
    BLOCKED = "blocked"        # blocked by unresolved dependency/decision
    COMPLETED = "completed"    # objective achieved
    FAILED = "failed"          # objective could not be achieved
    CANCELLED = "cancelled"    # session cancelled before completion
    ARCHIVED = "archived"      # session closed for record-keeping


@dataclass
class SessionMember:
    """An agent participating in a collective engineering session."""

    agent_id: AgentID
    role_profile: str
    capabilities: list[str] = field(default_factory=list)
    joined_at: str = field(default_factory=_now)
    left_at: Optional[str] = None
    is_active: bool = True


@dataclass
class TaskAssignment:
    """A task assignment within a session, tracking ownership state."""

    task_id: TaskID
    workflow_node_id: str
    assigned_agent_id: Optional[AgentID] = None
    responsibility: str = ""
    status: str = "unassigned"  # unassigned/assigned/accepted/in_progress/blocked/awaiting_review/completed/failed/reassignment_requested
    dependencies: list[str] = field(default_factory=list)
    expected_outputs: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    completion_evidence: Optional[str] = None
    assignment_history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)


@dataclass
class CollectiveEngineeringSession:
    """A collective engineering session — one objective, one team.

    Sessions are isolated: agents only access sessions they are authorized
    for, and session contexts are never mixed across sessions.
    """

    session_id: SessionID
    objective_id: ObjectiveID
    specification_id: Optional[str] = None
    workflow_id: Optional[WorkflowID] = None
    project_id: Optional[ProjectID] = None
    team_composition_ref: Optional[str] = None
    members: dict[str, SessionMember] = field(default_factory=dict)
    status: SessionStatus = SessionStatus.FORMING
    shared_context_ref: Optional[str] = None
    task_assignments: dict[str, TaskAssignment] = field(default_factory=dict)
    dependency_state: dict[str, list[str]] = field(default_factory=dict)
    communication_records: list[str] = field(default_factory=list)
    contribution_records: list[str] = field(default_factory=list)
    progress_summary: Optional[dict[str, Any]] = None
    blockers: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def add_member(self, member: SessionMember) -> None:
        """Add a member to the session."""
        self.members[member.agent_id] = member
        self.updated_at = _now()

    def remove_member(self, agent_id: AgentID) -> None:
        """Remove a member from the session."""
        if agent_id in self.members:
            self.members[agent_id].left_at = _now()
            self.members[agent_id].is_active = False
            self.updated_at = _now()

    def active_members(self) -> list[SessionMember]:
        """Return currently active members."""
        return [m for m in self.members.values() if m.is_active]

    def has_member(self, agent_id: AgentID) -> bool:
        """Check if an agent is an active member."""
        m = self.members.get(agent_id)
        return m is not None and m.is_active

    def is_terminal(self) -> bool:
        return self.status in (
            SessionStatus.COMPLETED,
            SessionStatus.FAILED,
            SessionStatus.CANCELLED,
            SessionStatus.ARCHIVED,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "objective_id": str(self.objective_id),
            "specification_id": self.specification_id,
            "workflow_id": str(self.workflow_id) if self.workflow_id else None,
            "project_id": str(self.project_id) if self.project_id else None,
            "team_composition_ref": self.team_composition_ref,
            "members": {
                k: {
                    "agent_id": str(m.agent_id),
                    "role_profile": m.role_profile,
                    "capabilities": m.capabilities,
                    "joined_at": m.joined_at,
                    "left_at": m.left_at,
                    "is_active": m.is_active,
                }
                for k, m in self.members.items()
            },
            "status": self.status.value,
            "shared_context_ref": self.shared_context_ref,
            "task_assignments": {
                k: {
                    "task_id": str(v.task_id),
                    "workflow_node_id": v.workflow_node_id,
                    "assigned_agent_id": str(v.assigned_agent_id) if v.assigned_agent_id else None,
                    "responsibility": v.responsibility,
                    "status": v.status,
                    "dependencies": v.dependencies,
                    "expected_outputs": v.expected_outputs,
                    "acceptance_criteria": v.acceptance_criteria,
                    "completion_evidence": v.completion_evidence,
                    "assignment_history": v.assignment_history,
                    "created_at": v.created_at,
                    "updated_at": v.updated_at,
                }
                for k, v in self.task_assignments.items()
            },
            "dependency_state": self.dependency_state,
            "communication_records": self.communication_records,
            "contribution_records": self.contribution_records,
            "progress_summary": self.progress_summary,
            "blockers": self.blockers,
            "decisions": self.decisions,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CollectiveEngineeringSession":
        session = cls(
            session_id=SessionID(data["session_id"]),
            objective_id=ObjectiveID(data["objective_id"]),
            specification_id=data.get("specification_id"),
            workflow_id=WorkflowID(data["workflow_id"]) if data.get("workflow_id") else None,
            project_id=ProjectID(data["project_id"]) if data.get("project_id") else None,
            team_composition_ref=data.get("team_composition_ref"),
            status=SessionStatus(data.get("status", "forming")),
            shared_context_ref=data.get("shared_context_ref"),
            progress_summary=data.get("progress_summary"),
            blockers=list(data.get("blockers", [])),
            decisions=list(data.get("decisions", [])),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
        )
        for mid, mdata in data.get("members", {}).items():
            session.members[mid] = SessionMember(
                agent_id=AgentID(mdata["agent_id"]),
                role_profile=mdata["role_profile"],
                capabilities=list(mdata.get("capabilities", [])),
                joined_at=mdata.get("joined_at", _now()),
                left_at=mdata.get("left_at"),
                is_active=mdata.get("is_active", True),
            )
        for tid, tdata in data.get("task_assignments", {}).items():
            session.task_assignments[tid] = TaskAssignment(
                task_id=TaskID(tdata["task_id"]),
                workflow_node_id=tdata["workflow_node_id"],
                assigned_agent_id=AgentID(tdata["assigned_agent_id"]) if tdata.get("assigned_agent_id") else None,
                responsibility=tdata.get("responsibility", ""),
                status=tdata.get("status", "unassigned"),
                dependencies=list(tdata.get("dependencies", [])),
                expected_outputs=list(tdata.get("expected_outputs", [])),
                acceptance_criteria=list(tdata.get("acceptance_criteria", [])),
                completion_evidence=tdata.get("completion_evidence"),
                assignment_history=list(tdata.get("assignment_history", [])),
                created_at=tdata.get("created_at", _now()),
                updated_at=tdata.get("updated_at", _now()),
            )
        session.dependency_state = data.get("dependency_state", {})
        session.communication_records = list(data.get("communication_records", []))
        session.contribution_records = list(data.get("contribution_records", []))
        return session
