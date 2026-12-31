"""EWIS — Change-set management.

A change set represents the modifications contributed by an agent or
coordinated task. Changes are captured from authorized workspaces with
actual diff inspection — never trusting agent-reported summaries alone.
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
    SessionID,
    TaskID,
    WorkspaceID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChangeType(str, Enum):
    """Type of file change."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    METADATA = "metadata"


@dataclass
class FileChange:
    """A single file change within a change set."""

    new_path: str
    change_type: ChangeType = ChangeType.MODIFIED
    old_path: Optional[str] = None  # for renames
    old_hash: Optional[str] = None  # SHA-256 of old content
    new_hash: Optional[str] = None  # SHA-256 of new content
    old_size: Optional[int] = None
    new_size: Optional[int] = None
    patch: Optional[str] = None  # unified diff for modified files
    is_binary: bool = False
    is_secret: bool = False  # detected secret/credential file
    is_protected: bool = False  # protected resource
    is_outside_workspace: bool = False  # change outside approved workspace

    def to_dict(self) -> dict[str, Any]:
        return {
            "change_type": self.change_type.value,
            "old_path": self.old_path,
            "new_path": self.new_path,
            "old_hash": self.old_hash,
            "new_hash": self.new_hash,
            "old_size": self.old_size,
            "new_size": self.new_size,
            "patch": self.patch,
            "is_binary": self.is_binary,
            "is_secret": self.is_secret,
            "is_protected": self.is_protected,
            "is_outside_workspace": self.is_outside_workspace,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FileChange":
        return cls(
            new_path=data.get("new_path", ""),
            change_type=ChangeType(data.get("change_type", "modified")),
            old_path=data.get("old_path"),
            old_hash=data.get("old_hash"),
            new_hash=data.get("new_hash"),
            old_size=data.get("old_size"),
            new_size=data.get("new_size"),
            patch=data.get("patch"),
            is_binary=data.get("is_binary", False),
            is_secret=data.get("is_secret", False),
            is_protected=data.get("is_protected", False),
            is_outside_workspace=data.get("is_outside_workspace", False),
        )


class ChangeSetStatus(str, Enum):
    """Change-set lifecycle states."""

    DRAFT = "draft"                # being constructed
    SUBMITTED = "submitted"        # submitted for validation
    VALIDATING = "validating"      # under validation
    VALIDATED = "validated"        # passed validation
    REJECTED = "rejected"          # failed validation
    AWAITING_INTEGRATION = "awaiting_integration"  # ready to integrate
    INTEGRATING = "integrating"    # being integrated
    INTEGRATED = "integrated"      # successfully integrated
    CONFLICTED = "conflicted"      # conflicts block integration
    ROLLED_BACK = "rolled_back"    # integration rolled back
    ABANDONED = "abandoned"        # abandoned by agent


@dataclass
class ChangeSet:
    """A captured change set from an authorized workspace."""

    change_set_id: ChangeSetID
    project_id: ProjectID
    session_id: SessionID
    agent_id: AgentID
    task_id: TaskID
    workspace_id: WorkspaceID
    base_revision: Optional[str] = None
    changed_files: list[FileChange] = field(default_factory=list)
    change_summary: str = ""
    artifact_ids: list[str] = field(default_factory=list)
    validation_state: str = "pending"  # pending/validated/rejected
    integration_state: str = "pending"  # pending/integrating/integrated/conflicted
    provenance: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_file_change(self, change: FileChange) -> None:
        self.changed_files.append(change)
        self.updated_at = _now()

    def get_changes_by_type(self, change_type: ChangeType) -> list[FileChange]:
        return [c for c in self.changed_files if c.change_type == change_type]

    def has_secret_changes(self) -> bool:
        return any(c.is_secret for c in self.changed_files)

    def has_protected_changes(self) -> bool:
        return any(c.is_protected for c in self.changed_files)

    def has_outside_workspace_changes(self) -> bool:
        return any(c.is_outside_workspace for c in self.changed_files)

    def is_valid(self) -> bool:
        return (
            self.validation_state == "validated"
            and not self.has_secret_changes()
            and not self.has_protected_changes()
            and not self.has_outside_workspace_changes()
        )

    def is_terminal(self) -> bool:
        return self.integration_state in (
            "integrated",
            "rolled_back",
            "abandoned",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "change_set_id": str(self.change_set_id),
            "project_id": str(self.project_id),
            "session_id": str(self.session_id),
            "agent_id": str(self.agent_id),
            "task_id": str(self.task_id),
            "workspace_id": str(self.workspace_id),
            "base_revision": self.base_revision,
            "changed_files": [c.to_dict() for c in self.changed_files],
            "change_summary": self.change_summary,
            "artifact_ids": self.artifact_ids,
            "validation_state": self.validation_state,
            "integration_state": self.integration_state,
            "provenance": self.provenance,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChangeSet":
        cs = cls(
            change_set_id=ChangeSetID(data["change_set_id"]),
            project_id=ProjectID(data["project_id"]),
            session_id=SessionID(data["session_id"]),
            agent_id=AgentID(data["agent_id"]),
            task_id=TaskID(data["task_id"]),
            workspace_id=WorkspaceID(data["workspace_id"]),
            base_revision=data.get("base_revision"),
            change_summary=data.get("change_summary", ""),
            artifact_ids=list(data.get("artifact_ids", [])),
            validation_state=data.get("validation_state", "pending"),
            integration_state=data.get("integration_state", "pending"),
            provenance=data.get("provenance", {}),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            metadata=data.get("metadata", {}),
        )
        for fc in data.get("changed_files", []):
            cs.changed_files.append(FileChange.from_dict(fc))
        return cs
