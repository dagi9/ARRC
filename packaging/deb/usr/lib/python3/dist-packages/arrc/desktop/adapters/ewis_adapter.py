"""EWIS service adapter for Desktop integration.

Connects Desktop to NG4 EWIS (Engineering Workspace Integration
System). Provides read-only access to workspaces, change sets,
conflicts, integrations, and rollbacks.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db


class EWISAdapter:
    """Read-only adapter for EWIS workspace and change-set data."""

    def __init__(self) -> None:
        self._db = get_db()

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def list_workspaces(self, project_id: Optional[str] = None) -> list[dict]:
        """List workspaces."""
        try:
            if project_id:
                rows = self._db.fetchall(
                    "SELECT * FROM workspaces WHERE project_id = ?",
                    (project_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM workspaces")
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_workspace(self, workspace_id: str) -> Optional[dict]:
        """Get a workspace by ID."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM workspaces WHERE workspace_id = ?",
                (workspace_id,),
            )
            return dict(row) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Change sets
    # ------------------------------------------------------------------

    def list_change_sets(
        self,
        workspace_id: Optional[str] = None,
        objective_id: Optional[str] = None,
    ) -> list[dict]:
        """List change sets, optionally filtered."""
        try:
            conditions = []
            params = []
            if workspace_id:
                conditions.append("workspace_id = ?")
                params.append(workspace_id)
            if objective_id:
                conditions.append("objective_id = ?")
                params.append(objective_id)
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            rows = self._db.fetchall(
                f"SELECT * FROM change_sets{where} ORDER BY created_at DESC",
                params,
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_change_set(self, change_set_id: str) -> Optional[dict]:
        """Get a change set by ID."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM change_sets WHERE change_set_id = ?",
                (change_set_id,),
            )
            return dict(row) if row else None
        except Exception:
            return None

    def get_change_set_files(self, change_set_id: str) -> list[dict]:
        """Get files changed in a change set."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM change_set_files WHERE change_set_id = ?",
                (change_set_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Conflicts
    # ------------------------------------------------------------------

    def list_conflicts(self, change_set_id: Optional[str] = None) -> list[dict]:
        """List integration conflicts."""
        try:
            if change_set_id:
                rows = self._db.fetchall(
                    "SELECT * FROM conflicts WHERE change_set_id = ?",
                    (change_set_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM conflicts")
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Integrations
    # ------------------------------------------------------------------

    def list_integrations(self, objective_id: Optional[str] = None) -> list[dict]:
        """List integration operations."""
        try:
            if objective_id:
                rows = self._db.fetchall(
                    "SELECT * FROM integrations WHERE objective_id = ?",
                    (objective_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM integrations")
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Rollbacks
    # ------------------------------------------------------------------

    def list_rollbacks(self, change_set_id: Optional[str] = None) -> list[dict]:
        """List rollback operations."""
        try:
            if change_set_id:
                rows = self._db.fetchall(
                    "SELECT * FROM rollbacks WHERE change_set_id = ?",
                    (change_set_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM rollbacks")
            return [dict(r) for r in rows]
        except Exception:
            return []
