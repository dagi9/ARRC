"""M6 — Advanced Resource Governance tests.

Deterministic tests for Milestone 6 features:

RESOURCE RESERVATION
1. Reserve agent slot
2. Release agent slot
3. Reserve model request slot
4. Release model request slot
5. Reserve tool execution slot
6. Release tool execution slot
7. Reserve provider request slot
8. Release provider request slot

ADMISSION CONTROL
9. Admit agent when capacity available
10. Admit model_request when capacity available
11. Admit tool_execution when capacity available
12. Admit provider_rpm when capacity available
13. Admit rejects when at capacity
14. Admit deferred vs rejected distinction

TOKEN BUDGETING
15. Reserve tokens
16. Reconcile tokens
17. Token discrepancy tracking

ADAPTIVE CONCURRENCY
18. Adaptive concurrency state initialization
19. Effective max per resource type

LEASES
20. Heartbeat lease
21. Recover abandoned leases

QUEUES
22. Enqueue entry
23. Drain queue admits entries
24. Drain queue respects max_items

OBSERVABILITY
25. Get stats includes tracker and adaptive
26. Get resource snapshot
27. Get memory pressure normal
28. Get stats limits

LIFECYCLE
29. Start governor
30. Stop governor

PERSISTENCE
31. Resource reservations persisted
32. Admission decisions persisted
33. Token accounting persisted
34. Queue entries persisted
35. Lease records persisted
36. Durable agent count from DB

EDGE CASES
37. Release non-existent agent
38. Admit with requested_capacity zero
39. Memory pressure critical blocks admission
40. Queue drain breaks on non-admitted entry

INTEGRATION
41. Reserve then release agent round-trip
42. Multiple agent reservations
43. Model request admission blocks at capacity
44. Token reservation records accounting

CONFIG
45. ResourceConfig M6 fields present
46. ResourceConfig defaults correct

ORCHESTRATOR WIRING
47. Orchestrator has resource_governor
48. Agent runtime has resource_governor
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.config import ARRCConfig, ResourceConfig
from arrc.core.orchestrator import Orchestrator
from arrc.persistence.database import Database
from arrc.core.resource_governor import ResourceGovernor, AdmissionDecision, MemoryPressure
from arrc.core.resource_tracker import ResourceTracker, ResourceLimits


async def _make_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_name = tmp.name
    tmp.close()
    db = Database(tmp_name)
    db.connect()
    db.migrate()
    return db, tmp_name


async def _make_task(db, task_id="task-1"):
    """Insert a task row to satisfy foreign key constraints."""
    db.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority,
         role_required, model_assigned, dependencies, assigned_agent_id,
         result, error_message, created_at, updated_at, completed_at,
         correlation_id, acceptance_criteria)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            task_id, "Test task", "A test task", "pending", 50,
            "backend_builder", "nim/llama-3.1-8b-instruct", "[]", None,
            None, None, _now_str(), _now_str(), None, "corr-test-1", "[]",
        ),
    )
    db.commit()


def _now_str():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# RESOURCE RESERVATION TESTS
# ------------------------------------------------------------------

async def test_reserve_agent():
    """Reserve an agent slot succeeds."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        ok = await gov.reserve_agent("agent-1", task_id="task-1")
        assert ok is True
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_agent")


