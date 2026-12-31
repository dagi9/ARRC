"""EWIS — Workspace isolation strategy.

Provides lightweight workspace isolation suitable for ARRC's constrained
hardware. Uses controlled working directories with canonical path
resolution and symlink escape prevention — the same approach as the
existing BashExecutor and ArtifactManager.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID, WorkspaceID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IsolationStrategy(str, Enum):
    """Isolation strategies for workspaces."""

    CONTROLLED_DIRECTORY = "controlled_directory"   # canonical path enforcement
    GIT_WORKTREE = "git_worktree"                   # git worktree-based isolation
    PATCH_BASED = "patch_based"                     # patch-based isolated changes


@dataclass
class IsolationBoundary:
    """Defines the isolation boundary for a workspace."""

    workspace_id: WorkspaceID
    agent_id: AgentID
    session_id: SessionID
    strategy: IsolationStrategy
    root_path: str
    allowed_paths: list[str] = field(default_factory=list)  # relative paths agent may access
    denied_paths: list[str] = field(default_factory=list)   # relative paths agent may NOT access
    protected_files: list[str] = field(default_factory=list)  # files that cannot be modified
    created_at: str = field(default_factory=_now)

    def is_path_allowed(self, relative_path: str) -> bool:
        """Check if a relative path is within the allowed boundary.

        Protected files are readable but not modifiable.
        """
        # Denied paths take precedence
        for denied in self.denied_paths:
            if relative_path == denied or relative_path.startswith(denied + "/"):
                return False
        # If allowed_paths is specified, path must match one
        if self.allowed_paths:
            for allowed in self.allowed_paths:
                if relative_path == allowed or relative_path.startswith(allowed + "/"):
                    return True
            return False
        # Otherwise, any path within workspace is allowed
        return True

    def can_modify(self, relative_path: str) -> bool:
        """Check if a path can be modified (not protected)."""
        if relative_path in self.protected_files:
            return False
        return self.is_path_allowed(relative_path)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": str(self.workspace_id),
            "agent_id": str(self.agent_id),
            "session_id": str(self.session_id),
            "strategy": self.strategy.value,
            "root_path": self.root_path,
            "allowed_paths": self.allowed_paths,
            "denied_paths": self.denied_paths,
            "protected_files": self.protected_files,
            "created_at": self.created_at,
        }


class WorkspaceIsolation:
    """Manages workspace isolation boundaries and path validation.

    Uses canonical path resolution (os.path.realpath) to prevent:
    - Path traversal (../)
    - Absolute path escapes
    - Symlink escapes outside workspace
    - Workspace replacement races
    """

    def __init__(self) -> None:
        self._boundaries: dict[str, IsolationBoundary] = {}

    def create_boundary(
        self,
        workspace_id: WorkspaceID,
        agent_id: AgentID,
        session_id: SessionID,
        root_path: str,
        strategy: IsolationStrategy = IsolationStrategy.CONTROLLED_DIRECTORY,
        allowed_paths: Optional[list[str]] = None,
        denied_paths: Optional[list[str]] = None,
        protected_files: Optional[list[str]] = None,
    ) -> IsolationBoundary:
        import os

        canonical_root = os.path.realpath(root_path)
        boundary = IsolationBoundary(
            workspace_id=workspace_id,
            agent_id=agent_id,
            session_id=session_id,
            strategy=strategy,
            root_path=canonical_root,
            allowed_paths=allowed_paths or [],
            denied_paths=denied_paths or [],
            protected_files=protected_files or [],
        )
        self._boundaries[str(workspace_id)] = boundary
        return boundary

    def get_boundary(self, workspace_id: WorkspaceID) -> Optional[IsolationBoundary]:
        return self._boundaries.get(str(workspace_id))

    def validate_path(
        self,
        workspace_id: WorkspaceID,
        relative_path: str,
        for_write: bool = False,
    ) -> str:
        """Validate and canonicalize a path within a workspace boundary.

        Returns the canonical absolute path. Raises ValueError if the
        path escapes the workspace or violates isolation rules.
        """
        boundary = self.get_boundary(workspace_id)
        if boundary is None:
            raise ValueError(f"No isolation boundary for workspace {workspace_id}")

        import os

        full_path = os.path.join(boundary.root_path, relative_path)
        canonical = os.path.realpath(full_path)

        # Ensure canonical path is within workspace root
        if not (
            canonical == boundary.root_path
            or canonical.startswith(boundary.root_path + os.sep)
        ):
            raise ValueError(
                f"Path escapes workspace: {relative_path} resolves to {canonical}"
            )

        # Check access rules
        rel = os.path.relpath(canonical, boundary.root_path)
        if for_write:
            if not boundary.can_modify(rel):
                raise ValueError(
                    f"Write not allowed for path: {relative_path}"
                )
        else:
            if not boundary.is_path_allowed(rel):
                raise ValueError(
                    f"Read not allowed for path: {relative_path}"
                )

        return canonical

    def add_protected_file(
        self,
        workspace_id: WorkspaceID,
        relative_path: str,
    ) -> bool:
        """Add a file to the protected list (cannot be modified)."""
        boundary = self.get_boundary(workspace_id)
        if boundary is None:
            return False
        if relative_path not in boundary.protected_files:
            boundary.protected_files.append(relative_path)
        return True

    def remove_boundary(self, workspace_id: WorkspaceID) -> bool:
        if str(workspace_id) in self._boundaries:
            del self._boundaries[str(workspace_id)]
            return True
        return False

    def list_boundaries(self) -> list[IsolationBoundary]:
        return list(self._boundaries.values())
