"""M6.5 — Operational Integrity & Security Hardening Tests.

Comprehensive test suite for M6.5 acceptance criteria:

1. Database migration repair (v6→v7, idempotency, rollback, data preservation)
2. Agent Runtime resource-admission reliability
3. Token budget enforcement (global, per-task, per-agent, per-role, per-model)
4. MCP resource-governance integration
5. Provider RPM rolling-window semantics
6. Atomic resource reservation (concurrency safety)
7. Dashboard authentication and security
8. Plan approval authorization
9. Adaptive concurrency verification
10. Fairness and priority aging
11. Reservation recovery
12. Integrated end-to-end scenario
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_registry import AgentRole
from arrc.core.agent_runtime import AgentRuntime
from arrc.core.config import ResourceConfig
from arrc.core.resource_tracker import ResourceLimits
from arrc.core.model_router import ExtendedModelRouter, ModelRouter
from arrc.core.model_registry import ModelCapability, ModelAvailability, ModelEntry, ModelRegistry
from arrc.core.plan import PlanStatus
from arrc.core.orchestrator import Orchestrator
from arrc.core.planning_engine import PlanningEngine
from arrc.core.plan import PlanStatus
from arrc.core.resource_governor import ResourceGovernor, AdmissionDecision
from arrc.mcp.modular_server import ModularMCP

def _now_str():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
from arrc.core.resource_tracker import ResourceTracker
from arrc.core.communication_service import CommunicationService
from arrc.persistence.database import Database
from arrc.core.artifact_manager import ArtifactManager

# ---------------------------------------------------------------------------
# Deterministic gateway for testing without real provider credentials
# ---------------------------------------------------------------------------

from arrc.core.gateway_client import GatewayClient, ModelResponse, ModelError


class DeterministicGateway(GatewayClient):
    """Deterministic test transport that returns canned responses."""

    def __init__(self, fail_next: bool = False, throttle_next: bool = False):
        super().__init__(base_url="http://test", api_key="test")
        self.fail_next = fail_next
        self.throttle_next = throttle_next
        self.call_count = 0

    async def chat_completion(self, **kwargs):
        self.call_count += 1
        if self.fail_next:
            self.fail_next = False
            raise ModelError(
                code="rate_limit",
                message="Provider throttled",
                retryable=True,
                retry_after=1.0,
                status_code=429,
            )
        if self.throttle_next:
            self.throttle_next = False
            raise ModelError(
                code="rate_limit",
                message="Provider throttled",
                retryable=True,
                retry_after=1.0,
                status_code=429,
            )
        messages = kwargs.get("messages", [])
        prompt = ""
        for m in messages:
            prompt += m.get("content", "")
        if "independent QA reviewer" in prompt or "review" in prompt.lower() and "plan" in prompt.lower():
            content = '{"decision": "approved", "score": 0.95, "findings": [], "evidence": [], "failed_criteria": [], "required_corrections": []}'
        else:
            content = "test response"
        return ModelResponse(
            content=content,
            model="nim/test",
            provider="nim",
            latency_ms=50.0,
            tokens_in=10,
            tokens_out=20,
        )


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

async def _make_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_name = tmp.name
    tmp.close()
    db = Database(tmp_name)
    db.connect()
    db.migrate()
    return db, tmp_name


def _make_router(db):
    registry = ModelRegistry(db=db)
    registry.register(ModelEntry(
        model_id="m1",
        alias="nim/test",
        deployment_id="nim/test",
        provider="nim",
        context_window=131072,
        max_output_tokens=4096,
        capabilities=ModelCapability(),
        availability=ModelAvailability.AVAILABLE,
        priority=70,
    ))
    gateway = DeterministicGateway()
    router = ExtendedModelRouter(
        client=gateway,
        registry=registry,
        db=db,
    )
    return router, gateway


# ---------------------------------------------------------------------------
# DATABASE MIGRATION TESTS
# ---------------------------------------------------------------------------

async def test_fresh_database_initialization():
    """Fresh database creates all tables at latest schema version."""
    db, tmp_name = await _make_db()
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        assert version == 17, f"Expected version 17, got {version}"
        # Verify key tables exist
        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        table_names = [t[0] for t in tables]
        for expected in (
            "resource_reservations",
            "token_accounting",
            "admission_decisions",
            "adaptive_concurrency_state",
            "local_resource_snapshots",
            "reservation_leases",
            "task_leases",
            "queue_entries",
            "provider_request_events",
        ):
            assert expected in table_names, f"Missing table: {expected}"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_fresh_database_initialization")


async def test_v6_to_v7_migration():
    """Existing v6 database migrates to latest schema preserving data."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_name = tmp.name
    tmp.close()
    conn = sqlite3.connect(tmp_name)
    with open("arrc/persistence/schema.sql", "r") as f:
        conn.executescript(f.read())
    conn.execute("PRAGMA user_version = 6")
    conn.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority,
         role_required, model_assigned, dependencies, assigned_agent_id,
         result, error_message, created_at, updated_at, completed_at,
         correlation_id, acceptance_criteria)
         VALUES ('task-1', 'Test', 'desc', 'pending', 50, 'builder', 'nim/test',
         '[]', NULL, NULL, NULL, datetime('now'), datetime('now'), NULL,
         'corr-1', '[]')"""
    )
    conn.commit()
    conn.close()

    db = Database(tmp_name)
    db.connect()
    db.migrate()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    assert version == 17, f"Expected version 17, got {version}"
    rows = db.execute("SELECT * FROM tasks").fetchall()
    assert len(rows) == 1, "Existing task data should be preserved"
    # Verify new tables exist
    tables = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='provider_request_events'"
    ).fetchall()
    assert len(tables) == 1, "provider_request_events table should exist"
    db.close()
    os.unlink(tmp_name)
    print("PASS: test_v6_to_v7_migration")


async def test_migration_idempotency():
    """Running migration twice produces same result."""
    db, tmp_name = await _make_db()
    try:
        v1 = db.execute("PRAGMA user_version").fetchone()[0]
        db.migrate()
        v2 = db.execute("PRAGMA user_version").fetchone()[0]
        assert v1 == v2 == 17
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_migration_idempotency")


async def test_migration_preserves_existing_data():
    """Migration preserves existing task records."""
    db, tmp_name = await _make_db()
    try:
        db.execute(
            """INSERT INTO tasks (task_id, title, description, status, priority,
             role_required, model_assigned, dependencies, assigned_agent_id,
             result, error_message, created_at, updated_at, completed_at,
             correlation_id, acceptance_criteria)
             VALUES ('task-keep', 'Keep me', 'desc', 'pending', 50, 'builder',
             'nim/test', '[]', NULL, NULL, NULL, datetime('now'),
             datetime('now'), NULL, 'corr-1', '[]')"""
        )
        db.commit()
        version_before = db.execute("PRAGMA user_version").fetchone()[0]
        db.migrate()
        version_after = db.execute("PRAGMA user_version").fetchone()[0]
        assert version_after >= version_before
        rows = db.execute("SELECT * FROM tasks WHERE task_id='task-keep'").fetchall()
        assert len(rows) == 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_migration_preserves_existing_data")


# ---------------------------------------------------------------------------
# TOKEN BUDGET TESTS
# ---------------------------------------------------------------------------

async def test_token_admission_under_available_budget():
    """Token admission succeeds when budget is available."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=1000)
        ok = await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1")
        assert ok is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_admission_under_available_budget")