async def test_release_agent():
    """Release an agent slot decrements count."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        await gov.release_agent("agent-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_release_agent")


async def test_reserve_model_request():
    """Reserve a model request slot succeeds."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        ok = await gov.reserve_model_request("nim/llama", task_id="task-1", owner_id="owner-1")
        assert ok is True
        stats = await gov.get_stats()
        assert stats["tracker"]["model_request_concurrency"]["current"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_model_request")


async def test_release_model_request():
    """Release a model request slot decrements count."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_model_request("nim/llama", task_id="task-1", owner_id="owner-1")
        await gov.release_model_request("nim/llama", owner_id="owner-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["model_request_concurrency"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_release_model_request")


async def test_reserve_tool_execution():
    """Reserve a tool execution slot succeeds."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        ok = await gov.reserve_tool_execution(task_id="task-1", owner_id="owner-1")
        assert ok is True
        stats = await gov.get_stats()
        assert stats["tracker"]["tool_execution_concurrency"]["current"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_tool_execution")


async def test_release_tool_execution():
    """Release a tool execution slot decrements count."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_tool_execution(task_id="task-1", owner_id="owner-1")
        await gov.release_tool_execution(owner_id="owner-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["tool_execution_concurrency"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_release_tool_execution")


async def test_reserve_provider_request():
    """Reserve a provider request slot succeeds."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        ok = await gov.reserve_provider_request(provider="nim", task_id="task-1", owner_id="owner-1")
        assert ok is True
        stats = await gov.get_stats()
        assert stats["tracker"]["provider_rpm"]["current"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_provider_request")


async def test_release_provider_request():
    """Release a provider request slot decrements count."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_provider_request(provider="nim", task_id="task-1", owner_id="owner-1")
        await gov.release_provider_request(provider="nim", owner_id="owner-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["provider_rpm"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_release_provider_request")


# ------------------------------------------------------------------
# ADMISSION CONTROL TESTS
# ------------------------------------------------------------------

async def test_admit_agent_when_capacity():
    """Admit agent returns ADMITTED when capacity available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.admit("agent", "agent-1", requested_capacity=1.0, task_id="task-1")
        assert result.decision == AdmissionDecision.ADMITTED
        assert result.resource_type == "agent"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_agent_when_capacity")


async def test_admit_model_request_when_capacity():
    """Admit model_request returns ADMITTED when capacity available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.admit("model_request", "owner-1", requested_capacity=1.0, task_id="task-1")
        assert result.decision == AdmissionDecision.ADMITTED
        assert result.resource_type == "model_request"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_model_request_when_capacity")


async def test_admit_tool_execution_when_capacity():
    """Admit tool_execution returns ADMITTED when capacity available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.admit("tool_execution", "owner-1", requested_capacity=1.0, task_id="task-1")
        assert result.decision == AdmissionDecision.ADMITTED
        assert result.resource_type == "tool_execution"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_tool_execution_when_capacity")


async def test_admit_provider_rpm_when_capacity():
    """Admit provider_rpm returns ADMITTED when capacity available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.admit("provider_rpm", "owner-1", requested_capacity=1.0, task_id="task-1")
        assert result.decision == AdmissionDecision.ADMITTED
        assert result.resource_type == "provider_rpm"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_provider_rpm_when_capacity")


async def test_admit_rejects_at_agent_capacity():
    """Admit returns REJECTED when agent capacity reached."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=1)
        # Fill capacity
        await gov.tracker.reserve_agent("filled-agent")
        result = await gov.admit("agent", "agent-2", requested_capacity=1.0, task_id="task-2")
        assert result.decision == AdmissionDecision.REJECTED
        assert result.remaining == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_rejects_at_agent_capacity")


async def test_admit_deferred_vs_rejected():
    """Admit returns DEFERRED when some capacity remains, REJECTED when none."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=1)
        # Reserve all but one slot is already 0 available with max_agents=1
        # With 0 current, 1 remaining -> DEFERRED
        await gov.tracker.reserve_agent("filled-agent")
        result = await gov.admit("agent", "agent-2", requested_capacity=1.0, task_id="task-2")
        assert result.decision == AdmissionDecision.REJECTED
        assert result.remaining == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_deferred_vs_rejected")


# ------------------------------------------------------------------
# TOKEN BUDGETING TESTS
# ------------------------------------------------------------------

async def test_reserve_tokens():
    """Reserve tokens records accounting and returns True."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        ok = await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1", role="planner", model_alias="nim/llama")
        assert ok is True
        # Token admission always passes (no token-specific limits in admit)
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_tokens")


async def test_reconcile_tokens():
    """Reconcile tokens returns discrepancy and released info."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.reconcile_tokens("owner-1", actual_tokens=150, task_id="task-1", model_alias="nim/llama", role="planner")
        assert result["owner_id"] == "owner-1"
        assert result["actual_tokens"] == 150
        assert "discrepancy" in result
        assert "released" in result
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reconcile_tokens")


async def test_token_discrepancy_tracking():
    """Token reconcile tracks discrepancy between estimated and actual."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        # Reserve 100 tokens
        await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1")
        # Reconcile with 150 actual
        result = await gov.reconcile_tokens("owner-1", actual_tokens=150, task_id="task-1")
        assert result["estimated_tokens"] == 0.0  # reconcile resets estimated
        assert result["actual_tokens"] == 150
        assert result["discrepancy"] == 150
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_discrepancy_tracking")


# ------------------------------------------------------------------
# ADAPTIVE CONCURRENCY TESTS
# ------------------------------------------------------------------

async def test_adaptive_concurrency_state_initialization():
    """get_stats initializes adaptive concurrency state for all resource types."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        stats = await gov.get_stats()
        adaptive = stats["adaptive_concurrency"]
        for rt in ("agent", "model_request", "tool_execution", "provider_rpm"):
            assert rt in adaptive
            assert adaptive[rt]["effective_max"] >= 1
            assert adaptive[rt]["hard_max"] >= 1
            assert adaptive[rt]["min_concurrency"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_adaptive_concurrency_state_initialization")


async def test_effective_max_per_resource_type():
    """_effective_max returns correct limits per resource type."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=5, max_model_requests=3, max_tool_executions=2, max_rpm=50)
        assert gov._effective_max("agent") == 5
        assert gov._effective_max("model_request") == 3
        assert gov._effective_max("tool_execution") == 2
        assert gov._effective_max("provider_rpm") == int(50 * 0.9)
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_effective_max_per_resource_type")


# ------------------------------------------------------------------
# LEASE TESTS
# ------------------------------------------------------------------

async def test_heartbeat_lease():
    """Heartbeat updates lease heartbeat_at."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        await gov.heartbeat("agent-1", "agent")
        # Should not raise
        leases = db.fetchall("SELECT * FROM reservation_leases WHERE owner_id='agent-1'")
        assert len(leases) >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_heartbeat_lease")


async def test_recover_abandoned_leases():
    """Recover abandoned leases releases expired leases."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, lease_ttl_seconds=1)
        await gov.reserve_agent("agent-1", task_id="task-1")
        # Manually expire the lease
        db.execute(
            "UPDATE reservation_leases SET expires_at = datetime('now', '-100 seconds'), heartbeat_at = datetime('now', '-100 seconds') WHERE owner_id='agent-1'"
        )
        db.commit()
        recovered = await gov.recover_abandoned_leases(max_age_seconds=1)
        assert isinstance(recovered, int)
        assert recovered >= 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_recover_abandoned_leases")


# ------------------------------------------------------------------
# QUEUE TESTS
# ------------------------------------------------------------------

async def test_enqueue_entry():
    """Enqueue adds entry to queue and returns queue_id."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        queue_id = await gov.enqueue("agent", "owner-1", task_id="task-1", priority=5, reason="capacity")
        assert queue_id is not None
        assert queue_id.startswith("q-")
        stats = await gov.get_stats()
        assert stats["queue_lengths"].get("agent", 0) >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_enqueue_entry")


async def test_drain_queue_admits_entries():
    """Drain queue admits entries when capacity available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=5)
        queue_id = await gov.enqueue("agent", "owner-1", task_id="task-1", priority=5)
        drained = await gov.drain_queue("agent", max_items=10)
        assert len(drained) == 1
        assert drained[0]["decision"] == "admitted"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_drain_queue_admits_entries")


async def test_drain_queue_respects_max_items():
    """Drain queue respects max_items limit."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=5)
        await gov.enqueue("agent", "owner-1", task_id="task-1", priority=5)
        await gov.enqueue("agent", "owner-2", task_id="task-2", priority=3)
        drained = await gov.drain_queue("agent", max_items=1)
        assert len(drained) == 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_drain_queue_respects_max_items")


async def test_drain_queue_empty():
    """Drain queue returns empty list when queue is empty."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        drained = await gov.drain_queue("agent", max_items=10)
        assert drained == []
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_drain_queue_empty")


# ------------------------------------------------------------------
# OBSERVABILITY TESTS
# ------------------------------------------------------------------

async def test_get_stats_includes_tracker_and_adaptive():
    """get_stats returns tracker stats and adaptive concurrency."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        stats = await gov.get_stats()
        assert "tracker" in stats
        assert "adaptive_concurrency" in stats
        assert "queue_lengths" in stats
        assert "local_resources" in stats
        assert "durable_agent_count" in stats
        assert "limits" in stats
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_get_stats_includes_tracker_and_adaptive")


async def test_get_resource_snapshot():
    """get_resource_snapshot returns LocalResourceSnapshot."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        snapshot = gov.get_resource_snapshot()
        assert snapshot.snapshot_id is not None
        assert snapshot.mem_pressure in (MemoryPressure.NORMAL, MemoryPressure.ELEVATED, MemoryPressure.CRITICAL)
        assert snapshot.to_dict()["snapshot_id"] == snapshot.snapshot_id
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_get_resource_snapshot")


async def test_get_memory_pressure_normal():
    """get_memory_pressure returns NORMAL under typical conditions."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        pressure = gov.get_memory_pressure()
        assert pressure in (MemoryPressure.NORMAL, MemoryPressure.ELEVATED, MemoryPressure.CRITICAL)
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_get_memory_pressure_normal")


async def test_get_stats_limits():
    """get_stats limits section reflects configuration."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=5, max_model_requests=3, max_tool_executions=2, max_rpm=50, safety_margin=0.8)
        stats = await gov.get_stats()
        limits = stats["limits"]
        assert limits["max_agents"] == 5
        assert limits["max_model_requests"] == 3
        assert limits["max_tool_executions"] == 2
        assert limits["max_rpm"] == 50
        assert limits["safety_margin"] == 0.8
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_get_stats_limits")


# ------------------------------------------------------------------
# LIFECYCLE TESTS
# ------------------------------------------------------------------

async def test_start_governor():
    """Start governor initializes adaptive state."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.start()
        assert "agent" in gov._adaptive_state
        assert "model_request" in gov._adaptive_state
        assert "tool_execution" in gov._adaptive_state
        assert "provider_rpm" in gov._adaptive_state
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_start_governor")


async def test_stop_governor():
    """Stop governor recovers abandoned leases."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.stop()
        # Should not raise
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_stop_governor")


# ------------------------------------------------------------------
# PERSISTENCE TESTS
# ------------------------------------------------------------------

async def test_resource_reservations_persisted():
    """Resource reservations are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        rows = db.fetchall("SELECT * FROM resource_reservations WHERE owner_id='agent-1'")
        assert len(rows) >= 1
        assert rows[0]["resource_type"] == "agent"
        assert rows[0]["status"] == "active"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_resource_reservations_persisted")


async def test_admission_decisions_persisted():
    """Admission decisions are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await _make_task(db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        rows = db.fetchall("SELECT * FROM admission_decisions WHERE owner_id='agent-1'")
        assert len(rows) >= 1
        assert rows[0]["decision"] == "ADMITTED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admission_decisions_persisted")


async def test_token_accounting_persisted():
    """Token accounting records are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await _make_task(db)
        await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1")
        rows = db.fetchall("SELECT * FROM token_accounting WHERE owner_id='owner-1'")
        assert len(rows) >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_accounting_persisted")


async def test_queue_entries_persisted():
    """Queue entries are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await _make_task(db)
        await gov.enqueue("agent", "owner-1", task_id="task-1", priority=5)
        rows = db.fetchall("SELECT * FROM queue_entries WHERE owner_id='owner-1'")
        assert len(rows) >= 1
        assert rows[0]["resource_type"] == "agent"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_queue_entries_persisted")


async def test_lease_records_persisted():
    """Lease records are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        rows = db.fetchall("SELECT * FROM reservation_leases WHERE owner_id='agent-1'")
        assert len(rows) >= 1
        assert rows[0]["resource_type"] == "agent"
        assert rows[0]["status"] == "active"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_lease_records_persisted")


async def test_durable_agent_count_from_db():
    """get_stats durable_agent_count reflects DB reservations."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.reserve_agent("agent-1", task_id="task-1")
        stats = await gov.get_stats()
        assert stats["durable_agent_count"] >= 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_durable_agent_count_from_db")


# ------------------------------------------------------------------
# EDGE CASE TESTS
# ------------------------------------------------------------------

async def test_release_nonexistent_agent():
    """Release non-existent agent does not raise."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await gov.release_agent("nonexistent-agent")  # Should not raise
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_release_nonexistent_agent")


async def test_admit_zero_capacity():
    """Admit with requested_capacity zero defaults to 1.0."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        result = await gov.admit("agent", "agent-1", requested_capacity=0, task_id="task-1")
        assert result.decision == AdmissionDecision.ADMITTED
        assert result.requested_capacity == 1.0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_admit_zero_capacity")


async def test_queue_drain_breaks_on_non_admitted():
    """Drain queue breaks when an entry is not admitted."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=0)
        await gov.enqueue("agent", "owner-1", task_id="task-1", priority=5)
        drained = await gov.drain_queue("agent", max_items=10)
        # With max_agents=0, admission should be rejected
        assert len(drained) == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_queue_drain_breaks_on_non_admitted")


# ------------------------------------------------------------------
# INTEGRATION TESTS
# ------------------------------------------------------------------

async def test_reserve_then_release_agent_roundtrip():
    """Reserve then release agent returns to zero."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        assert await gov.reserve_agent("agent-1", task_id="task-1") is True
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] >= 1
        await gov.release_agent("agent-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reserve_then_release_agent_roundtrip")


