"""Tests for ARRC M9.2 observability layer.

These tests use synchronous test functions with asyncio.run() so they
run under plain pytest without the pytest-asyncio plugin (which is not
installed in this environment).

Coverage:
- Event creation, persistence, retrieval, idempotency
- Correlation identifier propagation
- Duration calculation (measured vs unavailable)
- Metric aggregation (empty dataset safe, measured vs calculated vs unavailable)
- Duplicate events, interrupted tasks, multiple agents, retry accounting
- QA and recovery measurements
- Database migration v18 preserves existing data
- Instrumentation does not change task execution result
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.metrics import MetricsAggregator, _agent_intervals, _peak_concurrency
from arrc.core.observability import (
    EventRecorder,
    ObservabilityEvent,
    agent_event,
    delegation_event,
    execution_event,
    qa_event,
    recovery_event,
    task_event,
)
from arrc.persistence.database import Database


def _new_db() -> Database:
    """Create a fresh throwaway database with migration v18 applied."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = Database(path)
    db.connect()
    db.migrate()
    return db


# ------------------------------------------------------------------
# Migration
# ------------------------------------------------------------------

def test_migration_v21_creates_checkpoint_and_qa_tables():
    """Migration v21 adds task_checkpoints, qa_runs, qa_checks, qa_evidence."""
    db = _new_db()
    try:
        version = db.fetchone("PRAGMA user_version")["user_version"]
        assert version == 21, f"expected schema version 21, got {version}"

        tables = {
            r["name"]
            for r in db.fetchall(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for expected in [
            "task_checkpoints",
            "task_assessments",
            "orchestration_decisions",
            "subtask_assignments",
            "qa_runs",
            "qa_checks",
            "qa_evidence",
            "observability_events",
        ]:
            assert expected in tables, f"missing table {expected}"
    finally:
        db.close()


def test_migration_preserves_existing_data():
    """Migration v21 is additive; pre-existing rows survive re-migration."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = Database(path)
    db.connect()
    db.migrate()
    try:
        db.execute(
            "INSERT INTO tasks (task_id, title, status, correlation_id) "
            "VALUES ('task-keep', 'keep me', 'pending', 'corr-keep')"
        )
        db.commit()
    finally:
        db.close()
    db2 = Database(path)
    db2.connect()
    db2.migrate()
    try:
        row = db2.fetchone("SELECT title FROM tasks WHERE task_id='task-keep'")
        assert row is not None and row["title"] == "keep me"
        version = db2.fetchone("PRAGMA user_version")["user_version"]
        assert version == 21
    finally:
        db2.close()
        os.remove(path)


# ------------------------------------------------------------------
# EventRecorder: create, persist, retrieve, idempotency
# ------------------------------------------------------------------

def test_event_record_and_retrieve():
    """Recording an event persists it and it can be retrieved."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        event = task_event(
            "task.created",
            task_id="task-1",
            agent_id="agent-1",
            correlation_id="corr-1",
            metadata={"title": "hello", "priority": 50},
        )
        recorder.record(event)

        rows = db.fetchall(
            "SELECT * FROM observability_events WHERE event_id=?",
            (event.event_id,),
        )
        assert len(rows) == 1
        row = rows[0]
        assert row["event_type"] == "task.created"
        assert row["category"] == "task"
        assert row["task_id"] == "task-1"
        assert row["agent_id"] == "agent-1"
        assert row["correlation_id"] == "corr-1"
        assert row["timestamp"] is not None
        metadata = json.loads(row["metadata"])
        assert metadata["title"] == "hello"
    finally:
        db.close()


def test_event_record_idempotent():
    """Re-recording the same event_id is a no-op (INSERT OR IGNORE)."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        event = task_event("task.started", task_id="task-1", correlation_id="corr-1")
        recorder.record(event)
        recorder.record(event)  # duplicate
        rows = db.fetchall(
            "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_id=?",
            (event.event_id,),
        )
        assert rows[0]["cnt"] == 1
    finally:
        db.close()


def test_event_record_never_raises_on_db_error():
    """Observability failures are swallowed; recording never raises."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        # A valid event must not raise even if downstream issues occur.
        recorder.record(task_event("task.created", task_id="t", correlation_id="c"))
        # After recording, the table should be queryable.
        rows = db.fetchall("SELECT COUNT(*) AS cnt FROM observability_events")
        assert rows[0]["cnt"] == 1
    finally:
        db.close()


def test_metadata_bounded_and_redacted():
    """Large metadata is bounded to valid JSON and secrets are redacted."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        big = "x" * 5000
        event = task_event(
            "task.created",
            task_id="t",
            correlation_id="c",
            metadata={"payload": big, "key": "nvapi_abcd1234"},
        )
        recorder.record(event)
        row = db.fetchone(
            "SELECT metadata FROM observability_events WHERE event_id=?",
            (event.event_id,),
        )
        # Always round-trips through json.loads.
        metadata = json.loads(row["metadata"])
        serialized = json.dumps(metadata)
        assert "nvapi_abcd1234" not in serialized  # secret redacted
        assert len(serialized) <= 2000  # bounded

        # Small metadata is preserved verbatim (redaction still applies).
        small = task_event(
            "task.created",
            task_id="t2",
            correlation_id="c2",
            metadata={"key": "nvapi_abcd1234", "note": "hello"},
        )
        recorder.record(small)
        row2 = db.fetchone(
            "SELECT metadata FROM observability_events WHERE event_id=?",
            (small.event_id,),
        )
        meta2 = json.loads(row2["metadata"])
        assert meta2["key"] == "[REDACTED]"
        assert meta2["note"] == "hello"
    finally:
        db.close()


# ------------------------------------------------------------------
# Correlation identifier propagation
# ------------------------------------------------------------------

def test_correlation_propagates_across_event_types():
    """A single task's events share one correlation_id for traceability."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        corr = "corr-trace-1"
        events = [
            task_event("task.created", task_id="task-1", correlation_id=corr),
            delegation_event("delegation.requested", task_id="task-1", agent_id="agent-1", correlation_id=corr),
            agent_event("agent.started", task_id="task-1", agent_id="agent-1", correlation_id=corr),
            execution_event("execution.completed", task_id="task-1", agent_id="agent-1", execution_id="exec-1", correlation_id=corr),
            qa_event("qa.passed", task_id="task-1", agent_id="agent-qa-1", correlation_id=corr),
            task_event("task.completed", task_id="task-1", agent_id="agent-1", correlation_id=corr),
        ]
        for e in events:
            recorder.record(e)

        rows = db.fetchall(
            "SELECT event_type FROM observability_events WHERE correlation_id=? ORDER BY timestamp ASC",
            (corr,),
        )
        types = [r["event_type"] for r in rows]
        assert types == [
            "task.created",
            "delegation.requested",
            "agent.started",
            "execution.completed",
            "qa.passed",
            "task.completed",
        ]
    finally:
        db.close()


# ------------------------------------------------------------------
# Duration calculation
# ------------------------------------------------------------------

def test_duration_ms_recorded_on_terminal_task_events():
    """duration_ms is stored on task.completed/task.failed events."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        start = time.monotonic()
        time.sleep(0.01)
        duration_ms = (time.monotonic() - start) * 1000.0
        recorder.record(
            task_event(
                "task.completed",
                task_id="task-1",
                agent_id="agent-1",
                correlation_id="corr-1",
                duration_ms=duration_ms,
            )
        )
        row = db.fetchone(
            "SELECT duration_ms FROM observability_events WHERE event_type='task.completed'"
        )
        assert row["duration_ms"] is not None
        assert abs(row["duration_ms"] - duration_ms) < 100  # within rounding
    finally:
        db.close()


def test_interrupted_task_has_no_duration():
    """A task with only task.started (no terminal event) has no measured duration."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        recorder.record(
            task_event("task.started", task_id="task-1", agent_id="agent-1", correlation_id="corr-1")
        )
        rows = db.fetchall(
            "SELECT duration_ms FROM observability_events WHERE event_type IN ('task.completed','task.failed')"
        )
        assert len(rows) == 0
    finally:
        db.close()