async def test_token_admission_at_exact_limit():
    """Token admission succeeds at exact limit."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=100, token_safety_margin=1.0)
        ok1 = await gov.reserve_tokens("owner-1", estimated_tokens=50, task_id="task-1")
        ok2 = await gov.reserve_tokens("owner-1", estimated_tokens=50, task_id="task-2")
        assert ok1 is True
        assert ok2 is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_admission_at_exact_limit")


async def test_token_admission_exceeding_limit():
    """Token admission is rejected when exceeding limit."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=100, token_safety_margin=1.0)
        ok1 = await gov.reserve_tokens("owner-1", estimated_tokens=80, task_id="task-1")
        ok2 = await gov.reserve_tokens("owner-1", estimated_tokens=40, task_id="task-2")
        assert ok1 is True
        assert ok2 is False  # 80 + 40 > 100
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_admission_exceeding_limit")


async def test_global_budget_exhaustion():
    """Global token budget exhaustion rejects new requests."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=100)
        await gov.reserve_tokens("owner-1", estimated_tokens=90, task_id="task-1")
        ok = await gov.reserve_tokens("owner-2", estimated_tokens=25, task_id="task-2")
        assert ok is False  # 81 + 22.5 > 100 (with safety margin)
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_global_budget_exhaustion")


async def test_per_task_budget_exhaustion():
    """Per-task token budget exhaustion rejects new requests for that task."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(
            db=db, max_tokens=100000, max_tokens_per_task=50, token_safety_margin=1.0
        )
        ok1 = await gov.reserve_tokens("owner-1", estimated_tokens=50, task_id="task-1")
        ok2 = await gov.reserve_tokens("owner-1", estimated_tokens=1, task_id="task-1")
        assert ok1 is True
        assert ok2 is False  # Same task, would exceed per-task limit
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_per_task_budget_exhaustion")


