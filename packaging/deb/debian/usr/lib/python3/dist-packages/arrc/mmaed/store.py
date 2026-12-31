"""SQLite persistence store for M-Ma'ed Collective Engineering System.

M-Ma'ed reuses the existing ARRC SQLite database and applies additive,
versioned migrations (v42+) for M-Ma'ed-specific tables. No existing tables
are modified or dropped; existing ARRC data is preserved.

Durable M-Ma'ed data:
- Collective engineering sessions
- Session context entries
- Task ownership records
- Communication messages
- Decision records
- Contribution records
- Coordination signals
- Progress snapshots
- Recovery handoffs

Redis is not introduced here; M-Ma'ed durable state lives in SQLite.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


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
# Schema migrations (additive, v42+)
# ---------------------------------------------------------------------------

MM_SCHEMA_VERSION = 42

MM_MIGRATIONS = [
    (
        42,
        """
        CREATE TABLE IF NOT EXISTS mmaed_sessions (
            session_id            TEXT PRIMARY KEY,
            objective_id          TEXT NOT NULL,
            specification_id      TEXT,
            workflow_id           TEXT,
            project_id            TEXT,
            team_composition_ref  TEXT,
            status                TEXT NOT NULL DEFAULT 'forming',
            shared_context_ref    TEXT,
            progress_summary      TEXT,
            blockers              TEXT,
            decisions             TEXT,
            created_at            TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at            TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """,
    ),
    (
        43,
        """
        CREATE TABLE IF NOT EXISTS mmaed_session_members (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id     TEXT NOT NULL,
            agent_id       TEXT NOT NULL,
            role_profile   TEXT NOT NULL,
            capabilities   TEXT,
            joined_at      TEXT NOT NULL DEFAULT (datetime('now')),
            left_at        TEXT,
            is_active      INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        44,
        """
        CREATE TABLE IF NOT EXISTS mmaed_task_assignments (
            id                     INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id             TEXT NOT NULL,
            task_id                TEXT NOT NULL,
            workflow_node_id       TEXT NOT NULL,
            assigned_agent_id      TEXT,
            responsibility         TEXT DEFAULT '',
            status                 TEXT NOT NULL DEFAULT 'unassigned',
            dependencies           TEXT,
            expected_outputs       TEXT,
            acceptance_criteria    TEXT,
            completion_evidence    TEXT,
            assignment_history     TEXT,
            dependency_status      TEXT,
            created_at             TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at             TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        45,
        """
        CREATE TABLE IF NOT EXISTS mmaed_context_entries (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id          TEXT NOT NULL,
            entry_key           TEXT NOT NULL,
            entry_value         TEXT,
            access_level        TEXT NOT NULL DEFAULT 'task_specific',
            contributing_agent  TEXT,
            associated_task     TEXT,
            source_artifact     TEXT,
            source_evidence     TEXT,
            confidence          REAL NOT NULL DEFAULT 1.0,
            verification_status TEXT NOT NULL DEFAULT 'proposed',
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        46,
        """
        CREATE TABLE IF NOT EXISTS mmaed_messages (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id       TEXT NOT NULL UNIQUE,
            session_id       TEXT NOT NULL,
            sender_agent_id  TEXT NOT NULL,
            recipient_agent_id TEXT,
            audience         TEXT NOT NULL DEFAULT 'team',
            message_type     TEXT NOT NULL DEFAULT 'task_update',
            associated_task  TEXT,
            content          TEXT NOT NULL DEFAULT '',
            evidence_refs    TEXT,
            priority         INTEGER NOT NULL DEFAULT 5,
            timestamp        TEXT NOT NULL DEFAULT (datetime('now')),
            correlation_id   TEXT,
            status           TEXT NOT NULL DEFAULT 'submitted',
            metadata         TEXT,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        47,
        """
        CREATE TABLE IF NOT EXISTS mmaed_decisions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_id       TEXT NOT NULL UNIQUE,
            session_id        TEXT NOT NULL,
            subject           TEXT NOT NULL,
            proposal          TEXT NOT NULL,
            evidence          TEXT,
            alternatives      TEXT,
            risks             TEXT,
            affected_tasks    TEXT,
            contributing_agents TEXT,
            decision_authority TEXT NOT NULL DEFAULT 'orchestrator',
            status            TEXT NOT NULL DEFAULT 'proposed',
            timestamp         TEXT NOT NULL DEFAULT (datetime('now')),
            resolved_by       TEXT,
            resolved_at       TEXT,
            resolution_notes  TEXT,
            superseded_by     TEXT,
            metadata          TEXT,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        48,
        """
        CREATE TABLE IF NOT EXISTS mmaed_contributions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            contribution_id   TEXT NOT NULL UNIQUE,
            session_id        TEXT NOT NULL,
            agent_id          TEXT NOT NULL,
            task_id           TEXT,
            objective_id      TEXT,
            description       TEXT NOT NULL DEFAULT '',
            artifacts         TEXT,
            findings          TEXT,
            accepted_decisions TEXT,
            verification_status TEXT NOT NULL DEFAULT 'pending',
            integration_status TEXT NOT NULL DEFAULT 'pending',
            rework_count      INTEGER NOT NULL DEFAULT 0,
            created_at        TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        49,
        """
        CREATE TABLE IF NOT EXISTS mmaed_coordination_signals (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id         TEXT NOT NULL UNIQUE,
            session_id        TEXT NOT NULL,
            signal_type       TEXT NOT NULL,
            target_agent      TEXT,
            target_task       TEXT,
            description       TEXT NOT NULL DEFAULT '',
            rationale         TEXT NOT NULL DEFAULT '',
            priority          INTEGER NOT NULL DEFAULT 5,
            requires_orchestrator_action INTEGER NOT NULL DEFAULT 1,
            created_at        TEXT NOT NULL DEFAULT (datetime('now')),
            acknowledged      INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        50,
        """
        CREATE TABLE IF NOT EXISTS mmaed_handoffs (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            handoff_id           TEXT NOT NULL UNIQUE,
            session_id           TEXT NOT NULL,
            failed_agent_id      TEXT NOT NULL,
            replacement_agent_id TEXT,
            tasks_transferred    TEXT,
            context_transferred  TEXT,
            verified_findings    TEXT,
            unverified_findings  TEXT,
            status               TEXT NOT NULL DEFAULT 'pending',
            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at         TEXT,
            notes                TEXT,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
    (
        51,
        """
        CREATE TABLE IF NOT EXISTS mmaed_session_events (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id       TEXT NOT NULL UNIQUE,
            session_id     TEXT NOT NULL,
            event_type     TEXT NOT NULL,
            agent_id       TEXT,
            task_id        TEXT,
            correlation_id TEXT,
            timestamp      TEXT NOT NULL DEFAULT (datetime('now')),
            metadata       TEXT,
            FOREIGN KEY (session_id) REFERENCES mmaed_sessions(session_id)
        );
        """,
    ),
]


class MMStore:
    """SQLite persistence store for M-Ma'ed entities."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def migrate(self) -> None:
        """Apply M-Ma'ed migrations (v42+) to the database."""
        conn = self.db.connect()
        row = conn.execute("PRAGMA user_version").fetchone()
        current_version = row[0] if row else 0

        for version, sql in MM_MIGRATIONS:
            if current_version < version:
                conn.execute(sql)
                conn.execute(f"PRAGMA user_version = {version}")
                current_version = version

    # ------------------------------------------------------------------
    # Session persistence
    # ------------------------------------------------------------------

    def save_session(self, session_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_sessions
               (session_id, objective_id, specification_id, workflow_id,
                project_id, team_composition_ref, status, shared_context_ref,
                progress_summary, blockers, decisions, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_data["session_id"],
                session_data["objective_id"],
                session_data.get("specification_id"),
                session_data.get("workflow_id"),
                session_data.get("project_id"),
                session_data.get("team_composition_ref"),
                session_data.get("status", "forming"),
                session_data.get("shared_context_ref"),
                _json(session_data.get("progress_summary")),
                _json(session_data.get("blockers", [])),
                _json(session_data.get("decisions", [])),
                session_data.get("created_at", _now()),
                session_data.get("updated_at", _now()),
            ),
        )

    def get_session(self, session_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM mmaed_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_sessions(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_sessions ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Context persistence
    # ------------------------------------------------------------------

    def save_context_entry(
        self,
        session_id: str,
        entry_key: str,
        entry_value: Any,
        access_level: str,
        contributing_agent: Optional[str] = None,
        associated_task: Optional[str] = None,
        source_artifact: Optional[str] = None,
        source_evidence: Optional[str] = None,
        confidence: float = 1.0,
        verification_status: str = "proposed",
    ) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_context_entries
               (session_id, entry_key, entry_value, access_level,
                contributing_agent, associated_task, source_artifact,
                source_evidence, confidence, verification_status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id, entry_key, _json(entry_value), access_level,
                contributing_agent, associated_task, source_artifact,
                source_evidence, confidence, verification_status, _now(),
            ),
        )

    def get_context_entries(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_context_entries WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Message persistence
    # ------------------------------------------------------------------

    def save_message(self, message_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO mmaed_messages
               (message_id, session_id, sender_agent_id, recipient_agent_id,
                audience, message_type, associated_task, content, evidence_refs,
                priority, timestamp, correlation_id, status, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                message_data["message_id"],
                message_data["session_id"],
                message_data["sender_agent_id"],
                message_data.get("recipient_agent_id"),
                message_data.get("audience", "team"),
                message_data.get("message_type", "task_update"),
                message_data.get("associated_task"),
                message_data.get("content", ""),
                _json(message_data.get("evidence_references", [])),
                message_data.get("priority", 5),
                message_data.get("timestamp", _now()),
                message_data.get("correlation_id"),
                message_data.get("status", "submitted"),
                _json(message_data.get("metadata", {})),
            ),
        )

    def get_messages(self, session_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_messages WHERE session_id = ? ORDER BY timestamp DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Decision persistence
    # ------------------------------------------------------------------

    def save_decision(self, decision_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_decisions
               (decision_id, session_id, subject, proposal, evidence,
                alternatives, risks, affected_tasks, contributing_agents,
                decision_authority, status, timestamp, resolved_by,
                resolved_at, resolution_notes, superseded_by, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                decision_data["decision_id"],
                decision_data["session_id"],
                decision_data["subject"],
                decision_data["proposal"],
                _json(decision_data.get("supporting_evidence", [])),
                _json(decision_data.get("alternatives", [])),
                _json(decision_data.get("risks", [])),
                _json(decision_data.get("affected_tasks", [])),
                _json(decision_data.get("contributing_agents", [])),
                decision_data.get("decision_authority", "orchestrator"),
                decision_data.get("status", "proposed"),
                decision_data.get("timestamp", _now()),
                decision_data.get("resolved_by"),
                decision_data.get("resolved_at"),
                decision_data.get("resolution_notes"),
                decision_data.get("superseded_by"),
                _json(decision_data.get("metadata", {})),
            ),
        )

    def get_decisions(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_decisions WHERE session_id = ? ORDER BY timestamp",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Contribution persistence
    # ------------------------------------------------------------------

    def save_contribution(self, contribution_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_contributions
               (contribution_id, session_id, agent_id, task_id, objective_id,
                description, artifacts, findings, accepted_decisions,
                verification_status, integration_status, rework_count,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                contribution_data["contribution_id"],
                contribution_data["session_id"],
                contribution_data["agent_id"],
                contribution_data.get("task_id"),
                contribution_data.get("objective_id"),
                contribution_data.get("description", ""),
                _json(contribution_data.get("artifacts", [])),
                _json(contribution_data.get("findings", [])),
                _json(contribution_data.get("accepted_decisions", [])),
                contribution_data.get("verification_status", "pending"),
                contribution_data.get("integration_status", "pending"),
                contribution_data.get("rework_count", 0),
                contribution_data.get("created_at", _now()),
                contribution_data.get("updated_at", _now()),
            ),
        )

    def get_contributions(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_contributions WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Coordination signal persistence
    # ------------------------------------------------------------------

    def save_coordination_signal(self, signal_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_coordination_signals
               (signal_id, session_id, signal_type, target_agent, target_task,
                description, rationale, priority,
                requires_orchestrator_action, created_at, acknowledged)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                signal_data["signal_id"],
                signal_data["session_id"],
                signal_data["signal_type"],
                signal_data.get("target_agent"),
                signal_data.get("target_task"),
                signal_data.get("description", ""),
                signal_data.get("rationale", ""),
                signal_data.get("priority", 5),
                1 if signal_data.get("requires_orchestrator_action", True) else 0,
                signal_data.get("created_at", _now()),
                1 if signal_data.get("acknowledged", False) else 0,
            ),
        )

    def get_coordination_signals(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_coordination_signals WHERE session_id = ? ORDER BY created_at DESC",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Handoff persistence
    # ------------------------------------------------------------------

    def save_handoff(self, handoff_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO mmaed_handoffs
               (handoff_id, session_id, failed_agent_id, replacement_agent_id,
                tasks_transferred, context_transferred, verified_findings,
                unverified_findings, status, created_at, completed_at, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                handoff_data["handoff_id"],
                handoff_data["session_id"],
                handoff_data["failed_agent_id"],
                handoff_data.get("replacement_agent_id"),
                _json(handoff_data.get("tasks_transferred", [])),
                _json(handoff_data.get("context_transferred", [])),
                _json(handoff_data.get("verified_findings_transferred", [])),
                _json(handoff_data.get("unverified_findings_noted", [])),
                handoff_data.get("status", "pending"),
                handoff_data.get("created_at", _now()),
                handoff_data.get("completed_at"),
                handoff_data.get("notes"),
            ),
        )

    def get_handoffs(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_handoffs WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Session events
    # ------------------------------------------------------------------

    def save_session_event(self, event_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO mmaed_session_events
               (event_id, session_id, event_type, agent_id, task_id,
                correlation_id, timestamp, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_data["event_id"],
                event_data["session_id"],
                event_data["event_type"],
                event_data.get("agent_id"),
                event_data.get("task_id"),
                event_data.get("correlation_id"),
                event_data.get("timestamp", _now()),
                _json(event_data.get("metadata", {})),
            ),
        )

    def get_session_events(self, session_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM mmaed_session_events WHERE session_id = ? ORDER BY timestamp",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]
