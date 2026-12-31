"""SQLite persistence store for the Adaptive Workflow Engine (AWE).

AWE reuses the existing ARRC SQLite database (schema v35 after IES) and
applies additive, versioned migrations (v36+) for AWE-specific tables. No
existing tables are modified or dropped; existing ARRC data is preserved.

Durable AWE data:
- Workflow graphs and revisions
- Workflow classifications
- Workflow pattern versions
- Adaptation history

Redis is not introduced here; AWE durable state lives in SQLite.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database

from arrc.awe.classification import WorkClassification
from arrc.awe.graph import WorkflowGraph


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
# Schema migrations (additive, v36+)
# ---------------------------------------------------------------------------

AWE_MIGRATIONS = [
    (36, """
        CREATE TABLE IF NOT EXISTS awe_workflows (
            workflow_id          TEXT PRIMARY KEY,
            version              INTEGER DEFAULT 1,
            objective_id         TEXT NOT NULL,
            specification_id     TEXT,
            classification_id    TEXT,
            pattern_id           TEXT,
            status               TEXT DEFAULT 'draft',
            risk_classification  TEXT DEFAULT 'medium',
            estimated_resource_demand TEXT DEFAULT 'medium',
            expected_artifacts   TEXT,
            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at           TEXT NOT NULL DEFAULT (datetime('now')),
            provenance           TEXT DEFAULT 'awe_planner'
        );
        CREATE INDEX IF NOT EXISTS idx_awe_workflows_objective
            ON awe_workflows(objective_id);
        CREATE INDEX IF NOT EXISTS idx_awe_workflows_status
            ON awe_workflows(status);
        CREATE INDEX IF NOT EXISTS idx_awe_workflows_spec
            ON awe_workflows(specification_id);
    """),
    (37, """
        CREATE TABLE IF NOT EXISTS awe_workflow_nodes (
            node_id          TEXT PRIMARY KEY,
            workflow_id      TEXT NOT NULL,
            node_type        TEXT NOT NULL,
            title            TEXT NOT NULL,
            description      TEXT DEFAULT '',
            status           TEXT DEFAULT 'pending',
            assigned_agent_id TEXT,
            timeout_seconds  REAL DEFAULT 300.0,
            max_retries      INTEGER DEFAULT 3,
            verification_required INTEGER DEFAULT 0,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at     TEXT,
            FOREIGN KEY (workflow_id) REFERENCES awe_workflows(workflow_id)
        );
        CREATE INDEX IF NOT EXISTS idx_awe_nodes_workflow
            ON awe_workflow_nodes(workflow_id);
        CREATE INDEX IF NOT EXISTS idx_awe_nodes_status
            ON awe_workflow_nodes(status);
    """),
    (38, """
        CREATE TABLE IF NOT EXISTS awe_workflow_node_deps (
            node_id       TEXT NOT NULL,
            dependency_id TEXT NOT NULL,
            PRIMARY KEY (node_id, dependency_id),
            FOREIGN KEY (node_id) REFERENCES awe_workflow_nodes(node_id)
        );
    """),
    (39, """
        CREATE TABLE IF NOT EXISTS awe_classifications (
            classification_id TEXT PRIMARY KEY,
            objective_id      TEXT NOT NULL,
            specification_id  TEXT NOT NULL,
            project_id        TEXT,
            category          TEXT DEFAULT 'other',
            complexity        TEXT DEFAULT 'moderate',
            scope             TEXT DEFAULT 'medium',
            uncertainty       TEXT DEFAULT 'moderate',
            technical_risk    TEXT DEFAULT 'medium',
            security_sensitivity TEXT DEFAULT 'low',
            verification_requirement TEXT DEFAULT 'standard',
            estimated_resource_demand TEXT DEFAULT 'medium',
            confidence        REAL DEFAULT 0.5,
            classification_method TEXT DEFAULT 'deterministic',
            created_at        TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (specification_id) REFERENCES intents_specifications(specification_id)
        );
        CREATE INDEX IF NOT EXISTS idx_awe_classifications_spec
            ON awe_classifications(specification_id);
    """),
    (40, """
        CREATE TABLE IF NOT EXISTS awe_adaptations (
            record_id         TEXT PRIMARY KEY,
            workflow_id       TEXT NOT NULL,
            reason            TEXT NOT NULL,
            trigger           TEXT NOT NULL,
            affected_nodes    TEXT,
            previous_transitions TEXT,
            new_transitions   TEXT,
            timestamp         TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (workflow_id) REFERENCES awe_workflows(workflow_id)
        );
        CREATE INDEX IF NOT EXISTS idx_awe_adaptations_workflow
            ON awe_adaptations(workflow_id);
    """),
]


AWE_SCHEMA_VERSION = 40


class AWEStore:
    """Durable persistence for AWE, layered on the existing ARRC database."""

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

        for version, sql in AWE_MIGRATIONS:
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
    # Workflows
    # ------------------------------------------------------------------

    def upsert_workflow(self, graph: WorkflowGraph) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO awe_workflows
            (workflow_id, version, objective_id, specification_id,
             classification_id, pattern_id, status, risk_classification,
             estimated_resource_demand, expected_artifacts, created_at,
             updated_at, provenance)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(workflow_id) DO UPDATE SET
                version=excluded.version,
                status=excluded.status,
                risk_classification=excluded.risk_classification,
                estimated_resource_demand=excluded.estimated_resource_demand,
                expected_artifacts=excluded.expected_artifacts,
                updated_at=excluded.updated_at,
                provenance=excluded.provenance
            """,
            (
                graph.workflow_id,
                graph.version,
                graph.objective_id,
                graph.specification_id,
                graph.classification_id,
                graph.pattern_id,
                graph.status.value,
                graph.risk_classification,
                graph.estimated_resource_demand,
                _json(graph.expected_artifacts),
                graph.created_at,
                graph.updated_at,
                graph.provenance,
            ),
        )
        conn.commit()

    def get_workflow(self, workflow_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM awe_workflows WHERE workflow_id = ?",
            (workflow_id,),
        ).fetchone()
        return self._row_to_dict(row) if row else None

    def list_workflows(
        self,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        sql = "SELECT * FROM awe_workflows"
        params: list[Any] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row) -> dict[str, Any]:
        return {
            "workflow_id": row[0],
            "version": row[1],
            "objective_id": row[2],
            "specification_id": row[3],
            "classification_id": row[4],
            "pattern_id": row[5],
            "status": row[6],
            "risk_classification": row[7],
            "estimated_resource_demand": row[8],
            "expected_artifacts": _parse_json(row[9]),
            "created_at": row[10],
            "updated_at": row[11],
            "provenance": row[12],
        }

    # ------------------------------------------------------------------
    # Classifications
    # ------------------------------------------------------------------

    def upsert_classification(self, classification: WorkClassification) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO awe_classifications
            (classification_id, objective_id, specification_id, project_id,
             category, complexity, scope, uncertainty, technical_risk,
             security_sensitivity, dependency_density, project_familiarity,
             expected_parallelism, verification_requirement,
             estimated_resource_demand, classification_method, confidence,
             reasoning, evidences, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(classification_id) DO UPDATE SET
                category=excluded.category,
                complexity=excluded.complexity,
                scope=excluded.scope,
                uncertainty=excluded.uncertainty,
                technical_risk=excluded.technical_risk,
                security_sensitivity=excluded.security_sensitivity,
                dependency_density=excluded.dependency_density,
                project_familiarity=excluded.project_familiarity,
                expected_parallelism=excluded.expected_parallelism,
                verification_requirement=excluded.verification_requirement,
                estimated_resource_demand=excluded.estimated_resource_demand,
                classification_method=excluded.classification_method,
                confidence=excluded.confidence,
                reasoning=excluded.reasoning,
                evidences=excluded.evidences,
                created_at=excluded.created_at
            """,
            (
                classification.classification_id,
                classification.objective_id,
                classification.specification_id,
                classification.project_id,
                classification.category.value,
                classification.complexity.value,
                classification.scope.value,
                classification.uncertainty.value,
                classification.technical_risk,
                classification.security_sensitivity,
                classification.dependency_density,
                classification.project_familiarity,
                classification.expected_parallelism,
                classification.verification_requirement.value,
                classification.estimated_resource_demand,
                classification.classification_method,
                classification.confidence,
                _json(classification.reasoning),
                _json(classification.evidences),
                classification.created_at,
            ),
        )
        conn.commit()

    def get_classification(self, classification_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM awe_classifications WHERE classification_id = ?",
            (classification_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "classification_id": row[0],
            "objective_id": row[1],
            "specification_id": row[2],
            "project_id": row[3],
            "category": row[4],
            "complexity": row[5],
            "scope": row[6],
            "uncertainty": row[7],
            "technical_risk": row[8],
            "security_sensitivity": row[9],
            "dependency_density": row[10],
            "project_familiarity": row[11],
            "expected_parallelism": row[12],
            "verification_requirement": row[13],
            "estimated_resource_demand": row[14],
            "classification_method": row[15],
            "confidence": row[16],
            "reasoning": _parse_json(row[17]),
            "evidences": _parse_json(row[18]),
            "created_at": row[19],
        }

    # ------------------------------------------------------------------
    # Adaptations
    # ------------------------------------------------------------------

    def insert_adaptation(
        self,
        record_id: str,
        workflow_id: str,
        reason: str,
        trigger: str,
        affected_nodes: list[str],
        previous_transitions: dict[str, str],
        new_transitions: dict[str, str],
        timestamp: str,
    ) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO awe_adaptations
            (record_id, workflow_id, reason, trigger, affected_nodes,
             previous_transitions, new_transitions, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                workflow_id,
                reason,
                trigger,
                _json(affected_nodes),
                _json(previous_transitions),
                _json(new_transitions),
                timestamp,
            ),
        )
        conn.commit()

    def list_adaptations(
        self,
        workflow_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        rows = conn.execute(
            "SELECT * FROM awe_adaptations WHERE workflow_id = ? "
            "ORDER BY timestamp DESC LIMIT ?",
            (workflow_id, limit),
        ).fetchall()
        return [
            {
                "record_id": r[0],
                "workflow_id": r[1],
                "reason": r[2],
                "trigger": r[3],
                "affected_nodes": _parse_json(r[4]),
                "previous_transitions": _parse_json(r[5]),
                "new_transitions": _parse_json(r[6]),
                "timestamp": r[7],
            }
            for r in rows
        ]
