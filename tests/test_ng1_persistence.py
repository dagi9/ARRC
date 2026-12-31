"""Tests for arrc.engineering.persistence — persistence and migration strategy."""

import pytest

from arrc.engineering.persistence import (
    PersistencePlan,
    PlannedMigration,
    default_persistence_plan,
    tier_for,
    PERSISTENCE_OWNERSHIP,
    MIGRATION_PRINCIPLES,
)
from arrc.engineering.persistence import PersistenceTier


def test_sqlite_owns_durable_data():
    assert tier_for("project_intelligence_model") == PersistenceTier.SQLITE
    assert tier_for("agent_configuration") == PersistenceTier.SQLITE
    assert tier_for("execution_event") == PersistenceTier.SQLITE
    assert tier_for("workflow_graph") == PersistenceTier.SQLITE


def test_redis_owns_ephemeral_coordination():
    assert tier_for("locks_and_leases") == PersistenceTier.REDIS
    assert tier_for("active_execution_coordination") == PersistenceTier.REDIS
    assert tier_for("cache_entries") == PersistenceTier.REDIS


def test_disk_owns_file_content():
    assert tier_for("file_content") == PersistenceTier.DISK


def test_default_plan_has_planned_migrations():
    plan = default_persistence_plan()
    assert plan.current_schema_version == 21
    versions = plan.migration_versions()
    assert 22 in versions
    assert 23 in versions
    assert 24 in versions
    assert 25 in versions


def test_planned_migration_validates_version():
    with pytest.raises(ValueError):
        PlannedMigration(
            version=0,
            description="x",
            sql="CREATE TABLE t (id TEXT)",
        )


def test_planned_migration_validates_sql():
    with pytest.raises(ValueError):
        PlannedMigration(version=1, description="x", sql="")


def test_plan_summary():
    plan = default_persistence_plan()
    summary = plan.summary()
    assert summary["current_schema_version"] == 21
    assert summary["planned_migration_count"] == 4
    assert "backward_compatibility" in summary["principles"]


def test_migration_principles_present():
    names = [p.name for p in MIGRATION_PRINCIPLES]
    assert "backward_compatibility" in names
    assert "no_destructive_migration" in names
    assert "transactional_migration" in names
    assert "no_data_loss" not in names  # use safe_upgrade instead