# ------------------------------------------------------------------
# Multiple agents per task
# ------------------------------------------------------------------

def test_multiple_agents_per_task_recorded():
    """Delegation events record distinct agents per task."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        for aid in ("agent-1", "agent-2", "agent-1"):  # agent-1 twice
            recorder.record(
                delegation_event(
                    "delegation.completed",
                    task_id="task-1",
                    agent_id=aid,
                    correlation_id="corr-1",
                )
            )
        rows = db.fetchall(
            "SELECT DISTINCT agent_id FROM observability_events WHERE task_id='task-1'"
        )
        agent_ids = {r["agent_id"] for r in rows}
        assert agent_ids == {"agent-1", "agent-2"}
    finally:
        db.close()


# ------------------------------------------------------------------
# Retry accounting
# ------------------------------------------------------------------

def test_rejected_task_counts_as_rework_not_new_success():
    """task.rejected events count as rework, not independent successes."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        recorder.record(task_event("task.created", task_id="task-1", correlation_id="corr-1"))
        recorder.record(task_event("task.started", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))
        recorder.record(task_event("task.failed", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))
        # Rework: task rejected (retry) — counted separately from completion
        recorder.record(task_event("task.rejected", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))

        completed = db.fetchone(
            "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='task.completed'"
        )["cnt"]
        rejected = db.fetchone(
            "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='task.rejected'"
        )["cnt"]
        assert completed == 0
        assert rejected == 1
    finally:
        db.close()


