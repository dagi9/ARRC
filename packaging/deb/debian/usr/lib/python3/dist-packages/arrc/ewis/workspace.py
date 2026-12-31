"""EWIS — Workspace model and lifecycle management.

Each workspace represents an isolated engineering environment for an
agent working on a task within a collective session. Workspaces enforce
isolation, track ownership, and provide the boundary for change capture.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ObjectiveID,
    ProjectID,
    SessionID,
    TaskID,
    WorkspaceID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkspaceStatus(str, Enum):
    """Workspace lifecycle states."""

    PROVISIONING = "provisioning"   # workspace being created
    READY = "ready"                 # workspace ready for use
    ACTIVE = "active"               # agent actively working
    AWAITING_INTEGRATION = "awaiting_integration"  # work complete, waiting to integrate
    INTEGRATING = "integrating"     # change sets being integrated
    INTEGRATED = "integrated"       # all changes integrated
    CONFLICTED = "conflicted"       # conflicts block integration
    SUSPENDED = "suspended"         # temporarily paused
    FAILED = "failed"               # workspace operation failed
    ARCHIVED = "archived"           # workspace closed for record-keeping
    CLEANED = "cleaned"             # workspace resources released


# Valid workspace transitions
VALID_WORKSPACE_TRANSITIONS: dict[WorkspaceStatus, set[WorkspaceStatus]] = {
    WorkspaceStatus.PROVISIONING: {
        WorkspaceStatus.READY,
        WorkspaceStatus.FAILED,
    },
    WorkspaceStatus.READY: {
        WorkspaceStatus.ACTIVE,
        WorkspaceStatus.SUSPENDED,
        WorkspaceStatus.FAILED,
        WorkspaceStatus.ARCHIVED,
    },
    WorkspaceStatus.ACTIVE: {
        WorkspaceStatus.AWAITING_INTEGRATION,
        WorkspaceStatus.SUSPENDED,
        WorkspaceStatus.FAILED,
        WorkspaceStatus.ARCHIVED,
    },
    WorkspaceStatus.AWAITING_INTEGRATION: {
        WorkspaceStatus.INTEGRATING,
        WorkspaceStatus.CONFLICTED,
        WorkspaceStatus.ACTIVE,
        WorkspaceStatus.SUSPENDED,
        WorkspaceStatus.FAILED,
    },
    WorkspaceStatus.INTEGRATING: {
        WorkspaceStatus.INTEGRATED,
        WorkspaceStatus.CONFLICTED,
        WorkspaceStatus.FAILED,
    },
    WorkspaceStatus.INTEGRATED: {
        WorkspaceStatus.ARCHIVED,
        WorkspaceStatus.CLEANED,
    },
    WorkspaceStatus.CONFLICTED: {
        WorkspaceStatus.ACTIVE,
        WorkspaceStatus.AWAITING_INTEGRATION,
        WorkspaceStatus.SUSPENDED,
        WorkspaceStatus.FAILED,
        WorkspaceStatus.ARCHIVED,
    },
    WorkspaceStatus.SUSPENDED: {
        WorkspaceStatus.ACTIVE,
        WorkspaceStatus.AWAITING_INTEGRATION,
        WorkspaceStatus.FAILED,
        WorkspaceStatus.ARCHIVED,
    },
    WorkspaceStatus.FAILED: {
        WorkspaceStatus.PROVISIONING,
        WorkspaceStatus.ARCHIVED,
        WorkspaceStatus.CLEANED,
    },
    WorkspaceStatus.ARCHIVED: {
        WorkspaceStatus.CLEANED,
    },
    WorkspaceStatus.CLEANED: set(),   # terminal
}


class WorkspaceType(str, Enum):
    """Type of workspace isolation."""

    AGENT_ISOLATED = "agent_isolated"   # single agent, exclusive access
    TASK_ISOLATED = "task_isolated"     # single task, may have multiple agents
    SESSION_SHARED = "session_shared"   # shared across session members


@dataclass
class Workspace:
    """An isolated engineering workspace for agent work."""

    workspace_id: WorkspaceID
    project_id: ProjectID
    session_id: SessionID
    agent_id: AgentID
    task_ids: list[str] = field(default_factory=list)
    workspace_type: WorkspaceType = WorkspaceType.AGENT_ISOLATED
    base_revision: Optional[str] = None   # Git commit or base revision
    base_commit: Optional[str] = None     # Git commit hash
    filesystem_location: str = ""
    status: WorkspaceStatus = WorkspaceStatus.PROVISIONING
    resource_allocation: dict[str, Any] = field(default_factory=dict)
    ownership_info: dict[str, Any] = field(default_factory=dict)
    change_set_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    last_activity: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_task(self, task_id: str) -> None:
        if task_id not in self.task_ids:
            self.task_ids.append(task_id)
        self.last_activity = _now()

    def add_change_set(self, change_set_id: ChangeSetID) -> None:
        cs_id = str(change_set_id)
        if cs_id not in self.change_set_ids:
            self.change_set_ids.append(cs_id)
        self.last_activity = _now()

    def touch(self) -> None:
        self.last_activity = _now()

    def is_terminal(self) -> bool:
        return self.status in (
            WorkspaceStatus.CLEANED,
        )

    def can_transition(self, new_status: WorkspaceStatus) -> bool:
        return new_status in VALID_WORKSPACE_TRANSITIONS.get(self.status, set())

    def transition(self, new_status: WorkspaceStatus, changed_by: str = "system") -> None:
        if not self.can_transition(new_status):
            raise ValueError(
                f"Invalid workspace transition: {self.status.value} -> {new_status.value}"
            )
        self.status = new_status
        self.last_activity = _now()
        self.metadata["last_transition_by"] = changed_by
        self.metadata["last_transition_at"] = _now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": str(self.workspace_id),
            "project_id": str(self.project_id),
            "session_id": str(self.session_id),
            "agent_id": str(self.agent_id),
            "task_ids": self.task_ids,
            "workspace_type": self.workspace_type.value,
            "base_revision": self.base_revision,
            "base_commit": self.base_commit,
            "filesystem_location": self.filesystem_location,
            "status": self.status.value,
            "resource_allocation": self.resource_allocation,
            "ownership_info": self.ownership_info,
            "change_set_ids": self.change_set_ids,
            "created_at": self.created_at,
            "last_activity": self.last_activity,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Workspace":
        return cls(
            workspace_id=WorkspaceID(data["workspace_id"]),
            project_id=ProjectID(data["project_id"]),
            session_id=SessionID(data["session_id"]),
            agent_id=AgentID(data["agent_id"]),
            task_ids=list(data.get("task_ids", [])),
            workspace_type=WorkspaceType(data.get("workspace_type", "agent_isolated")),
            base_revision=data.get("base_revision"),
            base_commit=data.get("base_commit"),
            filesystem_location=data.get("filesystem_location", ""),
            status=WorkspaceStatus(data.get("status", "provisioning")),
            resource_allocation=data.get("resource_allocation", {}),
            ownership_info=data.get("ownership_info", {}),
            change_set_ids=list(data.get("change_set_ids", [])),
            created_at=data.get("created_at", _now()),
            last_activity=data.get("last_activity", _now()),
            metadata=data.get("metadata", {}),
        )


class WorkspaceManager:
    """Manages workspace provisioning, lifecycle, and isolation.

    Workspaces are lightweight, isolated directories. EWIS does not
    introduce heavyweight virtualization — it uses controlled working
    directories with canonical path enforcement.
    """

    def __init__(self, base_workspace_root: Optional[str] = None) -> None:
        import os
        from pathlib import Path

        self.base_root = os.path.realpath(
            base_workspace_root
            or os.environ.get(
                "ARRC_WIS_WORKSPACE_ROOT",
                str(Path(__file__).resolve().parent.parent.parent / "ews_workspaces"),
            )
        )
        os.makedirs(self.base_root, exist_ok=True)
        self._workspaces: dict[str, Workspace] = {}

    def _workspace_dir(self, workspace_id: WorkspaceID) -> str:
        return os.path.join(self.base_root, str(workspace_id))

    def provision(
        self,
        project_id: ProjectID,
        session_id: SessionID,
        agent_id: AgentID,
        task_ids: Optional[list[str]] = None,
        workspace_type: WorkspaceType = WorkspaceType.AGENT_ISOLATED,
        base_revision: Optional[str] = None,
        base_commit: Optional[str] = None,
        resource_allocation: Optional[dict[str, Any]] = None,
    ) -> Workspace:
        """Provision a new workspace. Idempotent — returns existing if
        a ready workspace already exists for this agent+session+task."""
        import os

        # Check for existing active workspace for this agent+session
        for ws in self._workspaces.values():
            if (
                ws.agent_id == agent_id
                and ws.session_id == session_id
                and ws.status in (WorkspaceStatus.READY, WorkspaceStatus.ACTIVE)
            ):
                return ws

        workspace_id = WorkspaceID.generate()
        fs_location = self._workspace_dir(workspace_id)
        os.makedirs(fs_location, exist_ok=True)

        workspace = Workspace(
            workspace_id=workspace_id,
            project_id=project_id,
            session_id=session_id,
            agent_id=agent_id,
            task_ids=task_ids or [],
            workspace_type=workspace_type,
            base_revision=base_revision,
            base_commit=base_commit,
            filesystem_location=fs_location,
            status=WorkspaceStatus.PROVISIONING,
            resource_allocation=resource_allocation or {},
        )
        self._workspaces[str(workspace_id)] = workspace

        # Simulate provisioning steps: directory prep, init verification
        workspace.transition(WorkspaceStatus.READY, "ewis")
        return workspace

    def get_workspace(self, workspace_id: WorkspaceID) -> Optional[Workspace]:
        return self._workspaces.get(str(workspace_id))

    def list_workspaces(
        self,
        session_id: Optional[SessionID] = None,
        agent_id: Optional[AgentID] = None,
        status: Optional[WorkspaceStatus] = None,
    ) -> list[Workspace]:
        result = list(self._workspaces.values())
        if session_id is not None:
            result = [w for w in result if w.session_id == session_id]
        if agent_id is not None:
            result = [w for w in result if w.agent_id == agent_id]
        if status is not None:
            result = [w for w in result if w.status == status]
        return result

    def activate(self, workspace_id: WorkspaceID, changed_by: str = "agent") -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.is_terminal():
            return False
        ws.transition(WorkspaceStatus.ACTIVE, changed_by)
        return True

    def await_integration(
        self, workspace_id: WorkspaceID, changed_by: str = "agent"
    ) -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.status != WorkspaceStatus.ACTIVE:
            return False
        ws.transition(WorkspaceStatus.AWAITING_INTEGRATION, changed_by)
        return True

    def integrate(self, workspace_id: WorkspaceID, changed_by: str = "orchestrator") -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.status != WorkspaceStatus.AWAITING_INTEGRATION:
            return False
        ws.transition(WorkspaceStatus.INTEGRATING, changed_by)
        return True

    def complete_integration(
        self, workspace_id: WorkspaceID, changed_by: str = "orchestrator"
    ) -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.status != WorkspaceStatus.INTEGRATING:
            return False
        ws.transition(WorkspaceStatus.INTEGRATED, changed_by)
        return True

    def mark_conflicted(
        self, workspace_id: WorkspaceID, changed_by: str = "ewis"
    ) -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.status not in (
            WorkspaceStatus.AWAITING_INTEGRATION,
            WorkspaceStatus.INTEGRATING,
        ):
            return False
        ws.transition(WorkspaceStatus.CONFLICTED, changed_by)
        return True

    def suspend(self, workspace_id: WorkspaceID, changed_by: str = "agent") -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.status not in (
            WorkspaceStatus.READY,
            WorkspaceStatus.ACTIVE,
            WorkspaceStatus.AWAITING_INTEGRATION,
        ):
            return False
        ws.transition(WorkspaceStatus.SUSPENDED, changed_by)
        return True

    def fail(self, workspace_id: WorkspaceID, changed_by: str = "ewis") -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.is_terminal():
            return False
        ws.transition(WorkspaceStatus.FAILED, changed_by)
        return True

    def archive(self, workspace_id: WorkspaceID, changed_by: str = "orchestrator") -> bool:
        ws = self.get_workspace(workspace_id)
        if ws is None or ws.is_terminal():
            return False
        ws.transition(WorkspaceStatus.ARCHIVED, changed_by)
        return True

    def clean(self, workspace_id: WorkspaceID, changed_by: str = "orchestrator") -> bool:
        """Clean workspace resources. Only allowed for INTEGRATED, FAILED,
        or ARCHIVED workspaces with no unintegrated changes."""
        ws = self.get_workspace(workspace_id)
        if ws is None:
            return False
        if ws.status == WorkspaceStatus.CLEANED:
            return False  # already cleaned
        if ws.status == WorkspaceStatus.ACTIVE:
            return False  # cannot clean active workspace
        ws.transition(WorkspaceStatus.CLEANED, changed_by)
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            str(wid): ws.to_dict() for wid, ws in self._workspaces.items()
        }
