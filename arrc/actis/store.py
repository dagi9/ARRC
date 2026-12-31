"""SQLite persistence store for ACTIS.

ACTIS reuses the existing ARRC SQLite database (schema v26 after PIS) and
applies additive, versioned migrations (v27+) for ACTIS-specific tables. No
existing tables are modified or dropped; existing ARRC data is preserved.

Durable ACTIS data:
- Capability definitions and versions
- Tool definitions and metadata
- Capability/tool mappings
- Agent capability profiles
- Compatibility evaluations
- Validation/registration history

Executable handlers are NOT serialized — they are resolved through trusted
application registration only.

Redis is not introduced here; ACTIS durable state lives in SQLite.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Optional

from arrc.persistence.database import Database

from arrc.actis.registry import (
    CapabilityDefinition,
    CapabilityLifecycle,
    ToolDefinition,
    ToolRiskLevel,
    ToolSideEffect,
)
from arrc.actis.compatibility import CompatibilityResult, CompatibilityStatus
from arrc.actis.profiles import (
    AgentCapabilityProfile,
    AssignedCapability,
    ProfileAvailability,
)


def _now() -> str:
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
# Schema migrations (additive, v27+)
# ---------------------------------------------------------------------------

ACTIS_MIGRATIONS = [
    (27, """
        CREATE TABLE IF NOT EXISTS actis_capabilities (
            capability_id          TEXT PRIMARY KEY,
            name                   TEXT NOT NULL,
            description            TEXT,
            category               TEXT,
            version                TEXT NOT NULL DEFAULT '1.0.0',
            input_contract         TEXT,
            output_contract        TEXT,
            required_tools         TEXT,
            required_permissions   TEXT,
            required_resources     TEXT,
            supported_languages    TEXT,
            supported_project_types TEXT,
            depends_on_capabilities TEXT,
            model_requirements     TEXT,
            execution_characteristics TEXT,
            risk_classification    TEXT DEFAULT 'medium',
            availability_status    TEXT DEFAULT 'registered',
            validation_status      TEXT DEFAULT 'pending',
            metadata               TEXT,
            created_at             TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at             TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_actis_capabilities_category
            ON actis_capabilities(category);
        CREATE INDEX IF NOT EXISTS idx_actis_capabilities_status
            ON actis_capabilities(availability_status);
    """),
    (28, """
        CREATE TABLE IF NOT EXISTS actis_tools (
            tool_id             TEXT PRIMARY KEY,
            name                TEXT NOT NULL,
            description         TEXT,
            version             TEXT NOT NULL DEFAULT '1.0.0',
            input_schema        TEXT,
            output_schema       TEXT,
            execution_handler   TEXT,
            required_permissions TEXT,
            resource_requirements TEXT,
            timeout_seconds     REAL DEFAULT 30.0,
            risk_level          TEXT DEFAULT 'medium',
            idempotent          INTEGER DEFAULT 0,
            has_side_effects    TEXT DEFAULT 'read_only',
            availability        TEXT DEFAULT 'available',
            ownership           TEXT DEFAULT 'actis',
            metadata            TEXT,
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_actis_tools_name ON actis_tools(name);
        CREATE INDEX IF NOT EXISTS idx_actis_tools_availability
            ON actis_tools(availability);
    """),
    (29, """
        CREATE TABLE IF NOT EXISTS actis_agent_profiles (
            agent_id            TEXT PRIMARY KEY,
            role_profile        TEXT NOT NULL,
            profile_version     INTEGER DEFAULT 1,
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            last_validated      TEXT,
            availability        TEXT DEFAULT 'active',
            resource_constraints TEXT
        );
    """),
    (30, """
        CREATE TABLE IF NOT EXISTS actis_profile_capabilities (
            agent_id            TEXT NOT NULL,
            capability_id       TEXT NOT NULL,
            capability_name     TEXT NOT NULL,
            assigned_at         TEXT NOT NULL DEFAULT (datetime('now')),
            validated           INTEGER DEFAULT 0,
            compatibility_status TEXT,
            conditions          TEXT,
            PRIMARY KEY (agent_id, capability_id),
            FOREIGN KEY (agent_id) REFERENCES actis_agent_profiles(agent_id)
        );
        CREATE INDEX IF NOT EXISTS idx_actis_profile_caps_agent
            ON actis_profile_capabilities(agent_id);
    """),
    (31, """
        CREATE TABLE IF NOT EXISTS actis_compatibility_evals (
            eval_id             TEXT PRIMARY KEY,
            agent_id            TEXT NOT NULL,
            agent_role          TEXT NOT NULL,
            capability_id       TEXT NOT NULL,
            capability_name     TEXT NOT NULL,
            status              TEXT NOT NULL,
            score               REAL DEFAULT 0.0,
            missing_tools       TEXT,
            missing_permissions TEXT,
            model_gaps          TEXT,
            notes               TEXT,
            evaluated_at        TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (capability_id) REFERENCES actis_capabilities(capability_id)
        );
        CREATE INDEX IF NOT EXISTS idx_actis_compat_agent
            ON actis_compatibility_evals(agent_id);
    """),
]


ACTIS_SCHEMA_VERSION = 31


class ACTISStore:
    """Durable persistence for ACTIS, layered on the existing ARRC database."""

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

        for version, sql in ACTIS_MIGRATIONS:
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
    # Capabilities
    # ------------------------------------------------------------------

    def upsert_capability(self, definition: CapabilityDefinition) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO actis_capabilities
            (capability_id, name, description, category, version,
             input_contract, output_contract, required_tools,
             required_permissions, required_resources, supported_languages,
             supported_project_types, depends_on_capabilities,
             model_requirements, execution_characteristics,
             risk_classification, availability_status, validation_status,
             metadata, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(capability_id) DO UPDATE SET
                name=excluded.name, description=excluded.description,
                category=excluded.category, version=excluded.version,
                input_contract=excluded.input_contract,
                output_contract=excluded.output_contract,
                required_tools=excluded.required_tools,
                required_permissions=excluded.required_permissions,
                required_resources=excluded.required_resources,
                supported_languages=excluded.supported_languages,
                supported_project_types=excluded.supported_project_types,
                depends_on_capabilities=excluded.depends_on_capabilities,
                model_requirements=excluded.model_requirements,
                execution_characteristics=excluded.execution_characteristics,
                risk_classification=excluded.risk_classification,
                availability_status=excluded.availability_status,
                validation_status=excluded.validation_status,
                metadata=excluded.metadata,
                updated_at=excluded.updated_at
            """,
            (
                definition.capability_id,
                definition.name,
                definition.description,
                definition.category,
                definition.version,
                _json(definition.input_contract),
                _json(definition.output_contract),
                _json(definition.required_tools),
                _json(definition.required_permissions),
                _json(definition.required_resources),
                _json(definition.supported_languages),
                _json(definition.supported_project_types),
                _json(definition.depends_on_capabilities),
                _json(definition.model_requirements),
                _json(definition.execution_characteristics),
                definition.risk_classification,
                definition.availability_status.value,
                definition.validation_status,
                _json(definition.metadata),
                _now(),
                _now(),
            ),
        )
        conn.commit()

    def get_capability(self, capability_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM actis_capabilities WHERE capability_id = ?",
            (capability_id,),
        ).fetchone()
        return self._row_to_capability_dict(row) if row else None

    def list_capabilities(
        self, status: Optional[str] = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        if status:
            rows = conn.execute(
                "SELECT * FROM actis_capabilities WHERE availability_status = ? "
                "ORDER BY name LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM actis_capabilities ORDER BY name LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_capability_dict(r) for r in rows]

    @staticmethod
    def _row_to_capability_dict(row) -> dict[str, Any]:
        return {
            "capability_id": row[0],
            "name": row[1],
            "description": row[2],
            "category": row[3],
            "version": row[4],
            "input_contract": _parse_json(row[5]),
            "output_contract": _parse_json(row[6]),
            "required_tools": _parse_json(row[7]),
            "required_permissions": _parse_json(row[8]),
            "required_resources": _parse_json(row[9]),
            "supported_languages": _parse_json(row[10]),
            "supported_project_types": _parse_json(row[11]),
            "depends_on_capabilities": _parse_json(row[12]),
            "model_requirements": _parse_json(row[13]),
            "execution_characteristics": _parse_json(row[14]),
            "risk_classification": row[15],
            "availability_status": row[16],
            "validation_status": row[17],
            "metadata": _parse_json(row[18]),
            "created_at": row[19],
            "updated_at": row[20],
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    def upsert_tool(self, definition: ToolDefinition) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO actis_tools
            (tool_id, name, description, version, input_schema, output_schema,
             execution_handler, required_permissions, resource_requirements,
             timeout_seconds, risk_level, idempotent, has_side_effects,
             availability, ownership, metadata, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tool_id) DO UPDATE SET
                name=excluded.name, description=excluded.description,
                version=excluded.version, input_schema=excluded.input_schema,
                output_schema=excluded.output_schema,
                execution_handler=excluded.execution_handler,
                required_permissions=excluded.required_permissions,
                resource_requirements=excluded.resource_requirements,
                timeout_seconds=excluded.timeout_seconds,
                risk_level=excluded.risk_level,
                idempotent=excluded.idempotent,
                has_side_effects=excluded.has_side_effects,
                availability=excluded.availability,
                ownership=excluded.ownership,
                metadata=excluded.metadata,
                updated_at=excluded.updated_at
            """,
            (
                definition.tool_id,
                definition.name,
                definition.description,
                definition.version,
                _json(definition.input_schema),
                _json(definition.output_schema),
                definition.execution_handler,
                _json(definition.required_permissions),
                _json(definition.resource_requirements),
                definition.timeout_seconds,
                definition.risk_level.value,
                1 if definition.idempotent else 0,
                definition.has_side_effects.value,
                definition.availability,
                definition.ownership,
                _json(definition.metadata),
                _now(),
                _now(),
            ),
        )
        conn.commit()

    def get_tool(self, tool_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM actis_tools WHERE tool_id = ?", (tool_id,)
        ).fetchone()
        if not row:
            return None
        return {
            "tool_id": row[0],
            "name": row[1],
            "description": row[2],
            "version": row[3],
            "input_schema": _parse_json(row[4]),
            "output_schema": _parse_json(row[5]),
            "execution_handler": row[6],
            "required_permissions": _parse_json(row[7]),
            "resource_requirements": _parse_json(row[8]),
            "timeout_seconds": row[9],
            "risk_level": row[10],
            "idempotent": bool(row[11]),
            "has_side_effects": row[12],
            "availability": row[13],
            "ownership": row[14],
            "metadata": _parse_json(row[15]),
            "created_at": row[16],
            "updated_at": row[17],
        }

    # ------------------------------------------------------------------
    # Agent profiles
    # ------------------------------------------------------------------

    def upsert_profile(self, profile: AgentCapabilityProfile) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO actis_agent_profiles
            (agent_id, role_profile, profile_version, created_at,
             last_validated, availability, resource_constraints)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                role_profile=excluded.role_profile,
                profile_version=excluded.profile_version,
                last_validated=excluded.last_validated,
                availability=excluded.availability,
                resource_constraints=excluded.resource_constraints
            """,
            (
                profile.agent_id,
                profile.role_profile,
                profile.profile_version,
                profile.created_at,
                profile.last_validated,
                profile.availability.value,
                _json(profile.resource_constraints),
            ),
        )
        # Upsert assigned capabilities.
        for cap_id, ac in profile.assigned_capabilities.items():
            conn.execute(
                """
                INSERT INTO actis_profile_capabilities
                (agent_id, capability_id, capability_name, assigned_at,
                 validated, compatibility_status, conditions)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id, capability_id) DO UPDATE SET
                    capability_name=excluded.capability_name,
                    assigned_at=excluded.assigned_at,
                    validated=excluded.validated,
                    compatibility_status=excluded.compatibility_status,
                    conditions=excluded.conditions
                """,
                (
                    profile.agent_id,
                    cap_id,
                    ac.capability_name,
                    ac.assigned_at,
                    1 if ac.validated else 0,
                    ac.compatibility_status,
                    _json(ac.conditions),
                ),
            )
        conn.commit()

    def get_profile(self, agent_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM actis_agent_profiles WHERE agent_id = ?",
            (agent_id,),
        ).fetchone()
        if not row:
            return None
        caps = conn.execute(
            "SELECT capability_id, capability_name, assigned_at, validated, "
            "compatibility_status, conditions FROM actis_profile_capabilities "
            "WHERE agent_id = ?",
            (agent_id,),
        ).fetchall()
        return {
            "agent_id": row[0],
            "role_profile": row[1],
            "profile_version": row[2],
            "created_at": row[3],
            "last_validated": row[4],
            "availability": row[5],
            "resource_constraints": _parse_json(row[6]),
            "assigned_capabilities": [
                {
                    "capability_id": c[0],
                    "capability_name": c[1],
                    "assigned_at": c[2],
                    "validated": bool(c[3]),
                    "compatibility_status": c[4],
                    "conditions": _parse_json(c[5]),
                }
                for c in caps
            ],
        }

    # ------------------------------------------------------------------
    # Compatibility evaluations
    # ------------------------------------------------------------------

    def record_compatibility_eval(self, result: CompatibilityResult) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO actis_compatibility_evals
            (eval_id, agent_id, agent_role, capability_id, capability_name,
             status, score, missing_tools, missing_permissions,
             model_gaps, notes, evaluated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_eval_id(),
                result.agent_id,
                result.agent_role,
                result.capability_id,
                result.capability_name,
                result.status.value,
                result.score,
                _json(result.missing_tools),
                _json(result.missing_permissions),
                _json(result.model_gaps),
                _json(result.notes),
                _now(),
            ),
        )
        conn.commit()

    def get_compatibility_evals(
        self, agent_id: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        rows = conn.execute(
            "SELECT * FROM actis_compatibility_evals WHERE agent_id = ? "
            "ORDER BY evaluated_at DESC LIMIT ?",
            (agent_id, limit),
        ).fetchall()
        return [
            {
                "eval_id": r[0],
                "agent_id": r[1],
                "agent_role": r[2],
                "capability_id": r[3],
                "capability_name": r[4],
                "status": r[5],
                "score": r[6],
                "missing_tools": _parse_json(r[7]),
                "missing_permissions": _parse_json(r[8]),
                "model_gaps": _parse_json(r[9]),
                "notes": _parse_json(r[10]),
                "evaluated_at": r[11],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------


def _new_eval_id() -> str:
    import hashlib
    from datetime import datetime, timezone

    return "eval-" + hashlib.sha256(
        datetime.now(timezone.utc).isoformat().encode()
    ).hexdigest()[:12]