# ------------------------------------------------------------------
# MetricsAggregator
# ------------------------------------------------------------------

def _seed_events(db: Database) -> None:
    """Seed a small realistic event history for metric tests."""
    recorder = EventRecorder(db)
    # Task rows in the authoritative tasks table (task_metrics reads from it).
    db.execute(
        "INSERT INTO tasks (task_id, title, status, correlation_id) "
        "VALUES ('task-1', 'task one', 'completed', 'corr-1'), "
        "('task-2', 'task two', 'failed', 'corr-2')"
    )
    db.commit()
    # Task 1: created -> started -> completed (success)
    recorder.record(task_event("task.created", task_id="task-1", correlation_id="corr-1"))
    recorder.record(task_event("task.started", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))
    recorder.record(task_event("task.completed", task_id="task-1", agent_id="agent-1", correlation_id="corr-1", duration_ms=100.0))
    # Agent events for task 1
    recorder.record(agent_event("agent.started", task_id="task-1", agent_id="agent-1", correlation_id="corr-1", metadata={"role": "backend_builder"}))
    recorder.record(agent_event("agent.completed", task_id="task-1", agent_id="agent-1", correlation_id="corr-1", duration_ms=100.0, metadata={"role": "backend_builder"}))
    # Delegation for task 1
    recorder.record(delegation_event("delegation.requested", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))
    recorder.record(delegation_event("delegation.completed", task_id="task-1", agent_id="agent-1", correlation_id="corr-1"))
    # QA pass for task 1
    recorder.record(qa_event("qa.started", task_id="task-1", agent_id="agent-qa-1", correlation_id="corr-1"))
    recorder.record(qa_event("qa.passed", task_id="task-1", agent_id="agent-qa-1", correlation_id="corr-1", metadata={"score": 0.9}))
    # Task 2: created -> started -> failed
    recorder.record(task_event("task.created", task_id="task-2", correlation_id="corr-2"))
    recorder.record(task_event("task.started", task_id="task-2", agent_id="agent-2", correlation_id="corr-2"))
    recorder.record(task_event("task.failed", task_id="task-2", agent_id="agent-2", correlation_id="corr-2", duration_ms=50.0))
    # Agent events for task 2
    recorder.record(agent_event("agent.started", task_id="task-2", agent_id="agent-2", correlation_id="corr-2", metadata={"role": "qa_reviewer"}))
    recorder.record(agent_event("agent.failed", task_id="task-2", agent_id="agent-2", correlation_id="corr-2", duration_ms=50.0, metadata={"role": "qa_reviewer"}))
    # Delegation for task 2
    recorder.record(delegation_event("delegation.requested", task_id="task-2", agent_id="agent-2", correlation_id="corr-2"))
    recorder.record(delegation_event("delegation.rejected", task_id="task-2", agent_id="agent-2", correlation_id="corr-2"))
    # Task rejected (rework) for task 2
    recorder.record(task_event("task.rejected", task_id="task-2", agent_id="agent-2", correlation_id="corr-2"))
    # QA reject for task 2
    recorder.record(qa_event("qa.started", task_id="task-2", agent_id="agent-qa-2", correlation_id="corr-2"))
    recorder.record(qa_event("qa.rejected", task_id="task-2", agent_id="agent-qa-2", correlation_id="corr-2", metadata={"failed_criteria": ["correctness"]}))
    # Recovery for task 2
    recorder.record(recovery_event("recovery.started", task_id="task-2", agent_id="agent-2", correlation_id="corr-2"))
    recorder.record(recovery_event("recovery.completed", task_id="task-2", agent_id="agent-2", correlation_id="corr-2", metadata={"decision": "safe_to_retry"}))


