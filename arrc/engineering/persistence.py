"""Persistence and migration strategy for the NG1 architecture.

Establishes clear persistence ownership across the existing ARRC data
store (SQLite for durability) and coordination layer (Redis for ephemeral
state), without introducing a second database or a second event system.

Key principles:
- SQLite is the durable source of truth for project intelligence,
  configuration snapshots, workflow state, change-set metadata, verification
  records, durable execution evidence, decisions, and provenance.
- Redis is for ephemeral coordination: locks, leases, active execution
  coordination, short-lived shared state, and cache entries.
- Nothing is persisted in both systems unless a clear reason exists.
- Migrations are backward-compatible, versioned, transactional, additive,
  and data-preserving. No destructive migrations. Existing ARRC 2.2.0 data
  is preserved across upgrades.
- No production schema migrations are performed in this prompt; a foundational
  schema addition would require explicit justification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Persistence ownership
# ---------------------------------------------------------------------------


class PersistenceTier(str):
    """Storage tiers used by NG1."""

    SQLITE = "sqlite"   # durable source of truth
    REDIS = "redis"     # ephemeral coordination
    DISK = "disk"       # file contents (artifacts, workspace files)


# Map each category of NG1 data to its owning tier.
PERSISTENCE_OWNERSHIP: dict[str, PersistenceTier] = {
    # Durable project intelligence (PIS)
    "codebase_index": PersistenceTier.SQLITE,
    "project_intelligence_model": PersistenceTier.SQLITE,
    "architectural_decisions": PersistenceTier.SQLITE,
    "engineering_knowledge": PersistenceTier.SQLITE,
    # Agent configuration (ACS)
    "agent_configuration": PersistenceTier.SQLITE,
    "configuration_snapshot": PersistenceTier.SQLITE,
    # Workflow (AWE)
    "workflow_graph": PersistenceTier.SQLITE,
    # Workspace (EWIS)
    "workspace_metadata": PersistenceTier.SQLITE,
    "file_ownership": PersistenceTier.SQLITE,
    "change_set_metadata": PersistenceTier.SQLITE,
    # file contents live on disk
    "file_content": PersistenceTier.DISK,
    # Verification (CEFS)
    "verification_plan": PersistenceTier.SQLITE,
    "verification_run": PersistenceTier.SQLITE,
    "test_result": PersistenceTier.SQLITE,
    "build_result": PersistenceTier.SQLITE,
    "regression_finding": PersistenceTier.SQLITE,
    # Execution evidence (ELRS)
    "execution_session": PersistenceTier.SQLITE,
    "execution_event": PersistenceTier.SQLITE,
    "execution_checkpoint": PersistenceTier.SQLITE,
    "decision_record": PersistenceTier.SQLITE,
    # Ephemeral coordination (Redis)
    "locks_and_leases": PersistenceTier.REDIS,
    "active_execution_coordination": PersistenceTier.REDIS,
    "short_lived_shared_state": PersistenceTier.REDIS,
    "cache_entries": PersistenceTier.REDIS,
}


def tier_for(data_category: str) -> PersistenceTier:
    """Return the owning persistence tier for a data category."""
    return PERSISTENCE_OWNERSHIP.get(data_category, PersistenceTier.SQLITE)


# ---------------------------------------------------------------------------
# Migration principles
# ---------------------------------------------------------------------------


@dataclass
class MigrationPrinciple:
    """A single governing principle for schema migrations."""

    name: str
    description: str


MIGRATION_PRINCIPLES: list[MigrationPrinciple] = [
    MigrationPrinciple(
        "backward_compatibility",
        "Migrations must not break existing ARRC 2.2.0 data or code paths.",
    ),
    MigrationPrinciple(
        "explicit_schema_version",
        "Each migration carries an explicit schema version (PRAGMA user_version).",
    ),
    MigrationPrinciple(
        "safe_upgrade",
        "Upgrades must preserve existing user databases; no data loss.",
    ),
    MigrationPrinciple(
        "no_destructive_migration",
        "No DROP TABLE or column removal without explicit justification.",
    ),
    MigrationPrinciple(
        "transactional_migration",
        "Each migration runs in a transaction; failure rolls back cleanly.",
    ),
    MigrationPrinciple(
        "rollback_strategy",
        "Every migration documents a rollback or recovery procedure.",
    ),
]


# ---------------------------------------------------------------------------
# Migration planner (foundational, not executed in Prompt 1)
# ---------------------------------------------------------------------------


@dataclass
class PlannedMigration:
    """A planned (not yet applied) schema migration."""

    version: int
    description: str
    sql: str
    reversible_sql: Optional[str] = None  # None => no automated rollback
    data_preserving: bool = True
    justification: str = ""

    def __post_init__(self) -> None:
        if self.version <= 0:
            raise ValueError("migration version must be a positive integer")
        if not self.sql or not self.sql.strip():
            raise ValueError("migration sql must be non-empty")


@dataclass
class PersistencePlan:
    """The NG1 persistence plan: current state plus planned migrations.

    No migrations are applied in Prompt 1. This plan documents the
    ownership strategy and the migrations that would be required to add
    foundational NG1 tables (e.g. project_intelligence, configuration
    snapshots, workflow graphs, execution ledger).
    """

    current_schema_version: int = 21
    database_path: str = "arrc.db"
    redis_available: bool = True
    planned_migrations: list[PlannedMigration] = field(default_factory=list)

    def add_migration(self, migration: PlannedMigration) -> None:
        self.planned_migrations.append(migration)

    def migration_versions(self) -> list[int]:
        return [m.version for m in self.planned_migrations]

    def summary(self) -> dict[str, Any]:
        return {
            "current_schema_version": self.current_schema_version,
            "database_path": self.database_path,
            "redis_available": self.redis_available,
            "planned_migration_count": len(self.planned_migrations),
            "planned_versions": self.migration_versions(),
            "principles": [p.name for p in MIGRATION_PRINCIPLES],
        }


def default_persistence_plan() -> PersistencePlan:
    """Build the default NG1 persistence plan (no migrations applied)."""
    plan = PersistencePlan()
    # Documented foundational migrations (not applied in Prompt 1). These are
    # the schema additions NG1 subsystems would require; each is justified.
    plan.add_migration(
        PlannedMigration(
            version=22,
            description="Add project_intelligence table (PIS project model)",
            sql=(
                "CREATE TABLE IF NOT EXISTS project_intelligence ("
                "project_id TEXT PRIMARY KEY, "
                "model_json TEXT NOT NULL, "
                "provenance TEXT NOT NULL DEFAULT 'inferred', "
                "confidence REAL NOT NULL DEFAULT 0.0, "
                "freshness TEXT NOT NULL, "
                "created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL)"
            ),
            justification="PIS requires a durable project model (NG1 §4.3).",
        )
    )
    plan.add_migration(
        PlannedMigration(
            version=23,
            description="Add configuration_snapshots table (ACS immutable snapshots)",
            sql=(
                "CREATE TABLE IF NOT EXISTS configuration_snapshots ("
                "snapshot_id TEXT PRIMARY KEY, "
                "configuration_id TEXT NOT NULL, "
                "configuration_json TEXT NOT NULL, "
                "resolved_at TEXT NOT NULL, "
                "source_hierarchy TEXT, "
                "created_at TEXT NOT NULL)"
            ),
            justification="ACS requires immutable execution snapshots (NG1 §4.5).",
        )
    )
    plan.add_migration(
        PlannedMigration(
            version=24,
            description="Add workflow_graphs table (AWE workflow definitions)",
            sql=(
                "CREATE TABLE IF NOT EXISTS workflow_graphs ("
                "workflow_id TEXT PRIMARY KEY, "
                "objective_id TEXT NOT NULL, "
                "version INTEGER NOT NULL DEFAULT 1, "
                "graph_json TEXT NOT NULL, "
                "risk_classification TEXT, "
                "created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL)"
            ),
            justification="AWE requires durable workflow definitions (NG1 §4.2).",
        )
    )
    plan.add_migration(
        PlannedMigration(
            version=25,
            description="Add execution_ledger table (ELRS durable execution evidence)",
            sql=(
                "CREATE TABLE IF NOT EXISTS execution_ledger ("
                "event_id TEXT PRIMARY KEY, "
                "session_id TEXT NOT NULL, "
                "event_type TEXT NOT NULL, "
                "source_subsystem TEXT NOT NULL, "
                "timestamp TEXT NOT NULL, "
                "payload TEXT, "
                "provenance TEXT, "
                "replay_safe INTEGER NOT NULL DEFAULT 0)"
            ),
            justification="ELRS requires durable execution evidence (NG1 §4.9).",
        )
    )
    return plan


# ---------------------------------------------------------------------------
# Redis usage contract
# ---------------------------------------------------------------------------


@dataclass
class RedisUsageContract:
    """Contract for Redis usage in NG1 (ephemeral coordination only)."""

    use_for_locks: bool = True
    use_for_leases: bool = True
    use_for_active_coordination: bool = True
    use_for_cache: bool = True
    use_for_durable_state: bool = False  # never: SQLite owns durable state
    max_key_ttl_seconds: int = 3600  # bounded TTL to prevent unbounded growth

    def summary(self) -> dict[str, Any]:
        return {
            "locks": self.use_for_locks,
            "leases": self.use_for_leases,
            "active_coordination": self.use_for_active_coordination,
            "cache": self.use_for_cache,
            "durable_state": self.use_for_durable_state,
            "max_key_ttl_seconds": self.max_key_ttl_seconds,
        }
