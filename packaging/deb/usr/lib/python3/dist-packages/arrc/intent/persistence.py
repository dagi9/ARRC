"""SQLite persistence store for the Intent Engineering System (IES).

IES reuses the existing ARRC SQLite database (schema v31 after ACTIS) and
applies additive, versioned migrations (v32+) for IES-specific tables. No
existing tables are modified or dropped; existing ARRC data is preserved.

Durable IES data:
- Engineering specifications and revisions
- Specification lifecycle state and approval status
- Clarification sessions and answers
- Requirement, constraint, assumption, unknown, risk records

Redis is not introduced here; IES durable state lives in SQLite.

Specifications and their content (objectives, requirements) may contain
user-provided text but never secrets or credentials.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database

from arrc.intent.specification import (
    ApprovalStatus,
    EngineeringSpecification,
)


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
# Schema migrations (additive, v32+)
# ---------------------------------------------------------------------------

IES_MIGRATIONS = [
    (32, """
        CREATE TABLE IF NOT EXISTS intents_specifications (
            specification_id   TEXT PRIMARY KEY,
            original_objective TEXT NOT NULL,
            normalized_objective TEXT NOT NULL,
            project_id         TEXT,
            objective_category TEXT DEFAULT 'other',
            requested_outcome  TEXT DEFAULT '',
            acceptance_criteria TEXT,
            expected_deliverables TEXT,
            dependencies       TEXT,
            scope_boundaries   TEXT,
            confidence         REAL DEFAULT 0.5,
            provenance         TEXT DEFAULT 'intent_engine',
            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
            version            INTEGER DEFAULT 1,
            approval_status    TEXT DEFAULT 'draft',
            clarification_questions TEXT,
            answers_received   TEXT,
            superseded_by      TEXT,
            supersedes         TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_intents_specs_project
            ON intents_specifications(project_id);
        CREATE INDEX IF NOT EXISTS idx_intents_specs_status
            ON intents_specifications(approval_status);
        CREATE INDEX IF NOT EXISTS idx_intents_specs_category
            ON intents_specifications(objective_category);
    """),
    (33, """
        CREATE TABLE IF NOT EXISTS intents_requirements (
            requirement_id   TEXT PRIMARY KEY,
            specification_id TEXT NOT NULL,
            description      TEXT NOT NULL,
            category         TEXT DEFAULT 'functional',
            source           TEXT DEFAULT 'inferred',
            acceptance_criterion TEXT,
            confidence       REAL DEFAULT 0.5,
            provenance       TEXT DEFAULT 'intent_engine',
            FOREIGN KEY (specification_id) REFERENCES intents_specifications(specification_id)
        );
        CREATE INDEX IF NOT EXISTS intents_reqs_spec
            ON intents_requirements(specification_id);
    """),
    (34, """
        CREATE TABLE IF NOT EXISTS intents_clarifications (
            session_id       TEXT PRIMARY KEY,
            specification_id TEXT NOT NULL,
            rounds_used      INTEGER DEFAULT 0,
            completed        INTEGER DEFAULT 0,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (specification_id) REFERENCES intents_specifications(specification_id)
        );
        CREATE INDEX IF NOT EXISTS intents_clar_spec
            ON intents_clarifications(specification_id);
    """),
    (35, """
        CREATE TABLE IF NOT EXISTS intents_clarification_needs (
            need_id          TEXT PRIMARY KEY,
            session_id       TEXT NOT NULL,
            category         TEXT DEFAULT 'investigate_before_asking',
            question         TEXT NOT NULL,
            why_it_matters   TEXT,
            related_requirement TEXT,
            related_deliverable TEXT,
            can_be_deferred  INTEGER DEFAULT 1,
            answered         INTEGER DEFAULT 0,
            answer           TEXT,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (session_id) REFERENCES intents_clarifications(session_id)
        );
    """),
]


IES_SCHEMA_VERSION = 35


class IntentStore:
    """Durable persistence for IES, layered on the existing ARRC database."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._apply_migrations()

    # ------------------------------------------------------------------
    # Migrations
    # ------------------------------------------------------------------

    def _apply_migrations(self) -> None:
        conn = self.db.connect()
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
            current = int(row[0]) if row else 0
        except Exception:
            current = 0

        for version, sql in IES_MIGRATIONS:
            if current >= version:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in self._split_sql(sql):
                    stmt = stmt.strip()
                    if stmt:
                        conn.execute(stmt)
                conn.execute(f"PRAGMA user_version = {version}")
                conn.commit()
                current = version
            except Exception:
                conn.rollback()
                raise

    @staticmethod
    def _split_sql(sql: str) -> list[str]:
        parts: list[str] = []
        buf: list[str] = []
        for line in sql.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            buf.append(line)
            if stripped.rstrip().endswith(";"):
                parts.append("\n".join(buf))
                buf = []
        if buf:
            parts.append("\n".join(buf))
        return parts

    # ------------------------------------------------------------------
    # Specifications
    # ------------------------------------------------------------------

    def upsert_specification(self, spec: EngineeringSpecification) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO intents_specifications
            (specification_id, original_objective, normalized_objective,
             project_id, objective_category, requested_outcome,
             acceptance_criteria, expected_deliverables, dependencies,
             scope_boundaries, confidence, provenance, created_at, updated_at,
             version, approval_status, clarification_questions,
             answers_received, superseded_by, supersedes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(specification_id) DO UPDATE SET
                original_objective=excluded.original_objective,
                normalized_objective=excluded.normalized_objective,
                project_id=excluded.project_id,
                objective_category=excluded.objective_category,
                requested_outcome=excluded.requested_outcome,
                acceptance_criteria=excluded.acceptance_criteria,
                expected_deliverables=excluded.expected_deliverables,
                dependencies=excluded.dependencies,
                scope_boundaries=excluded.scope_boundaries,
                confidence=excluded.confidence,
                provenance=excluded.provenance,
                updated_at=excluded.updated_at,
                version=excluded.version,
                approval_status=excluded.approval_status,
                clarification_questions=excluded.clarification_questions,
                answers_received=excluded.answers_received,
                superseded_by=excluded.superseded_by,
                supersedes=excluded.supersedes
            """,
            (
                spec.specification_id,
                spec.original_objective,
                spec.normalized_objective,
                str(spec.project_id) if spec.project_id else None,
                spec.objective_category.value,
                spec.requested_outcome,
                _json(spec.acceptance_criteria),
                _json(spec.expected_deliverables),
                _json(spec.dependencies),
                _json(spec.scope_boundaries),
                spec.confidence,
                spec.provenance,
                spec.created_at,
                spec.updated_at,
                spec.version,
                spec.approval_status.value,
                _json(spec.clarification_questions),
                _json(spec.answers_received),
                spec.superseded_by,
                spec.supersedes,
            ),
        )
        conn.commit()

    def get_specification(self, specification_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM intents_specifications WHERE specification_id = ?",
            (specification_id,),
        ).fetchone()
        return self._row_to_dict(row) if row else None

    def list_specifications(
        self,
        status: Optional[str] = None,
        project_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        sql = "SELECT * FROM intents_specifications"
        params: list[Any] = []
        conditions = []
        if status:
            conditions.append("approval_status = ?")
            params.append(status)
        if project_id:
            conditions.append("project_id = ?")
            params.append(project_id)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row) -> dict[str, Any]:
        return {
            "specification_id": row[0],
            "original_objective": row[1],
            "normalized_objective": row[2],
            "project_id": row[3],
            "objective_category": row[4],
            "requested_outcome": row[5],
            "acceptance_criteria": _parse_json(row[6]),
            "expected_deliverables": _parse_json(row[7]),
            "dependencies": _parse_json(row[8]),
            "scope_boundaries": _parse_json(row[9]),
            "confidence": row[10],
            "provenance": row[11],
            "created_at": row[12],
            "updated_at": row[13],
            "version": row[14],
            "approval_status": row[15],
            "clarification_questions": _parse_json(row[16]),
            "answers_received": _parse_json(row[17]),
            "superseded_by": row[18],
            "supersedes": row[19],
        }

    # ------------------------------------------------------------------
    # Clarification sessions
    # ------------------------------------------------------------------

    def upsert_clarification_session(
        self,
        session_id: str,
        specification_id: str,
        rounds_used: int = 0,
        completed: bool = False,
    ) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO intents_clarifications
            (session_id, specification_id, rounds_used, completed,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                rounds_used=excluded.rounds_used,
                completed=excluded.completed,
                updated_at=excluded.updated_at
            """,
            (session_id, specification_id, rounds_used, int(completed),
             _now(), _now()),
        )
        conn.commit()

    def get_clarification_session(
        self, session_id: str
    ) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM intents_clarifications WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "session_id": row[0],
            "specification_id": row[1],
            "rounds_used": row[2],
            "completed": bool(row[3]),
            "created_at": row[4],
            "updated_at": row[5],
        }