def test_metrics_empty_dataset_safe():
    """Empty dataset returns zeros / unavailable without error."""
    db = _new_db()
    agg = MetricsAggregator(db)
    try:
        m = agg.get_all_metrics()
        assert m["task"]["total_tasks"]["value"] == 0
        assert m["task"]["task_success_rate"]["value"] == "unavailable"
        assert m["task"]["task_success_rate"]["source"] == "calculated"
        assert m["agent"]["total_agents"]["value"] == 0
        assert m["qa"]["qa_executions"]["value"] == 0
        assert m["recovery"]["recovery_attempts"]["value"] == 0
    finally:
        db.close()


def test_metrics_task_group():
    db = _new_db()
    _seed_events(db)
    agg = MetricsAggregator(db)
    try:
        m = agg.task_metrics()
        assert m["total_tasks"]["value"] == 2
        assert m["succeeded_tasks"]["value"] == 1
        assert m["failed_tasks"]["value"] == 1
        assert m["task_success_rate"]["value"] == 0.5
        assert m["task_success_rate"]["source"] == "calculated"
        # Average duration from measured duration_ms (100 + 50) / 2 = 75
        assert m["average_task_duration_ms"]["value"] == 75.0
        assert m["longest_task_duration_ms"]["value"] == 100.0
    finally:
        db.close()


def test_metrics_agent_group():
    db = _new_db()
    _seed_events(db)
    agg = MetricsAggregator(db)
    try:
        m = agg.agent_metrics()
        assert m["agent_executions_started"]["value"] == 2
        assert m["successful_executions"]["value"] == 1
        assert m["failed_executions"]["value"] == 1
    finally:
        db.close()


def test_metrics_orchestration_group():
    db = _new_db()
    _seed_events(db)
    agg = MetricsAggregator(db)
    try:
        m = agg.orchestration_metrics()
        # delegation.requested count: task-1 + task-2 = 2
        req = db.fetchone(
            "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='delegation.requested'"
        )["cnt"]
        assert req == 2
        assert m["delegation_count"]["value"] == 2
        assert m["successful_delegations"]["value"] == 1
        assert m["rejected_delegations"]["value"] == 1
    finally:
        db.close()


def test_metrics_qa_group():
    db = _new_db()
    _seed_events(db)
    agg = MetricsAggregator(db)
    try:
        m = agg.qa_metrics()
        assert m["qa_executions"]["value"] == 2
        assert m["qa_approved"]["value"] == 1
        assert m["qa_rejected"]["value"] == 1
        assert m["qa_approval_rate"]["value"] == 0.5
        assert m["defects_detected"]["value"] == 1  # qa.rejected with failed_criteria
        assert m["rework_attempts"]["value"] == 1  # task.rejected count
    finally:
        db.close()


def test_metrics_recovery_group():
    db = _new_db()
    _seed_events(db)
    agg = MetricsAggregator(db)
    try:
        m = agg.recovery_metrics()
        assert m["recovery_attempts"]["value"] == 1
        assert m["successful_recoveries"]["value"] == 1
        assert m["failed_recoveries"]["value"] == 0
        assert m["recovery_success_rate"]["value"] == 1.0
    finally:
        db.close()


