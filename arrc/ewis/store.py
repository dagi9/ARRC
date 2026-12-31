"""SQLite persistence store for EWIS (Engineering Workspace & Integration System).

EWIS reuses the existing ARRC SQLite database and applies additive,
versioned migrations (v52+) for EWIS-specific tables. No existing tables
are modified or dropped; existing ARRC data is persisted.

Durable EWIS data:
- workspace records
- workspace ownership and leases
- resource ownership and leases
- change sets
- file-change metadata
- conflict records
- integration plans
- integration operations
- rollback records
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database


def _json(value: Any) -> str:
    return json.dumps(value, default=str)


def _parse_json(value: Optional[str]) -> Any:
    if value is None or value == "":
        return None
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


# ---------------------------------------------------------------------------
# Schema migrations (additive, v52+)
# ---------------------------------------------------------------------------

EW_SCHEMA_VERSION = 52

EW_MIGRATIONS = [
    (
        52,
        """
        CREATE TABLE IF NOT EXISTS ewise_workspaces (
            workspace_id         TEXT PRIMARY KEY,
            project_id           TEXT NOT NULL,
            session_id           TEXT NOT NULL,
            agent_id             TEXT NOT NULL,
            task_ids             TEXT,
            workspace_type       TEXT NOT NULL DEFAULT 'agent_isolated',
            base_revision        TEXT,
            base_commit          TEXT,
            filesystem_location  TEXT NOT NULL DEFAULT '',
            status               TEXT NOT NULL DEFAULT 'provisioning',
            resource_allocation  TEXT,
            ownership_info       TEXT,
            change_set_ids       TEXT,
            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
            last_activity        TEXT NOT NULL DEFAULT (datetime('now')),
            metadata             TEXT
        );
        """,
    ),
    (
        53,
        """
        CREATE TABLE IF NOT EXISTS ewise_workspace_ownership (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id       TEXT NOT NULL,
            resource_id        TEXT NOT NULL,
            agent_id           TEXT NOT NULL,
            ownership_status   TEXT NOT NULL DEFAULT 'available',
            owning_task_id     TEXT,
            shared_readers     TEXT,
            shared_writers     TEXT,
            active_lease       TEXT,
            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (workspace_id) REFERENCES ewise_workspaces(workspace_id)
        );
        """,
    ),
    (
        54,
        """
        CREATE TABLE IF NOT EXISTS ewise_change_sets (
            change_set_id    TEXT PRIMARY KEY,
            project_id       TEXT NOT NULL,
            session_id       TEXT NOT NULL,
            agent_id         TEXT NOT NULL,
            task_id          TEXT NOT NULL,
            workspace_id     TEXT NOT NULL,
            base_revision    TEXT,
            changed_files    TEXT,
            change_summary   TEXT DEFAULT '',
            artifact_ids     TEXT,
            validation_state TEXT NOT NULL DEFAULT 'pending',
            integration_state TEXT NOT NULL DEFAULT 'pending',
            provenance       TEXT,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
            metadata         TEXT
        );
        """,
    ),
    (
        55,
        """
        CREATE TABLE IF NOT EXISTS ewise_conflicts (
            conflict_id          TEXT PRIMARY KEY,
            session_id           TEXT NOT NULL,
            affected_resources   TEXT,
            involved_change_sets TEXT,
            involved_agents      TEXT,
            conflict_category    TEXT NOT NULL DEFAULT 'file_level',
            source_revisions     TEXT,
            severity             TEXT NOT NULL DEFAULT 'medium',
            resolution_status    TEXT NOT NULL DEFAULT 'detected',
            resolution_history   TEXT,
            detected_at          TEXT NOT NULL DEFAULT (datetime('now')),
            resolved_at          TEXT,
            resolution_notes     TEXT
        );
        """,
    ),
    (
        56,
        """
        CREATE TABLE IF NOT EXISTS ewise_integration_plans (
            plan_id            TEXT PRIMARY KEY,
            session_id         TEXT NOT NULL,
            change_set_ids     TEXT,
            target_revision    TEXT,
            strategy           TEXT NOT NULL DEFAULT 'sequential',
            steps              TEXT,
            status             TEXT NOT NULL DEFAULT 'pending',
            authorized_by      TEXT,
            authorized_at      TEXT,
            started_at         TEXT,
            completed_at       TEXT,
            result_summary     TEXT,
            error_details      TEXT,
            created_at         TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """,
    ),
    (
        57,
        """
        CREATE TABLE IF NOT EXISTS ewise_rollbacks (
            rollback_id           TEXT PRIMARY KEY,
            session_id            TEXT NOT NULL,
            integration_plan_id   TEXT NOT NULL,
            original_revision     TEXT NOT NULL,
            applied_change_sets   TEXT,
            integration_target    TEXT NOT NULL,
            backup_reference      TEXT,
            resulting_revision    TEXT,
            rollback_eligible     INTEGER NOT NULL DEFAULT 1,
            status                TEXT NOT NULL DEFAULT 'pending',
            rollback_history      TEXT,
            created_at            TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at          TEXT,
            error_details         TEXT,
            notes                 TEXT
        );
        """,
    ),
    (
        58,
        """
        CREATE TABLE IF NOT EXISTS ewise_events (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id       TEXT NOT NULL UNIQUE,
            session_id     TEXT NOT NULL,
            workspace_id   TEXT,
            agent_id       TEXT,
            task_id        TEXT,
            change_set_id  TEXT,
            event_type     TEXT NOT NULL,
            correlation_id TEXT,
            timestamp      TEXT NOT NULL DEFAULT (datetime('now')),
            metadata       TEXT
        );
        """,
    ),
]


class EWStore:
    """SQLite persistence store for EWIS entities."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def migrate(self) -> None:
        """Apply EWIS migrations (v52+) to the database."""
        conn = self.db.connect()
        row = conn.execute("PRAGMA user_version").fetchone()
        current_version = row[0] if row else 0

        for version, sql in EW_MIGRATIONS:
            if current_version < version:
                conn.execute(sql)
                conn.execute(f"PRAGMA user_version = {version}")
                current_version = version

    # ------------------------------------------------------------------
    # Workspace persistence
    # ------------------------------------------------------------------

    def save_workspace(self, workspace_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO ewise_workspaces
               (workspace_id, project_id, session_id, agent_id, task_ids,
                workspace_type, base_revision, base_commit,
                filesystem_location, status, resource_allocation,
                ownership_info, change_set_ids, created_at,
                last_activity, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                workspace_data["workspace_id"],
                workspace_data["project_id"],
                workspace_data["session_id"],
                workspace_data["agent_id"],
                _json(workspace_data.get("task_ids", [])),
                workspace_data.get("workspace_type", "agent_isolated"),
                workspace_data.get("base_revision"),
                workspace_data.get("base_commit"),
                workspace_data.get("filesystem_location", ""),
                workspace_data.get("status", "provisioning"),
                _json(workspace_data.get("resource_allocation", {})),
                _json(workspace_data.get("ownership_info", {})),
                _json(workspace_data.get("change_set_ids", [])),
                workspace_data.get("created_at"),
                workspace_data.get("last_activity"),
                _json(workspace_data.get("metadata", {})),
            ),
        )

    def get_workspace(self, workspace_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM ewise_workspaces WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_workspaces(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_workspaces"
        params = []
        conditions = []
        if session_id:
            conditions.append("session_id = ?")
            params.append(session_id)
        if agent_id:
            conditions.append("agent_id = ?")
            params.append(agent_id)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Change set persistence
    # ------------------------------------------------------------------

    def save_change_set(self, change_set_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO ewise_change_sets
               (change_set_id, project_id, session_id, agent_id, task_id,
                workspace_id, base_revision, changed_files, change_summary,
                artifact_ids, validation_state, integration_state,
                provenance, created_at, updated_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                change_set_data["change_set_id"],
                change_set_data["project_id"],
                change_set_data["session_id"],
                change_set_data["agent_id"],
                change_set_data["task_id"],
                change_set_data["workspace_id"],
                change_set_data.get("base_revision"),
                _json(change_set_data.get("changed_files", [])),
                change_set_data.get("change_summary", ""),
                _json(change_set_data.get("artifact_ids", [])),
                change_set_data.get("validation_state", "pending"),
                change_set_data.get("integration_state", "pending"),
                _json(change_set_data.get("provenance", {})),
                change_set_data.get("created_at"),
                change_set_data.get("updated_at"),
                _json(change_set_data.get("metadata", {})),
            ),
        )

    def get_change_set(self, change_set_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM ewise_change_sets WHERE change_set_id = ?",
            (change_set_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_change_sets(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_change_sets"
        params = []
        conditions = []
        if session_id:
            conditions.append("session_id = ?")
            params.append(session_id)
        if agent_id:
            conditions.append("agent_id = ?")
            params.append(agent_id)
        if workspace_id:
            conditions.append("workspace_id = ?")
            params.append(workspace_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Conflict persistence
    # ------------------------------------------------------------------

    def save_conflict(self, conflict_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO ewise_conflicts
               (conflict_id, session_id, affected_resources,
                involved_change_sets, involved_agents, conflict_category,
                source_revisions, severity, resolution_status,
                resolution_history, detected_at, resolved_at,
                resolution_notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                conflict_data["conflict_id"],
                conflict_data["session_id"],
                _json(conflict_data.get("affected_resources", [])),
                _json(conflict_data.get("involved_change_sets", [])),
                _json(conflict_data.get("involved_agents", [])),
                conflict_data.get("conflict_category", "file_level"),
                _json(conflict_data.get("source_revisions", {})),
                conflict_data.get("severity", "medium"),
                conflict_data.get("resolution_status", "detected"),
                _json(conflict_data.get("resolution_history", [])),
                conflict_data.get("detected_at"),
                conflict_data.get("resolved_at"),
                conflict_data.get("resolution_notes"),
            ),
        )

    def list_conflicts(self, session_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_conflicts"
        params = []
        if session_id:
            query += " WHERE session_id = ?"
            params.append(session_id)
        query += " ORDER BY detected_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Integration plan persistence
    # ------------------------------------------------------------------

    def save_integration_plan(self, plan_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO ewise_integration_plans
               (plan_id, session_id, change_set_ids, target_revision,
                strategy, steps, status, authorized_by, authorized_at,
                started_at, completed_at, result_summary, error_details,
                created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_data["plan_id"],
                plan_data["session_id"],
                _json(plan_data.get("change_set_ids", [])),
                plan_data.get("target_revision"),
                plan_data.get("strategy", "sequential"),
                _json(plan_data.get("steps", [])),
                plan_data.get("status", "pending"),
                plan_data.get("authorized_by"),
                plan_data.get("authorized_at"),
                plan_data.get("started_at"),
                plan_data.get("completed_at"),
                _json(plan_data.get("result_summary", {})),
                plan_data.get("error_details"),
                plan_data.get("created_at"),
            ),
        )

    def list_integration_plans(
        self,
        session_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_integration_plans"
        params = []
        if session_id:
            query += " WHERE session_id = ?"
            params.append(session_id)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Rollback persistence
    # ------------------------------------------------------------------

    def save_rollback(self, rollback_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO ewise_rollbacks
               (rollback_id, session_id, integration_plan_id,
                original_revision, applied_change_sets,
                integration_target, backup_reference, resulting_revision,
                rollback_eligible, status, rollback_history,
                created_at, completed_at, error_details, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rollback_data["rollback_id"],
                rollback_data["session_id"],
                rollback_data["integration_plan_id"],
                rollback_data["original_revision"],
                _json(rollback_data.get("applied_change_sets", [])),
                rollback_data["integration_target"],
                rollback_data.get("backup_reference"),
                rollback_data.get("resulting_revision"),
                1 if rollback_data.get("rollback_eligible", True) else 0,
                rollback_data.get("status", "pending"),
                _json(rollback_data.get("rollback_history", [])),
                rollback_data.get("created_at"),
                rollback_data.get("completed_at"),
                rollback_data.get("error_details"),
                rollback_data.get("notes"),
            ),
        )

    def list_rollbacks(self, session_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_rollbacks"
        params = []
        if session_id:
            query += " WHERE session_id = ?"
            params.append(session_id)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Event persistence
    # ------------------------------------------------------------------

    def save_event(self, event_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO ewise_events
               (event_id, session_id, workspace_id, agent_id, task_id,
                change_set_id, event_type, correlation_id, timestamp, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_data["event_id"],
                event_data["session_id"],
                event_data.get("workspace_id"),
                event_data.get("agent_id"),
                event_data.get("task_id"),
                event_data.get("change_set_id"),
                event_data["event_type"],
                event_data.get("correlation_id"),
                event_data.get("timestamp"),
                _json(event_data.get("metadata", {})),
            ),
        )

    def list_events(
        self,
        session_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM ewise_events"
        params = []
        if session_id:
            query += " WHERE session_id = ?"
            params.append(session_id)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]