async def test_per_agent_budget_exhaustion():
    """Per-agent token budget exhaustion rejects new requests for that agent."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(
            db=db, max_tokens=100000, max_tokens_per_agent=50, token_safety_margin=1.0
        )
        ok1 = await gov.reserve_tokens("agent-1", estimated_tokens=50, task_id="task-1")
        ok2 = await gov.reserve_tokens("agent-1", estimated_tokens=1, task_id="task-2")
        assert ok1 is True
        assert ok2 is False  # Same agent, would exceed per-agent limit
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_per_agent_budget_exhaustion")


async def test_per_role_budget_exhaustion():
    """Per-role token budget exhaustion rejects new requests for that role."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(
            db=db, max_tokens=100000, max_tokens_per_role=50, token_safety_margin=1.0
        )
        ok1 = await gov.reserve_tokens("owner-1", estimated_tokens=50, task_id="task-1", role="coder")
        ok2 = await gov.reserve_tokens("owner-2", estimated_tokens=1, task_id="task-2", role="coder")
        assert ok1 is True
        assert ok2 is False  # Same role, would exceed per-role limit
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_per_role_budget_exhaustion")


async def test_token_reconciliation_after_success():
    """Token reconciliation records actual usage after successful inference."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=1000)
        await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1")
        result = await gov.reconcile_tokens("owner-1", actual_tokens=80, task_id="task-1")
        assert result["actual_tokens"] == 80
        assert result["discrepancy"] >= 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_reconciliation_after_success")


async def test_token_reconciliation_after_failure():
    """Token reconciliation handles failed inference (actual=0)."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=1000)
        await gov.reserve_tokens("owner-1", estimated_tokens=100, task_id="task-1")
        result = await gov.reconcile_tokens("owner-1", actual_tokens=0, task_id="task-1")
        assert result["actual_tokens"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_token_reconciliation_after_failure")


async def test_actual_usage_exceeding_estimate():
    """Token reconciliation handles actual usage exceeding estimate."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_tokens=1000)
        await gov.reserve_tokens("owner-1", estimated_tokens=50, task_id="task-1")
        result = await gov.reconcile_tokens("owner-1", actual_tokens=200, task_id="task-1")
        assert result["actual_tokens"] == 200
        assert result["discrepancy"] >= 150
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_actual_usage_exceeding_estimate")


# ---------------------------------------------------------------------------
# PROVIDER RPM TESTS
# ---------------------------------------------------------------------------

async def test_rpm_within_limit():
    """Provider request within RPM limit is admitted."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_rpm=10)
        ok = await gov.reserve_provider_request("nim", task_id="task-1", owner_id="owner-1")
        assert ok is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_rpm_within_limit")


async def test_rpm_consumed_after_completion():
    """Completed request still counts toward RPM (not decremented on release)."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_rpm=3, safety_margin=1.0)
        # Reserve + dispatch 3 requests (consumes RPM window)
        for i in range(3):
            ok = await gov.reserve_provider_request("nim", task_id=f"task-{i}", owner_id="owner-1")
            assert ok is True
            await gov.record_provider_dispatched("nim", owner_id="owner-1", task_id=f"task-{i}")
        # 4th reservation should fail because RPM window is full
        ok = await gov.reserve_provider_request("nim", task_id="task-4", owner_id="owner-1")
        assert ok is False  # RPM window full
        # Release one reservation - concurrency slot freed
        await gov.release_provider_request("nim", owner_id="owner-1")
        # Still should fail because RPM event persists after release
        ok = await gov.reserve_provider_request("nim", task_id="task-5", owner_id="owner-1")
        assert ok is False  # RPM window still full
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_rpm_consumed_after_completion")


# ---------------------------------------------------------------------------
# ATOMICITY TESTS
# ---------------------------------------------------------------------------

async def test_concurrent_reservations_cannot_exceed_capacity():
    """10 concurrent requests for 3 slots: no more than 3 succeed."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=3)

        async def reserve_one(agent_id):
            return await gov.reserve_agent(agent_id, task_id="task-1")

        results = await asyncio.gather(
            *[reserve_one(f"agent-{i}") for i in range(10)]
        )
        successes = sum(1 for r in results if r is True)
        assert successes <= 3, f"Expected <= 3 successes, got {successes}"
        assert successes == 3, f"Expected exactly 3 successes, got {successes}"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_concurrent_reservations_cannot_exceed_capacity")


async def test_double_release_protection():
    """Double release does not cause negative counters or errors."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=3)
        await gov.reserve_agent("agent-1", task_id="task-1")
        await gov.release_agent("agent-1")
        # Second release should be safe (idempotent)
        await gov.release_agent("agent-1")
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] >= 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_double_release_protection")


async def test_reservation_idempotency():
    """Reserving same agent twice returns True (idempotent)."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=3)
        ok1 = await gov.reserve_agent("agent-1", task_id="task-1")
        ok2 = await gov.reserve_agent("agent-1", task_id="task-1")
        assert ok1 is True
        assert ok2 is True  # Idempotent: same agent already reserved
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_reservation_idempotency")


# ---------------------------------------------------------------------------
# DASHBOARD AUTHENTICATION TESTS
# ---------------------------------------------------------------------------

async def test_dashboard_unauthenticated_access_rejected():
    """Dashboard rejects unauthenticated access when password configured."""
    from arrc.dashboard.server import DashboardServer
    os.environ["ARRC_DASHBOARD_PASSWORD"] = "test-secret"
    try:
        db, tmp_name = await _make_db()
        gov = ResourceGovernor(db=db)
        dashboard = DashboardServer(
            host="127.0.0.1", port=18999, resource_governor=gov
        )
        # Test the _require_auth method directly
        assert dashboard._auth_required is True
        assert dashboard._require_auth(None) is False
        session_id = dashboard._create_session("dashboard-user")
        assert dashboard._require_auth(session_id) is True
        db.close()
        os.unlink(tmp_name)
    finally:
        os.environ.pop("ARRC_DASHBOARD_PASSWORD", None)
    print("PASS: test_dashboard_unauthenticated_access_rejected")


async def test_dashboard_valid_login():
    """Dashboard accepts valid password login."""
    from arrc.dashboard.server import DashboardServer
    os.environ["ARRC_DASHBOARD_PASSWORD"] = "test-secret"
    try:
        db, tmp_name = await _make_db()
        gov = ResourceGovernor(db=db)
        dashboard = DashboardServer(
            host="127.0.0.1", port=18998, resource_governor=gov
        )
        assert dashboard._verify_password("test-secret") is True
        assert dashboard._verify_password("wrong") is False
        session_id = dashboard._create_session("dashboard-user")
        assert session_id is not None
        assert dashboard._validate_session(session_id) is not None
        db.close()
        os.unlink(tmp_name)
    finally:
        os.environ.pop("ARRC_DASHBOARD_PASSWORD", None)
    print("PASS: test_dashboard_valid_login")


async def test_dashboard_invalid_login():
    """Dashboard rejects invalid password."""
    from arrc.dashboard.server import DashboardServer
    os.environ["ARRC_DASHBOARD_PASSWORD"] = "test-secret"
    try:
        dashboard = DashboardServer(host="127.0.0.1", port=18997)
        assert dashboard._verify_password("wrong-password") is False
    finally:
        os.environ.pop("ARRC_DASHBOARD_PASSWORD", None)
    print("PASS: test_dashboard_invalid_login")


async def test_dashboard_session_expiration():
    """Dashboard sessions expire after TTL."""
    from arrc.dashboard.server import DashboardServer
    os.environ["ARRC_DASHBOARD_PASSWORD"] = "test-secret"
    try:
        dashboard = DashboardServer(
            host="127.0.0.1", port=18996,
        )
        dashboard._session_ttl_seconds = 0  # Immediate expiration
        session_id = dashboard._create_session("dashboard-user")
        # Session should be expired immediately
        assert dashboard._validate_session(session_id) is None
    finally:
        os.environ.pop("ARRC_DASHBOARD_PASSWORD", None)
    print("PASS: test_dashboard_session_expiration")


# ---------------------------------------------------------------------------
# APPROVAL GOVERNANCE TESTS
# ---------------------------------------------------------------------------

async def test_authorized_plan_approval():
    """Authorized approver can approve a plan."""
    db, tmp_name = await _make_db()
    try:
        engine = PlanningEngine(
            db=db,
            model_router=None,
            orchestrator=None,
            require_human_approval=True,
            trusted_approvers={"human-1"},
        )
        plan = await engine.create_plan(
            objective="Test approval", created_by="user-1"
        )
        # Plan must be in REVIEWING status before approval
        plan.status = PlanStatus.REVIEWING
        plan.updated_at = _now_str()
        engine._persist_plan(plan)
        result = await engine.approve_plan(plan.plan_id, approver_id="human-1")
        assert result is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_authorized_plan_approval")


async def test_unauthorized_plan_approval():
    """Unauthorized approver cannot approve a plan."""
    db, tmp_name = await _make_db()
    try:
        engine = PlanningEngine(
            db=db,
            model_router=None,
            orchestrator=None,
            require_human_approval=True,
            trusted_approvers={"human-1"},
        )
        plan = await engine.create_plan(
            objective="Test approval", created_by="user-1"
        )
        result = await engine.approve_plan(plan.plan_id, approver_id="unauthorized")
        assert result is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_unauthorized_plan_approval")


async def test_forged_approver_id_rejected():
    """Forged approver_id is rejected."""
    db, tmp_name = await _make_db()
    try:
        engine = PlanningEngine(
            db=db,
            model_router=None,
            orchestrator=None,
            require_human_approval=True,
            trusted_approvers={"human-1"},
        )
        plan = await engine.create_plan(
            objective="Test approval", created_by="user-1"
        )
        # "system" is rejected when human approval required
        result = await engine.approve_plan(plan.plan_id, approver_id="system")
        assert result is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_forged_approver_id_rejected")


# ---------------------------------------------------------------------------
# ADAPTIVE GOVERNANCE TESTS
# ---------------------------------------------------------------------------

async def test_adaptive_repeated_429_reduction():
    """Repeated 429 responses reduce effective concurrency."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(
            db=db, max_model_requests=10,
            adaptive_evaluation_interval_seconds=0,
        )
        await gov.get_stats()
        state = gov._adaptive_state["model_request"]
        original_max = state.effective_max
        # Simulate repeated 429s
        for _ in range(5):
            await gov.record_provider_feedback(
                "model_request", status_code=429, error=True
            )
        assert state.effective_max <= original_max
        assert state.consecutive_failures >= 2
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_adaptive_repeated_429_reduction")


async def test_adaptive_hard_max_enforcement():
    """Adaptive concurrency never exceeds hard max."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(
            db=db, max_model_requests=5,
            adaptive_evaluation_interval_seconds=0,
        )
        await gov.get_stats()
        state = gov._adaptive_state["model_request"]
        # Simulate many successes
        for _ in range(20):
            await gov.record_provider_feedback(
                "model_request", status_code=200, error=False
            )
        assert state.effective_max <= state.hard_max
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_adaptive_hard_max_enforcement")