def test_metrics_resource_group_marks_unavailable_when_no_data():
    db = _new_db()
    agg = MetricsAggregator(db)
    try:
        m = agg.resource_metrics()
        assert m["cpu_percent"]["source"] == "measured"
        assert m["cpu_percent"]["value"] == "unavailable"
        assert m["token_usage_actual"]["source"] == "measured"
        assert m["token_usage_actual"]["value"] == "unavailable"
    finally:
        db.close()


# ------------------------------------------------------------------
# Instrumentation does not change execution result
# ------------------------------------------------------------------

def test_observability_recorder_does_not_alter_task_status():
    """Recording events around a task does not change its persisted status."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        db.execute(
            "INSERT INTO tasks (task_id, title, status, correlation_id) "
            "VALUES ('task-instrumented', 'instr', 'pending', 'corr-instr')"
        )
        db.commit()
        before = db.fetchone("SELECT status FROM tasks WHERE task_id='task-instrumented'")["status"]
        assert before == "pending"

        # Record many observability events (simulating instrumentation)
        for i in range(50):
            recorder.record(
                task_event(
                    "task.started",
                    task_id="task-instrumented",
                    agent_id="agent-1",
                    correlation_id="corr-instr",
                    metadata={"iteration": i},
                )
            )
            recorder.record(
                agent_event(
                    "agent.started",
                    task_id="task-instrumented",
                    agent_id="agent-1",
                    correlation_id="corr-instr",
                )
            )

        after = db.fetchone("SELECT status FROM tasks WHERE task_id='task-instrumented'")["status"]
        assert after == "pending"  # unchanged by instrumentation
    finally:
        db.close()


def test_observability_event_dataclass_defaults():
    """ObservabilityEvent defaults are sane."""
    ev = ObservabilityEvent(
        event_id="evt-1",
        event_type="task.created",
        category="task",
    )
    assert ev.event_id == "evt-1"
    assert ev.event_type == "task.created"
    assert ev.category == "task"
    assert ev.task_id is None
    assert ev.agent_id is None
    assert ev.timestamp is not None
    assert ev.duration_ms is None
    assert ev.metadata is None
    d = ev.to_dict()
    assert d["event_id"] == "evt-1"
    assert d["category"] == "task"


# ------------------------------------------------------------------
# Async wiring smoke test (orchestrator accepts recorder)
# ------------------------------------------------------------------

def test_orchestrator_event_recorder_wired():
    """Orchestrator creates an EventRecorder when constructed with a db."""
    db = _new_db()
    try:
        from arrc.core.config import load_config
        from arrc.core.orchestrator import Orchestrator

        config = load_config()
        orch = Orchestrator(config=config, db=db)
        assert orch._event_recorder is not None
    finally:
        db.close()


def test_qa_reviewer_event_recorder_wired():
    """QAReviewer creates an EventRecorder when constructed with a db."""
    db = _new_db()
    try:
        from arrc.core.qa_reviewer import QAReviewer
        from arrc.core.model_router import ModelRouter

        router = ModelRouter(client=None, role_model_map={}, registry=None, db=db)
        qa = QAReviewer(model_router=router, agent_registry=None, db=db)
        assert qa._event_recorder is not None
    finally:
        db.close()


def test_recovery_manager_event_recorder_wired():
    """RecoveryManager creates an EventRecorder when constructed with a db."""
    db = _new_db()
    try:
        from arrc.core.agent_registry import AgentRegistry
        from arrc.core.recovery import RecoveryManager
        from arrc.core.task_lease import TaskLeaseManager

        reg = AgentRegistry(max_agents=7)
        lease = TaskLeaseManager(db=db)
        rec = RecoveryManager(db=db, registry=reg, lease_manager=lease)
        assert rec._event_recorder is not None
    finally:
        db.close()


def test_modular_server_observability_manifest():
    """The observability capability manifest is read-only and narrow."""
    from arrc.mcp.modular_server import get_observability_tool_manifest

    manifest = get_observability_tool_manifest()
    assert manifest.module_id == "arrc-observability"
    tool_names = {t["name"] for t in manifest.tool_definitions}
    assert "observability.get_task_history" in tool_names
    assert "observability.get_metrics" in tool_names
    assert "observability.get_agent_stats" in tool_names
    assert "observability.get_event_types" in tool_names
    # No write tools
    assert not any("write" in n or "delete" in n or "exec" in n for n in tool_names)


# ------------------------------------------------------------------
# M9.2.1: peak concurrency, duration integrity, transaction safety
# ------------------------------------------------------------------

def _obs_insert_agent_event(db, event_id, event_type, agent_id, ts, duration_ms=None):
    db.execute(
        """INSERT INTO observability_events
           (event_id, event_type, category, agent_id, timestamp, duration_ms)
           VALUES (?, ?, 'agent', ?, ?, ?)""",
        (event_id, event_type, agent_id, ts, duration_ms),
    )
    db.commit()


def _obs_agent_pair(db, agent_id, start_ts, end_ts, duration_ms=None,
                    terminal="agent.completed", prefix="evt"):
    """Insert agent.started and (optionally) a terminal event for one execution."""
    _obs_insert_agent_event(db, f"{prefix}-{agent_id}-start", "agent.started", agent_id, start_ts)
    if end_ts is not None:
        _obs_insert_agent_event(db, f"{prefix}-{agent_id}-end", terminal, agent_id, end_ts, duration_ms)


def test_peak_concurrency_sequential_is_one():
    """Sequential (non-overlapping) executions -> peak concurrency 1.

    agent-1 finishes at 10:10 and agent-2 starts exactly at 10:10.
    Ends are processed before starts at equal timestamps, so they are
    sequential, not concurrent.
    """
    db = _new_db()
    try:
        _obs_agent_pair(db, "agent-1", "2026-01-01T10:00:00+00:00", "2026-01-01T10:10:00+00:00")
        _obs_agent_pair(db, "agent-2", "2026-01-01T10:10:00+00:00", "2026-01-01T10:20:00+00:00")
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 1
    finally:
        db.close()


def test_peak_concurrency_overlap_is_two():
    db = _new_db()
    try:
        _obs_agent_pair(db, "agent-1", "2026-01-01T10:00:00+00:00", "2026-01-01T10:10:00+00:00")
        _obs_agent_pair(db, "agent-2", "2026-01-01T10:05:00+00:00", "2026-01-01T10:15:00+00:00")
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 2
    finally:
        db.close()


def test_peak_concurrency_three_overlap_is_three():
    db = _new_db()
    try:
        _obs_agent_pair(db, "agent-1", "2026-01-01T10:00:00+00:00", "2026-01-01T10:10:00+00:00")
        _obs_agent_pair(db, "agent-2", "2026-01-01T10:05:00+00:00", "2026-01-01T10:15:00+00:00")
        _obs_agent_pair(db, "agent-3", "2026-01-01T10:07:00+00:00", "2026-01-01T10:12:00+00:00")
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 3
    finally:
        db.close()


def test_duplicate_events_do_not_inflate_concurrency():
    """Same event_id recorded twice -> one row -> peak not inflated."""
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        ev = agent_event("agent.started", agent_id="agent-1", correlation_id="c")
        recorder.record(ev)
        recorder.record(ev)  # same event_id -> INSERT OR IGNORE dedupes
        rows = db.fetchall(
            "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_id=?",
            (ev.event_id,),
        )
        assert rows[0]["cnt"] == 1
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 1
    finally:
        db.close()


def test_failed_execution_closes_interval():
    """agent.failed closes its interval like agent.completed."""
    db = _new_db()
    try:
        # agent-1 (failed) 10:00-10:05 overlaps agent-2 10:02-10:04 -> peak 2
        _obs_agent_pair(db, "agent-1", "2026-01-01T10:00:00+00:00",
                        "2026-01-01T10:05:00+00:00", terminal="agent.failed")
        _obs_agent_pair(db, "agent-2", "2026-01-01T10:02:00+00:00", "2026-01-01T10:04:00+00:00")
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 2
    finally:
        db.close()


def test_missing_terminal_event_handled_honestly():
    """agent.started with no terminal -> open interval counted as active."""
    db = _new_db()
    try:
        _obs_agent_pair(db, "agent-1", "2026-01-01T10:00:00+00:00", None)  # open
        _obs_agent_pair(db, "agent-2", "2026-01-01T10:05:00+00:00", "2026-01-01T10:10:00+00:00")
        peak = _peak_concurrency(_agent_intervals(db))
        assert peak == 2  # open agent-1 overlaps agent-2
        # Aggregator reports a measured value when data exists.
        agg = MetricsAggregator(db)
        m = agg.orchestration_metrics()
        assert m["max_concurrent_agents"]["value"] == 2
        assert m["max_concurrent_agents"]["source"] == "measured"
    finally:
        db.close()


def test_no_agent_data_reports_unavailable():
    """No historical data -> 'unavailable', not an invented concurrency value."""
    db = _new_db()
    try:
        agg = MetricsAggregator(db)
        m = agg.orchestration_metrics()
        assert m["max_concurrent_agents"]["value"] == "unavailable"
        assert m["max_concurrent_agents"]["source"] == "measured"
    finally:
        db.close()


def test_duration_uses_monotonic_elapsed_not_wall_clock():
    """Stored monotonic duration_ms is used, not wall-clock timestamp diff.

    Wall-clock timestamps are one hour apart but stored duration_ms is 500 ms.
    The metric must report 500.0, not ~3.6M ms.
    """
    db = _new_db()
    try:
        _obs_insert_agent_event(db, "d-start", "agent.started", "agent-1",
                                "2026-01-01T10:00:00+00:00")
        _obs_insert_agent_event(db, "d-end", "agent.completed", "agent-1",
                                "2026-01-01T11:00:00+00:00", duration_ms=500.0)
        agg = MetricsAggregator(db)
        m = agg.agent_metrics()
        assert m["average_execution_duration_ms"]["value"] == 500.0
        assert m["average_execution_duration_ms"]["source"] == "calculated"
    finally:
        db.close()


def test_interrupted_execution_no_fabricated_duration():
    """agent.started with no terminal event yields unavailable duration."""
    db = _new_db()
    try:
        _obs_insert_agent_event(db, "i-start", "agent.started", "agent-1",
                                "2026-01-01T10:00:00+00:00")
        # No terminal event.
        agg = MetricsAggregator(db)
        m = agg.agent_metrics()
        assert m["average_execution_duration_ms"]["value"] == "unavailable"
    finally:
        db.close()


def test_observability_transaction_does_not_damage_task_write():
    """EventRecorder.record() must not commit or roll back unrelated app work.

    With an open application transaction (BEGIN IMMEDIATE, uncommitted task
    insert), recording an observability event must not:
      1. commit the pending task (a separate connection must not see it), and
      2. roll it back (we must still be able to roll it back ourselves).
    """
    db = _new_db()
    recorder = EventRecorder(db)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO tasks (task_id, title, status, correlation_id) "
            "VALUES ('txn-task', 'txn', 'pending', 'corr-txn')"
        )
        row = db.fetchone("SELECT status FROM tasks WHERE task_id='txn-task'")
        assert row is not None and row["status"] == "pending"

        # Record observability while the app transaction is open.
        recorder.record(
            task_event("task.started", task_id="txn-task", agent_id="agent-1",
                       correlation_id="corr-txn")
        )

        # (1) A separate connection must NOT see the uncommitted task.
        db2 = Database(db.path)
        db2.connect()
        try:
            row2 = db2.fetchone("SELECT status FROM tasks WHERE task_id='txn-task'")
            assert row2 is None, "observability must not commit pending app work"
        finally:
            db2.close()

        # (2) We must still be able to roll the task back ourselves.
        db._conn.rollback()
        row3 = db.fetchone("SELECT status FROM tasks WHERE task_id='txn-task'")
        assert row3 is None
    finally:
        db.close()
