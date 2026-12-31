"""SQLite persistence store for the Agent Configuration System (ACS).

ACS reuses the existing ARRC SQLite database (schema v40 after AWE) and
applies additive, versioned migrations (v41+) for ACS-specific tables. No
existing tables are modified or dropped; existing ARRC data is preserved.

Durable ACS data:
- Agent configurations and versions
- Agent templates and role profiles
- Configuration snapshots (immutable)
- Agent lifecycle records
- Team compositions
- Agent evaluation results
- Configuration recommendations

Redis is not introduced here; ACS durable state lives in SQLite.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database

from arrc.acs.config_model import AgentConfiguration
from arrc.acs.snapshots import AgentConfigurationSnapshot
from arrc.acs.evaluation import AgentEvaluation
from arrc.acs.lifecycle import AgentLifecycleRecord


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
# Schema migrations (additive, v41+)
# ---------------------------------------------------------------------------

ACS_MIGRATIONS = [
    (41, """
        CREATE TABLE IF NOT EXISTS acs_configurations (
            configuration_id   TEXT PRIMARY KEY,
            agent_id           TEXT,
            display_name       TEXT,
            description        TEXT,
            specialization     TEXT,
            version            TEXT NOT NULL DEFAULT '1.0.0',
            originating_template TEXT,
            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
            role               TEXT NOT NULL DEFAULT 'builder',
            role_profile       TEXT,
            role_responsibilities TEXT,
            model_config       TEXT,
            required_capabilities TEXT,
            optional_capabilities TEXT,
            assigned_tools     TEXT,
            context_config     TEXT,
            collaboration_config TEXT,
            autonomy_config    TEXT,
            resource_config    TEXT,
            validation_status  TEXT DEFAULT 'pending',
            validation_errors  TEXT,
            lifecycle_state    TEXT DEFAULT 'proposed',
            metadata           TEXT,
            tags               TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_configs_agent ON acs_configurations(agent_id);
        CREATE INDEX IF NOT EXISTS acs_configs_lifecycle ON acs_configurations(lifecycle_state);
    """),
    (42, """
        CREATE TABLE IF NOT EXISTS acs_templates (
            template_id   TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            description   TEXT,
            intended_role TEXT NOT NULL,
            version       TEXT NOT NULL DEFAULT '1.0.0',
            category      TEXT DEFAULT 'general',
            model_preferences TEXT,
            required_capabilities TEXT,
            suggested_tools TEXT,
            context_strategy TEXT,
            collaboration_mode TEXT DEFAULT 'independent',
            autonomy_level  TEXT DEFAULT 'supervised',
            resource_profile TEXT,
            validation_rules TEXT,
            lifecycle       TEXT DEFAULT 'draft',
            created_at      TEXT NOT NULL DEFAULT (datetime('now')),
            approved_at     TEXT,
            approved_by     TEXT,
            metadata        TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_templates_role ON acs_templates(intended_role);
        CREATE INDEX IF NOT EXISTS acs_templates_lifecycle ON acs_templates(lifecycle);
    """),
    (43, """
        CREATE TABLE IF NOT EXISTS acs_role_profiles (
            profile_id   TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            description  TEXT,
            responsibilities TEXT,
            domain       TEXT DEFAULT 'general',
            required_capabilities TEXT,
            suggested_tools TEXT,
            autonomy_level TEXT DEFAULT 'supervised',
            resource_class TEXT DEFAULT 'standard',
            version      TEXT NOT NULL DEFAULT '1.0.0',
            status       TEXT DEFAULT 'proposed',
            created_at   TEXT NOT NULL DEFAULT (datetime('now')),
            approved_at  TEXT,
            approved_by  TEXT,
            metadata     TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_profiles_domain ON acs_role_profiles(domain);
        CREATE INDEX IF NOT EXISTS acs_profiles_status ON acs_role_profiles(status);
    """),
    (44, """
        CREATE TABLE IF NOT EXISTS acs_snapshots (
            snapshot_id          TEXT PRIMARY KEY,
            configuration_id   TEXT NOT NULL,
            resolved_configuration TEXT,
            resolved_at        TEXT NOT NULL DEFAULT (datetime('now')),
            source_hierarchy   TEXT,
            workflow_id        TEXT,
            task_id            TEXT,
            orchestrator_id    TEXT,
            FOREIGN KEY (configuration_id) REFERENCES acs_configurations(configuration_id)
        );
        CREATE INDEX IF NOT EXISTS acs_snapshots_config ON acs_snapshots(configuration_id);
        CREATE INDEX IF NOT EXISTS acs_snapshots_workflow ON acs_snapshots(workflow_id);
    """),
    (45, """
        CREATE TABLE IF NOT EXISTS acs_agent_lifecycles (
            agent_id           TEXT PRIMARY KEY,
            configuration_id   TEXT NOT NULL,
            snapshot_id        TEXT NOT NULL,
            state              TEXT NOT NULL DEFAULT 'created',
            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
            started_at         TEXT,
            finished_at        TEXT,
            task_id            TEXT,
            orchestrator_id    TEXT,
            error_message      TEXT,
            exit_code          INTEGER,
            metadata           TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_lifecycle_agent ON acs_agent_lifecycles(agent_id);
        CREATE INDEX IF NOT EXISTS acs_lifecycle_state ON acs_agent_lifecycles(state);
    """),
    (46, """
        CREATE TABLE IF NOT EXISTS acs_evaluations (
            evaluation_id    TEXT PRIMARY KEY,
            agent_id         TEXT NOT NULL,
            configuration_id TEXT NOT NULL,
            outcome          TEXT NOT NULL,
            score            REAL DEFAULT 0.0,
            confidence       REAL DEFAULT 0.0,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            based_on_executions INTEGER DEFAULT 0,
            signals          TEXT,
            strengths        TEXT,
            weaknesses       TEXT,
            recommendations  TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_evals_agent ON acs_evaluations(agent_id);
        CREATE INDEX IF NOT EXISTS acs_evals_config ON acs_evaluations(configuration_id);
    """),
    (47, """
        CREATE TABLE IF NOT EXISTS acs_team_compositions (
            team_id              TEXT PRIMARY KEY,
            workflow_id          TEXT NOT NULL,
            specification_id     TEXT NOT NULL,
            agents               TEXT,
            total_agents         INTEGER DEFAULT 0,
            worker_agents        INTEGER DEFAULT 0,
            composition_strategy TEXT DEFAULT 'minimal',
            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
            reasoning            TEXT
        );
        CREATE INDEX IF NOT EXISTS acs_teams_workflow ON acs_team_compositions(workflow_id);
    """),
]


ACS_SCHEMA_VERSION = 47


class ACSStore:
    """Durable persistence for ACS, layered on the existing ARRC database."""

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

        for version, sql in ACS_MIGRATIONS:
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
    # Configurations
    # ------------------------------------------------------------------

    def upsert_configuration(self, config: Any) -> None:
        """Upsert an AgentConfiguration."""
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO acs_configurations
            (configuration_id, agent_id, display_name, description, specialization,
             version, originating_template, created_at, role, role_profile,
             role_responsibilities, model_config, required_capabilities,
             optional_capabilities, assigned_tools, context_config,
             collaboration_config, autonomy_config, resource_config,
             validation_status, validation_errors, lifecycle_state, metadata, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(configuration_id) DO UPDATE SET
                agent_id=excluded.agent_id,
                display_name=excluded.display_name,
                description=excluded.description,
                specialization=excluded.specialization,
                version=excluded.version,
                originating_template=excluded.originating_template,
                updated_at=excluded.created_at,
                role=excluded.role,
                role_profile=excluded.role_profile,
                role_responsibilities=excluded.role_responsibilities,
                model_config=excluded.model_config,
                required_capabilities=excluded.required_capabilities,
                optional_capabilities=excluded.optional_capabilities,
                assigned_tools=excluded.assigned_tools,
                context_config=excluded.context_config,
                collaboration_config=excluded.collaboration_config,
                autonomy_config=excluded.autonomy_config,
                resource_config=excluded.resource_config,
                validation_status=excluded.validation_status,
                validation_errors=excluded.validation_errors,
                lifecycle_state=excluded.lifecycle_state,
                metadata=excluded.metadata,
                tags=excluded.tags
            """,
            (
                config.configuration_id,
                config.agent_id,
                config.display_name,
                config.description,
                config.specialization,
                config.version,
                config.originating_template,
                config.created_at,
                config.role,
                config.role_profile,
                _json(config.role_responsibilities),
                _json(config.model.to_dict() if hasattr(config.model, "to_dict") else config.model),
                _json([c.to_dict() if hasattr(c, "to_dict") else c for c in config.required_capabilities]),
                _json([c.to_dict() if hasattr(c, "to_dict") else c for c in config.optional_capabilities]),
                _json([t.to_dict() if hasattr(t, "to_dict") else t for t in config.assigned_tools]),
                _json(config.context.to_dict() if hasattr(config.context, "to_dict") else config.context),
                _json(config.collaboration.to_dict() if hasattr(config.collaboration, "to_dict") else config.collaboration),
                _json(config.autonomy.to_dict() if hasattr(config.autonomy, "to_dict") else config.autonomy),
                _json(config.resources.to_dict() if hasattr(config.resources, "to_dict") else config.resources),
                config.validation_status,
                _json(config.validation_errors),
                config.lifecycle_state.value,
                _json(config.metadata),
                _json(config.tags),
            ),
        )
        conn.commit()

    def get_configuration(self, configuration_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM acs_configurations WHERE configuration_id = ?",
            (configuration_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "configuration_id": row[0],
            "agent_id": row[1],
            "display_name": row[2],
            "description": row[3],
            "specialization": row[4],
            "version": row[5],
            "originating_template": row[6],
            "created_at": row[7],
            "role": row[8],
            "role_profile": row[9],
            "role_responsibilities": _parse_json(row[10]),
            "model": _parse_json(row[11]),
            "required_capabilities": _parse_json(row[12]),
            "optional_capabilities": _parse_json(row[13]),
            "assigned_tools": _parse_json(row[14]),
            "context": _parse_json(row[15]),
            "collaboration": _parse_json(row[16]),
            "autonomy": _parse_json(row[17]),
            "resources": _parse_json(row[18]),
            "validation_status": row[19],
            "validation_errors": _parse_json(row[20]),
            "lifecycle_state": row[21],
            "metadata": _parse_json(row[22]),
            "tags": _parse_json(row[23]),
        }

    def list_configurations(
        self,
        lifecycle_state: Optional[str] = None,
        agent_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        sql = "SELECT * FROM acs_configurations"
        params: list[Any] = []
        conditions = []
        if lifecycle_state:
            conditions.append("lifecycle_state = ?")
            params.append(lifecycle_state)
        if agent_id:
            conditions.append("agent_id = ?")
            params.append(agent_id)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_config_dict(r) for r in rows]

    @staticmethod
    def _row_to_config_dict(row) -> dict[str, Any]:
        return {
            "configuration_id": row[0],
            "agent_id": row[1],
            "display_name": row[2],
            "description": row[3],
            "specialization": row[4],
            "version": row[5],
            "originating_template": row[6],
            "created_at": row[7],
            "role": row[8],
            "role_profile": row[9],
            "role_responsibilities": _parse_json(row[10]),
            "model": _parse_json(row[11]),
            "required_capabilities": _parse_json(row[12]),
            "optional_capabilities": _parse_json(row[13]),
            "assigned_tools": _parse_json(row[14]),
            "context": _parse_json(row[15]),
            "collaboration": _parse_json(row[16]),
            "autonomy": _parse_json(row[17]),
            "resources": _parse_json(row[18]),
            "validation_status": row[19],
            "validation_errors": _parse_json(row[20]),
            "lifecycle_state": row[21],
            "metadata": _parse_json(row[22]),
            "tags": _parse_json(row[23]),
        }

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    def upsert_snapshot(self, snapshot: Any) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO acs_snapshots
            (snapshot_id, configuration_id, resolved_configuration,
             resolved_at, source_hierarchy, workflow_id, task_id, orchestrator_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(snapshot_id) DO UPDATE SET
                configuration_id=excluded.configuration_id,
                resolved_configuration=excluded.resolved_configuration,
                resolved_at=excluded.resolved_at,
                source_hierarchy=excluded.source_hierarchy,
                workflow_id=excluded.workflow_id,
                task_id=excluded.task_id,
                orchestrator_id=excluded.orchestrator_id
            """,
            (
                snapshot.snapshot_id,
                snapshot.configuration_id,
                _json(
                    snapshot.resolved_configuration.to_dict()
                    if hasattr(snapshot.resolved_configuration, "to_dict")
                    else snapshot.resolved_configuration
                ),
                snapshot.resolved_at,
                _json(snapshot.source_hierarchy),
                snapshot.workflow_id,
                snapshot.task_id,
                snapshot.orchestrator_id,
            ),
        )
        conn.commit()

    def get_snapshot(self, snapshot_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM acs_snapshots WHERE snapshot_id = ?",
            (snapshot_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "snapshot_id": row[0],
            "configuration_id": row[1],
            "resolved_configuration": _parse_json(row[2]),
            "resolved_at": row[3],
            "source_hierarchy": _parse_json(row[4]),
            "workflow_id": row[5],
            "task_id": row[6],
            "orchestrator_id": row[7],
        }

    # ------------------------------------------------------------------
    # Agent Lifecycles
    # ------------------------------------------------------------------

    def upsert_lifecycle(self, record: Any) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO acs_agent_lifecycles
            (agent_id, configuration_id, snapshot_id, state, created_at,
             updated_at, started_at, finished_at, task_id, orchestrator_id,
             error_message, exit_code, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                configuration_id=excluded.configuration_id,
                snapshot_id=excluded.snapshot_id,
                state=excluded.state,
                updated_at=excluded.updated_at,
                started_at=excluded.started_at,
                finished_at=excluded.finished_at,
                task_id=excluded.task_id,
                orchestrator_id=excluded.orchestrator_id,
                error_message=excluded.error_message,
                exit_code=excluded.exit_code,
                metadata=excluded.metadata
            """,
            (
                record.agent_id,
                record.configuration_id,
                record.snapshot_id,
                record.state.value,
                record.created_at,
                record.updated_at,
                record.started_at,
                record.finished_at,
                record.task_id,
                record.orchestrator_id,
                record.error_message,
                record.exit_code,
                _json(record.metadata),
            ),
        )
        conn.commit()

    def get_lifecycle(self, agent_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM acs_agent_lifecycles WHERE agent_id = ?",
            (agent_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "agent_id": row[0],
            "configuration_id": row[1],
            "snapshot_id": row[2],
            "state": row[3],
            "created_at": row[4],
            "updated_at": row[5],
            "started_at": row[6],
            "finished_at": row[7],
            "task_id": row[8],
            "orchestrator_id": row[9],
            "error_message": row[10],
            "exit_code": row[11],
            "metadata": _parse_json(row[12]),
        }

    # ------------------------------------------------------------------
    # Evaluations
    # ------------------------------------------------------------------

    def upsert_evaluation(self, evaluation: Any) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO acs_evaluations
            (evaluation_id, agent_id, configuration_id, outcome, score,
             confidence, created_at, based_on_executions, signals,
             strengths, weaknesses, recommendations)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(evaluation_id) DO UPDATE SET
                outcome=excluded.outcome,
                score=excluded.score,
                confidence=excluded.confidence,
                created_at=excluded.created_at,
                based_on_executions=excluded.based_on_executions,
                signals=excluded.signals,
                strengths=excluded.strengths,
                weaknesses=excluded.weaknesses,
                recommendations=excluded.recommendations
            """,
            (
                evaluation.evaluation_id,
                evaluation.agent_id,
                evaluation.configuration_id,
                evaluation.outcome.value,
                evaluation.score,
                evaluation.confidence,
                evaluation.created_at,
                evaluation.based_on_executions,
                _json([s.to_dict() if hasattr(s, "to_dict") else s for s in evaluation.signals]),
                _json(evaluation.strengths),
                _json(evaluation.weaknesses),
                _json(evaluation.recommendations),
            ),
        )
        conn.commit()

    def get_evaluation(self, evaluation_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM acs_evaluations WHERE evaluation_id = ?",
            (evaluation_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "evaluation_id": row[0],
            "agent_id": row[1],
            "configuration_id": row[2],
            "outcome": row[3],
            "score": row[4],
            "confidence": row[5],
            "created_at": row[6],
            "based_on_executions": row[7],
            "signals": _parse_json(row[8]),
            "strengths": _parse_json(row[9]),
            "weaknesses": _parse_json(row[10]),
            "recommendations": _parse_json(row[11]),
        }

    def list_evaluations(
        self,
        agent_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        sql = "SELECT * FROM acs_evaluations"
        params: list[Any] = []
        if agent_id:
            sql += " WHERE agent_id = ?"
            params.append(agent_id)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            {
                "evaluation_id": r[0],
                "agent_id": r[1],
                "configuration_id": r[2],
                "outcome": r[3],
                "score": r[4],
                "confidence": r[5],
                "created_at": r[6],
                "based_on_executions": r[7],
                "signals": _parse_json(r[8]),
                "strengths": _parse_json(r[9]),
                "weaknesses": _parse_json(r[10]),
                "recommendations": _parse_json(r[11]),
            }
            for r in rows
        ]