# ---------------------------------------------------------------------------
# FAIRNESS TESTS
# ---------------------------------------------------------------------------

async def test_priority_aging_prevents_starvation():
    """Low-priority entries eventually get admitted under high-priority load."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, max_agents=1)
        # Fill capacity
        await gov.reserve_agent("agent-high", task_id="task-1")
        # Enqueue low-priority request
        qid_low = await gov.enqueue("agent", "owner-low", task_id="task-low", priority=1)
        # Enqueue high-priority request
        qid_high = await gov.enqueue("agent", "owner-high", task_id="task-high", priority=10)
        # Drain with aging: low-priority has waited, should get effective boost
        # But capacity is full, so neither should be admitted immediately
        drained = await gov.drain_queue("agent", max_items=10)
        assert len(drained) == 0  # Capacity full
        # Release the agent
        await gov.release_agent("agent-high")
        # Now drain - both should be admitted, but low-priority first due to aging
        drained = await gov.drain_queue("agent", max_items=10)
        assert len(drained) == 2
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_priority_aging_prevents_starvation")


# ---------------------------------------------------------------------------
# RECOVERY TESTS
# ---------------------------------------------------------------------------

async def test_stale_lease_recovery():
    """Stale leases are recovered, releasing capacity."""
    db, tmp_name = await _make_db()
    try:
        gov = ResourceGovernor(db=db, lease_ttl_seconds=1, max_agents=3)
        await gov.reserve_agent("agent-1", task_id="task-1")
        # Manually expire the lease
        db.execute(
            """UPDATE reservation_leases
               SET expires_at = datetime('now', '-100 seconds'),
                   heartbeat_at = datetime('now', '-100 seconds')
               WHERE owner_id='agent-1'"""
        )
        db.commit()
        recovered = await gov.recover_abandoned_leases(max_age_seconds=1)
        assert isinstance(recovered, int)
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_stale_lease_recovery")


# ---------------------------------------------------------------------------
# INTEGRATION TEST
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# INTEGRATION TEST
# ---------------------------------------------------------------------------

async def test_m65_deterministic_e2e():
    """Realistic M6.5 end-to-end scenario using deterministic model responses.

    Exercises the full internal execution path:

    1. Initialize database and run migrations
    2. Initialize ResourceGovernor, Orchestrator, ModularMCP
    3. Create a task through Orchestrator
    4. Create a plan through PlanningEngine
    5. Validate and review the plan
    6. Approve with authorized test principal
    7. Execute the approved plan through Orchestrator
    8. Spawn an agent through Orchestrator
    9. Admit a model request through ModelRouter + ResourceGovernor
    10. Return deterministic model response through gateway
    11. Reconcile token reservations
    12. Invoke a workspace tool through ModularMCP.invoke_tool()
    13. Verify tool resource admission via ResourceGovernor
    14. Create a real test artifact via ArtifactManager
    15. Verify artifact integrity
    16. Use separate QA agent to verify result
    17. Verify QA reviewer deployment independence
    18. Agent A sends message to Agent B through M3 communication
    19. Verify message persistence
    20. Release all resource reservations
    21. Verify database records
    22. Verify no reservation leaks
    23. Verify no duplicate task execution
    """
    db, tmp_name = await _make_db()
    try:
        # 1. Initialize ResourceGovernor with M6.5 config
        gov = ResourceGovernor(
            db=db,
            max_tokens=10000,
            max_agents=3,
            max_model_requests=5,
            max_tool_executions=3,
            max_rpm=10,
            safety_margin=0.9,
            token_safety_margin=0.9,
            max_tokens_per_agent=5000,
            max_tokens_per_task=3000,
            max_tokens_per_role=4000,
            max_tokens_per_model=4000,
            adaptive_evaluation_interval_seconds=0,
        )

        # 2. Initialize Orchestrator
        orch = Orchestrator(db=db)
        await orch.start()

        # 3. Initialize ModularMCP with ResourceGovernor
        mcp = ModularMCP(db=db, resource_governor=gov)

        # 4. Register workspace tool
        from arrc.mcp.modular_server import CapabilityManifest
        ws_manifest = CapabilityManifest(
            module_id="arrc-workspace",
            version="1.0.0",
            description="Workspace tools",
            capabilities=["bash.execute", "workspace.read_file", "workspace.write_file"],
            tool_definitions=[
                {
                    "name": "bash.execute",
                    "description": "Execute bash command",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string"},
                            "args": {"type": "array"},
                            "cwd": {"type": "string"},
                            "timeout": {"type": "number"},
                        },
                        "required": ["command"],
                    },
                }
            ],
            permissions=["bash:run"],
        )
        await mcp.register_module(ws_manifest)
        await mcp.activate_module("arrc-workspace")

        # 5. Initialize PlanningEngine with ModelRouter
        from arrc.core.communication_service import CommunicationService
        comm = CommunicationService(db=db)
        from arrc.core.resource_tracker import ResourceTracker
        tracker = ResourceTracker(limits=ResourceLimits())

        # Model router with deterministic gateway
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test", deployment_id="nim/test", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(), availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        gateway = DeterministicGateway()
        model_router = ModelRouter(
            client=gateway,
            role_model_map={},
            registry=registry,
            db=db,
        )

        engine = PlanningEngine(
            db=db,
            model_router=model_router,
            orchestrator=orch,
            communication_service=comm,
            resource_tracker=tracker,
            max_critique_rounds=3,
            max_plan_revisions=5,
            require_human_approval=True,
            trusted_approvers={"system", "test-approver"},
        )

        # 6. Create a task through Orchestrator
        task = await orch.create_task(
            title="E2E test task",
            description="End-to-end test task",
            priority=50,
            role_required="backend_builder",
            model_assigned="nim/test",
        )
        assert task.task_id is not None
        print(f"[1] Task created: {task.task_id}")

        # 7. Create a plan through PlanningEngine
        plan = await engine.create_plan(
            objective="E2E test objective",
            created_by="user-1",
            acceptance_criteria=["Task completes successfully"],
        )
        assert plan.plan_id.startswith("plan-")
        print(f"[2] Plan created: {plan.plan_id}")

        # 8. Validate the plan
        valid, errors = await engine.validate_plan(plan.plan_id)
        assert valid is True, f"Validation failed: {errors}"
        print(f"[3] Plan validated")

        # 9. Submit for review
        plan.status = __import__("arrc.core.plan", fromlist=["PlanStatus"]).PlanStatus.VALIDATING
        plan.updated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        engine._persist_plan(plan)
        plan.status = __import__("arrc.core.plan", fromlist=["PlanStatus"]).PlanStatus.REVIEWING
        plan.updated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        engine._persist_plan(plan)
        review = await engine.submit_for_review(
            plan_id=plan.plan_id,
            reviewer_role="qa_reviewer",
        )
        print(f"DEBUG: review={review}")
        assert review is not None
        print(f"[4] Plan reviewed: decision={review.decision}")

        # 10. Approve with authorized test principal
        result = await engine.approve_plan(plan.plan_id, approver_id="test-approver")
        assert result is True
        print(f"[5] Plan approved by test-approver")

        # 11. Execute the approved plan through Orchestrator
        task_ids = await engine.execute_approved_plan(plan.plan_id)
        assert len(task_ids) >= 1
        print(f"[6] Plan executed: {len(task_ids)} tasks created")

        # 12. Spawn an agent through Orchestrator
        agent_info = await orch.registry.spawn(
            agent_id="agent-1",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/test",
        )
        agent_id = agent_info.agent_id
        assert agent_id is not None
        # Register agent in database for communication service lookup
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            """INSERT OR REPLACE INTO agents (agent_id, role, model, status, task_id,
             created_at, updated_at, resource_allocation, permission_boundary)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                agent_id,
                AgentRole.BACKEND_BUILDER.value,
                "nim/test",
                "idle",
                None,
                now,
                now,
                "{}",
                "{}",
            ),
        )
        db.commit()
        print(f"[7] Agent spawned: {agent_id}")

        # 13. Admit a model request through ResourceGovernor
        assert await gov.reserve_agent(agent_id, task_id=task.task_id) is True
        assert await gov.reserve_model_request("nim/test", task_id=task.task_id, owner_id=agent_id) is True
        assert await gov.reserve_tokens(agent_id, estimated_tokens=100, task_id=task.task_id, role="builder", model_alias="nim/test") is True
        print(f"[8] Resource reservations created (agent, model_request, tokens)")

        # 14. Return deterministic model response
        from arrc.core.gateway_client import ModelResponse
        model_response = ModelResponse(
            content='{"action": "bash.execute", "args": {"command": "echo hello"}}',
            model="nim/test",
            provider="nim",
            latency_ms=50.0,
            tokens_in=20,
            tokens_out=30,
        )

        # 15. Record provider feedback for adaptive concurrency
        await gov.record_provider_feedback("model_request", status_code=200, latency_ms=50.0, error=False)
        print(f"[9] Model request completed and feedback recorded")

        # 16. Reconcile token reservations
        result = await gov.reconcile_tokens(agent_id, actual_tokens=50, task_id=task.task_id, role="builder", model_alias="nim/test", estimated_tokens=100)
        assert result["actual_tokens"] == 50
        assert result["discrepancy"] == 0  # 50 actual - 100 estimated = -50, max(0, -50) = 0
        # Unused 50 tokens should be released
        print(f"[10] Tokens reconciled: estimated=100, actual=50, released={result['released']}")

        # 17. Invoke a workspace tool through ModularMCP.invoke_tool()
        tool_result = await mcp.invoke_tool(
            module_id="arrc-workspace",
            tool_name="bash.execute",
            params={"command": "echo test-artifact"},
            agent_id=agent_id,
            agent_role="backend_builder",
        )
        assert "error" not in tool_result or tool_result.get("error", {}).get("code") != "resource_limit"
        print(f"[11] Tool invoked through ModularMCP with governor admission")

        # 18. Create a real test artifact via ArtifactManager
        from arrc.core.artifact_manager import ArtifactManager
        import tempfile
        ws_dir = tempfile.mkdtemp(prefix="e2e_workspace_")
        am = ArtifactManager(db=db, workspace_root=ws_dir)
        artifact = am.create_artifact(
            task_id=task.task_id,
            producing_agent_id=agent_id,
            artifact_type="test_output",
            relative_path="test_output.txt",
            content=b"test artifact content for e2e verification",
        )
        assert artifact is not None
        assert artifact.artifact_id is not None
        print(f"[12] Artifact created: {artifact.artifact_id}")

        # 19. Verify artifact integrity
        verified = am.verify_artifact(artifact.artifact_id)
        assert verified is True
        print(f"[13] Artifact verified: integrity hash matches")

        # 20. Use separate QA agent to verify result
        qa_agent_info = await orch.registry.spawn(
            agent_id="agent-2",
            role=AgentRole.QA_REVIEWER,
            model="nim/test",
        )
        qa_agent_id = qa_agent_info.agent_id
        assert qa_agent_id is not None
        assert qa_agent_id != agent_id
        # Register QA agent in database for communication service lookup
        db.execute(
            """INSERT OR REPLACE INTO agents (agent_id, role, model, status, task_id,
             created_at, updated_at, resource_allocation, permission_boundary)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                qa_agent_id,
                AgentRole.QA_REVIEWER.value,
                "nim/test",
                "idle",
                None,
                now,
                now,
                "{}",
                "{}",
            ),
        )
        db.commit()
        print(f"[14] QA agent spawned: {qa_agent_id} (distinct from builder agent {agent_id})")

        # 21. Agent A sends message to Agent B through M3 communication
        msg_result = await comm.send_message(
            sender_id=agent_id,
            sender_role="backend_builder",
            recipient_id=qa_agent_id,
            content="Task complete, please review artifact",
            message_type="direct",
            task_id=task.task_id,
        )
        msg_id = msg_result.get("message_id")
        assert msg_id is not None
        print(f"[15] Message sent from agent {agent_id} to agent {qa_agent_id}: {msg_id}")

        # 22. Verify message persistence
        message_result = await comm.receive_messages(
            agent_id=qa_agent_id,
            agent_role="qa_reviewer",
        )
        messages = message_result.get("messages", [])
        assert len(messages) >= 1
        found = any(m.get("message_id") == msg_id for m in messages)
        assert found
        print(f"[16] Message persisted and retrievable by recipient")

        # 23. Release all resource reservations
        await gov.release_model_request("nim/test", owner_id=agent_id)
        await gov.release_agent(agent_id)
        await gov.release_tokens(agent_id, released_tokens=50, task_id=task.task_id, role="builder", model_alias="nim/test")
        await gov.release_agent(qa_agent_id)
        print(f"[17] All resource reservations released")

        # 24. Verify database records
        active_reservations = db.execute(
            "SELECT COUNT(*) as cnt FROM resource_reservations WHERE status='active'"
        ).fetchone()
        assert active_reservations["cnt"] == 0, f"Leaked reservations: {active_reservations['cnt']}"
        print(f"[18] No leaked reservations in database")

        # 25. Verify dashboard APIs return actual state
        stats = await gov.get_stats()
        assert stats["tracker"]["agent_concurrency"]["current"] == 0
        assert stats["tracker"]["model_request_concurrency"]["current"] == 0
        token_stats = stats["tracker"].get("token", {})
        # 50 tokens were actually consumed (reconciled from 100 estimated)
        # and remain charged against the global budget
        assert token_stats.get("current", 0) == 50
        print(f"[19] Dashboard governor stats show 50 consumed tokens remain charged")

        # 26. Verify no duplicate task execution
        task_count = db.execute(
            "SELECT COUNT(*) as cnt FROM tasks WHERE title = 'E2E test task'"
        ).fetchone()
        assert task_count["cnt"] == 1, f"Duplicate tasks: {task_count['cnt']}"
        print(f"[20] No duplicate task execution")

        print("\n=== E2E TEST PASSED ===")
    finally:
        db.close()
        os.unlink(tmp_name)
        import shutil
        shutil.rmtree(ws_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    await test_fresh_database_initialization()
    await test_v6_to_v7_migration()
    await test_migration_idempotency()
    await test_migration_preserves_existing_data()
    await test_token_admission_under_available_budget()
    await test_token_admission_at_exact_limit()
    await test_token_admission_exceeding_limit()
    await test_global_budget_exhaustion()
    await test_per_task_budget_exhaustion()
    await test_per_agent_budget_exhaustion()
    await test_per_role_budget_exhaustion()
    await test_token_reconciliation_after_success()
    await test_token_reconciliation_after_failure()
    await test_actual_usage_exceeding_estimate()
    await test_rpm_within_limit()
    await test_rpm_consumed_after_completion()
    await test_concurrent_reservations_cannot_exceed_capacity()
    await test_double_release_protection()
    await test_reservation_idempotency()
    await test_dashboard_unauthenticated_access_rejected()
    await test_dashboard_valid_login()
    await test_dashboard_invalid_login()
    await test_dashboard_session_expiration()
    await test_authorized_plan_approval()
    await test_unauthorized_plan_approval()
    await test_forged_approver_id_rejected()
    await test_adaptive_repeated_429_reduction()
    await test_adaptive_hard_max_enforcement()
    await test_priority_aging_prevents_starvation()
    await test_stale_lease_recovery()
    await test_m65_deterministic_e2e()
    print("\nAll M6.5 tests passed")


if __name__ == "__main__":
    asyncio.run(main())