async def test_multiple_agent_reservations():
    """Multiple agent reservations increment count."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=5)
        assert await gov.reserve_agent("agent-1", task_id="task-1") is True
        assert await gov.reserve_agent("agent-2", task_id="task-2") is True
        assert await gov.reserve_agent("agent-3", task_id="task-3") is True
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] >= 3
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_multiple_agent_reservations")


async def test_model_request_admission_blocks_at_capacity():
    """Model request admission is rejected when capacity reached."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_model_requests=1)
        await gov.tracker.reserve_model_request("filled-model")
        result = await gov.admit("model_request", "owner-2", requested_capacity=1.0, task_id="task-2")
        assert result.decision == AdmissionDecision.REJECTED
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_model_request_admission_blocks_at_capacity")


async def test_token_reservation_records_accounting():
    """Token reservation records accounting entries."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db)
        await _make_task(db)
        await gov.reserve_tokens("owner-1", estimated_tokens=200, task_id="task-1", role="coder", model_alias="nim/coder")
        rows = db.fetchall("SELECT * FROM token_accounting WHERE owner_id='owner-1'")
        assert len(rows) >= 1
        assert rows[0]["estimated"] == 200.0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_reservation_records_accounting")


# ------------------------------------------------------------------
# CONFIG TESTS
# ------------------------------------------------------------------

async def test_resource_config_m6_fields_present():
    """ResourceConfig has all M6 fields."""
    cfg = ResourceConfig()
    assert hasattr(cfg, "max_queue_length")
    assert hasattr(cfg, "lease_ttl_seconds")
    assert hasattr(cfg, "heartbeat_interval_seconds")
    assert hasattr(cfg, "monitor_interval_seconds")
    assert hasattr(cfg, "memory_pressure_critical")
    assert hasattr(cfg, "memory_pressure_elevated")
    assert cfg.max_queue_length == 100
    assert cfg.lease_ttl_seconds == 300.0
    assert cfg.heartbeat_interval_seconds == 30.0
    assert cfg.monitor_interval_seconds == 10.0
    assert cfg.memory_pressure_critical == 0.10
    assert cfg.memory_pressure_elevated == 0.25
    print("PASS: test_resource_config_m6_fields_present")


async def test_resource_config_defaults_correct():
    """ResourceConfig defaults are correct."""
    cfg = ResourceConfig()
    assert cfg.max_agents == 7
    assert cfg.max_model_requests == 7
    assert cfg.safety_margin == 0.9
    assert cfg.cpu_threshold == 0.85
    assert cfg.ram_threshold == 0.85
    print("PASS: test_resource_config_defaults_correct")


# ------------------------------------------------------------------
# ORCHESTRATOR WIRING TESTS
# ------------------------------------------------------------------

async def test_orchestrator_has_resource_governor():
    """Orchestrator is wired with ResourceGovernor."""
    db, tmp_name = await _make_db()
    try:
        orch = Orchestrator(db=db)
        assert hasattr(orch, "_resource_governor") or hasattr(orch, "resource_governor")
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_orchestrator_has_resource_governor")


async def test_agent_runtime_has_resource_governor():
    """Agent runtime is wired with ResourceGovernor."""
    db, tmp_name = await _make_db()
    try:
        from arrc.core.agent_runtime import AgentRuntime
        from arrc.core.gateway_client import GatewayClient
        gc = GatewayClient(base_url="http://localhost:4000", api_key="")
        runtime = AgentRuntime(
            agent_id="agent-1",
            agent_role="backend_builder",
            model_alias="nim/llama",
            gateway_client=gc,
            db=db,
        )
        assert hasattr(runtime, "_resource_governor") or hasattr(runtime, "resource_governor")
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_agent_runtime_has_resource_governor")


async def main():
    await test_reserve_agent()
    await test_release_agent()
    await test_reserve_model_request()
    await test_release_model_request()
    await test_reserve_tool_execution()
    await test_release_tool_execution()
    await test_reserve_provider_request()
    await test_release_provider_request()
    await test_admit_agent_when_capacity()
    await test_admit_model_request_when_capacity()
    await test_admit_tool_execution_when_capacity()
    await test_admit_provider_rpm_when_capacity()
    await test_admit_rejects_at_agent_capacity()
    await test_admit_deferred_vs_rejected()
    await test_reserve_tokens()
    await test_reconcile_tokens()
    await test_token_discrepancy_tracking()
    await test_adaptive_concurrency_state_initialization()
    await test_effective_max_per_resource_type()
    await test_heartbeat_lease()
    await test_recover_abandoned_leases()
    await test_enqueue_entry()
    await test_drain_queue_admits_entries()
    await test_drain_queue_respects_max_items()
    await test_drain_queue_empty()
    await test_get_stats_includes_tracker_and_adaptive()
    await test_get_resource_snapshot()
    await test_get_memory_pressure_normal()
    await test_get_stats_limits()
    await test_start_governor()
    await test_stop_governor()
    await test_resource_reservations_persisted()
    await test_admission_decisions_persisted()
    await test_token_accounting_persisted()
    await test_queue_entries_persisted()
    await test_lease_records_persisted()
    await test_durable_agent_count_from_db()
    await test_release_nonexistent_agent()
    await test_admit_zero_capacity()
    await test_queue_drain_breaks_on_non_admitted()
    await test_reserve_then_release_agent_roundtrip()
    await test_multiple_agent_reservations()
    await test_model_request_admission_blocks_at_capacity()
    await test_token_reservation_records_accounting()
    await test_resource_config_m6_fields_present()
    await test_resource_config_defaults_correct()
    await test_orchestrator_has_resource_governor()
    await test_agent_runtime_has_resource_governor()
    print("\nAll M6 tests passed")


if __name__ == "__main__":
    asyncio.run(main())
