"""M7.8 — Task lease, recovery, and agent reassignment tests.

Covers:
- TaskLeaseManager: acquire, renew, release, revoke, expiry, competing claims
- RecoveryManager: evaluate_recovery decisions, recover_on_startup, recover_worker_failure
- AgentReassigner: reassign_task guards and outcomes

Uses deterministic mocks and isolated temporary databases.
No live provider inference. No API credits consumed.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
from arrc.core.agent_reassignment import AgentReassigner, ReassignmentResult
from arrc.core.assignment import AgentAssigner
from arrc.core.model_registry import (
    ModelRegistry,
    ModelEntry,
    ModelCapability,
    ModelAvailability,
)
from arrc.core.permissions import get_permission_service
from arrc.core.recovery import (
    RecoveryManager,
    RecoveryDecision,
    FailureCategory,
)
from arrc.core.task import TaskStatus
from arrc.core.task_lease import TaskLeaseManager, LeaseStatus
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

async def _make_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    return db, tmp.name


def _insert_agent(db, agent_id, role="backend_builder", model="mock-model"):
    db.execute(
        """INSERT INTO agents
           (agent_id, role, model, status, task_id, created_at, updated_at)
           VALUES (?, ?, ?, 'idle', NULL, datetime('now'), datetime('now'))""",
        (agent_id, role, model),
    )
    db.commit()


def _close_db(db, tmp_name):
    try:
        db.close()
    finally:
        os.unlink(tmp_name)


def _insert_task(
    db,
    task_id,
    title,
    status,
    assigned_agent_id=None,
    role_required="backend_builder",
    correlation_id="corr-1",
):
    db.execute(
        """INSERT INTO tasks
           (task_id, title, description, status, priority, role_required,
            model_assigned, dependencies, assigned_agent_id, result, error_message,
            correlation_id, execution_id, acceptance_criteria, deliverable_refs)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            task_id,
            title,
            f"desc for {title}",
            status,
            50,
            role_required,
            "mock-model",
            "[]",
            assigned_agent_id,
            None,
            None,
            correlation_id,
            None,
            "[]",
            "[]",
        ),
    )
    db.commit()


async def _setup_env():
    """Return (db, tmp_name, registry, assigner, lease_manager, recovery_manager, reassigner)."""
    db, tmp_name = await _make_db()
    registry = AgentRegistry(max_agents=7)
    perm = get_permission_service()
    model_registry = ModelRegistry(db=db)
    model_registry.register(
        ModelEntry(
            model_id="mock-model",
            alias="mock-model",
            deployment_id="dep-1",
            provider="nim",
            context_window=8192,
            max_output_tokens=4096,
            capabilities=ModelCapability(
                supports_tools=True, supports_structured_output=True
            ),
            availability=ModelAvailability.AVAILABLE,
        )
    )
    assigner = AgentAssigner(
        registry=registry,
        permission_service=perm,
        model_router=None,
        model_registry=model_registry,
        resource_governor=None,
        resource_tracker=None,
        max_agents=7,
    )
    lease_manager = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
    recovery_manager = RecoveryManager(
        db=db, registry=registry, lease_manager=lease_manager, max_retries=3
    )
    reassigner = AgentReassigner(
        registry=registry,
        assigner=assigner,
        model_registry=model_registry,
        model_router=None,
        db=db,
        lease_manager=lease_manager,
        recovery_manager=recovery_manager,
    )
    return db, tmp_name, registry, assigner, lease_manager, recovery_manager, reassigner


# ------------------------------------------------------------------
# TaskLeaseManager tests
# ------------------------------------------------------------------

async def test_lease_acquisition_success():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        assert lease.task_id == "task-1"
        assert lease.owner_id == "owner-a"
        assert lease.status == LeaseStatus.ACTIVE
        assert lease.lease_id.startswith("lease-task-1-")
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_acquisition_success")


async def test_lease_competing_claims_prevented():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_agent(db, "owner-b")
        _insert_task(db, "task-1", "Task One", "pending")
        lease1 = lm.acquire_lease("task-1", "owner-a")
        assert lease1 is not None
        lease2 = lm.acquire_lease("task-1", "owner-b")
        assert lease2 is None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_competing_claims_prevented")


async def test_lease_renewal_extends_expiry():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        renewed = lm.renew_lease(lease.lease_id, "owner-a", ttl_seconds=600.0)
        assert renewed is not None
        assert renewed.renewed_at is not None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_renewal_extends_expiry")


async def test_lease_renewal_wrong_owner_rejected():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_agent(db, "owner-b")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        renewed = lm.renew_lease(lease.lease_id, "owner-b")
        assert renewed is None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_renewal_wrong_owner_rejected")


async def test_lease_release_and_reacquire():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_agent(db, "owner-b")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        released = lm.release_lease(lease.lease_id, "owner-a")
        assert released is True
        lease2 = lm.acquire_lease("task-1", "owner-b")
        assert lease2 is not None
        assert lease2.owner_id == "owner-b"
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_release_and_reacquire")


async def test_lease_revoke_then_reacquire():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_agent(db, "owner-b")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        revoked = lm.revoke_lease(lease.lease_id, reason="worker_unavailable")
        assert revoked is True
        lease2 = lm.acquire_lease("task-1", "owner-b")
        assert lease2 is not None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_lease_revoke_then_reacquire")


async def test_completed_task_cannot_be_leased():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_task(db, "task-1", "Task One", "completed")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_completed_task_cannot_be_leased")


async def test_get_active_lease_for_task():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=300.0)
        _insert_agent(db, "owner-a")
        _insert_task(db, "task-1", "Task One", "pending")
        assert lm.get_active_lease_for_task("task-1") is None
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        found = lm.get_active_lease_for_task("task-1")
        assert found is not None
        assert found.lease_id == lease.lease_id
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_get_active_lease_for_task")


async def test_expire_stale_leases_marks_expired():
    db, tmp_name = await _make_db()
    try:
        lm = TaskLeaseManager(db=db, default_ttl_seconds=1.0)
        _insert_agent(db, "owner-a")
        _insert_task(db, "task-1", "Task One", "pending")
        lease = lm.acquire_lease("task-1", "owner-a")
        assert lease is not None
        db.execute(
            "UPDATE task_leases SET expires_at = ? WHERE lease_id = ?",
            ("1970-01-01T00:00:00+00:00", lease.lease_id),
        )
        db.commit()
        expired_ids = lm.expire_stale_leases()
        assert lease.lease_id in expired_ids
        assert lm.get_active_lease_for_task("task-1") is None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_expire_stale_leases_marks_expired")


# ------------------------------------------------------------------
# RecoveryManager tests
# ------------------------------------------------------------------

async def test_recovery_preserve_completed_task():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_task(db, "task-1", "Task One", "completed")
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.PRESERVE_COMPLETED
        assert result.should_reassign is False
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_preserve_completed_task")


async def test_recovery_permanent_failure_failed_task():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        _insert_task(
            db, "task-1", "Task One", "failed", assigned_agent_id="agent-1"
        )
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.PERMANENT_FAILURE
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_permanent_failure_failed_task")


async def test_recovery_permanent_failure_cancelled_task():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_task(db, "task-1", "Task One", "cancelled")
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.PERMANENT_FAILURE
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_permanent_failure_cancelled_task")


async def test_recovery_non_retryable_error():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_task(db, "task-1", "Task One", "pending")
        result = rm.evaluate_recovery(
            "task-1",
            category=FailureCategory.NON_RETRYABLE_ERROR,
            reason="bad request",
        )
        assert result.decision == RecoveryDecision.PERMANENT_FAILURE
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_non_retryable_error")


async def test_recovery_safe_to_retry_no_artifacts():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        _insert_task(
            db, "task-1", "Task One", "running", assigned_agent_id="agent-1"
        )
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.SAFE_TO_RETRY
        assert result.should_reassign is True
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_safe_to_retry_no_artifacts")


async def test_recovery_unsafe_running_with_active_lease():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        _insert_task(
            db, "task-1", "Task One", "running", assigned_agent_id="agent-1"
        )
        lm.acquire_lease("task-1", "agent-1")
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.UNSAFE_TO_RETRY
        assert result.should_reassign is False
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_unsafe_running_with_active_lease")


async def test_recovery_unsafe_with_artifacts():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        _insert_task(
            db, "task-1", "Task One", "running", assigned_agent_id="agent-1"
        )
        db.execute(
            """INSERT INTO artifacts
               (artifact_id, task_id, producing_agent_id, artifact_type,
                storage_location, integrity_hash)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("art-1", "task-1", "agent-1", "file", "/workspace/out.txt", "abc"),
        )
        db.commit()
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.UNSAFE_TO_RETRY
        assert "art-1" in result.artifacts_preserved
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_unsafe_with_artifacts")


async def test_recovery_retry_exhausted():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_task(db, "task-1", "Task One", "pending")
        for _ in range(3):
            db.execute(
                """INSERT INTO system_events
                   (event_type, source, details, timestamp)
                   VALUES (?, ?, ?, ?)""",
                (
                    "task_recovery",
                    "recovery_manager",
                    json.dumps({"task_id": "task-1"}),
                    "2026-01-01T00:00:00+00:00",
                ),
            )
        db.commit()
        result = rm.evaluate_recovery(
            "task-1", category=FailureCategory.WORKER_CRASH, reason="worker died"
        )
        assert result.decision == RecoveryDecision.RETRY_EXHAUSTED
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_retry_exhausted")


async def test_recovery_task_not_found():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        result = rm.evaluate_recovery(
            "task-nonexistent", category=FailureCategory.WORKER_CRASH, reason="gone"
        )
        assert result.decision == RecoveryDecision.PERMANENT_FAILURE
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recovery_task_not_found")


async def test_recover_on_startup_recovers_interrupted_tasks():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        await registry.spawn("agent-1", AgentRole.BACKEND_BUILDER, "mock-model")
        _insert_task(db, "task-1", "Task One", "running", assigned_agent_id="agent-1")
        _insert_task(db, "task-2", "Task Two", "assigned", assigned_agent_id="agent-1")
        results = rm.recover_on_startup()
        decisions = {r.decision for r in results}
        assert RecoveryDecision.SAFE_TO_RETRY in decisions
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recover_on_startup_recovers_interrupted_tasks")


async def test_recover_worker_failure_revokes_leases():
    db, tmp_name, registry, _a, lm, rm, _r = await _setup_env()
    try:
        _insert_agent(db, "agent-1")
        await registry.spawn("agent-1", AgentRole.BACKEND_BUILDER, "mock-model")
        _insert_task(db, "task-1", "Task One", "running", assigned_agent_id="agent-1")
        lm.acquire_lease("task-1", "agent-1")
        results = rm.recover_worker_failure("agent-1")
        assert lm.get_active_lease_for_task("task-1") is None
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_recover_worker_failure_revokes_leases")


# ------------------------------------------------------------------
# AgentReassigner tests
# ------------------------------------------------------------------

async def _spawn_old_and_replacement(db, registry):
    _insert_agent(db, "agent-old")
    _insert_agent(db, "agent-backend_builder-pending")
    await registry.spawn("agent-old", AgentRole.BACKEND_BUILDER, "mock-model")
    await registry.spawn(
        "agent-backend_builder-pending", AgentRole.BACKEND_BUILDER, "mock-model"
    )


async def test_reassignment_selects_replacement():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        await _spawn_old_and_replacement(db, registry)
        _insert_task(
            db, "task-1", "Task One", "assigned", assigned_agent_id="agent-old"
        )
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
        )
        assert record.result == ReassignmentResult.REASSIGNED
        assert record.new_agent_id == "agent-backend_builder-pending"
        assert record.old_agent_id == "agent-old"
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_selects_replacement")


async def test_reassignment_no_suitable_agent_replacement_missing():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        _insert_agent(db, "agent-old")
        await registry.spawn("agent-old", AgentRole.BACKEND_BUILDER, "mock-model")
        _insert_task(
            db, "task-1", "Task One", "assigned", assigned_agent_id="agent-old"
        )
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
        )
        assert record.result == ReassignmentResult.NO_SUITABLE_AGENT
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_no_suitable_agent_replacement_missing")


async def test_reassignment_completed_task_not_reassigned():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        await _spawn_old_and_replacement(db, registry)
        _insert_task(
            db, "task-1", "Task One", "completed", assigned_agent_id="agent-old"
        )
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
        )
        assert record.result == ReassignmentResult.TASK_NOT_ELIGIBLE
        assert "completed" in record.reason.lower()
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_completed_task_not_reassigned")


async def test_reassignment_task_not_found():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        await _spawn_old_and_replacement(db, registry)
        record = await reassigner.reassign_task(
            task_id="task-nonexistent",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
        )
        assert record.result == ReassignmentResult.TASK_NOT_ELIGIBLE
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_task_not_found")


async def test_reassignment_running_with_active_lease_unsafe():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        await _spawn_old_and_replacement(db, registry)
        _insert_task(
            db, "task-1", "Task One", "running", assigned_agent_id="agent-old"
        )
        lm.acquire_lease("task-1", "agent-old")
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
            safe_retry=False,
        )
        assert record.result == ReassignmentResult.UNSAFE_TO_REASSIGN
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_running_with_active_lease_unsafe")


async def test_reassignment_running_safe_retry_proceeds():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        await _spawn_old_and_replacement(db, registry)
        _insert_task(
            db, "task-1", "Task One", "running", assigned_agent_id="agent-old"
        )
        lm.acquire_lease("task-1", "agent-old")
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
            safe_retry=True,
        )
        assert record.result == ReassignmentResult.REASSIGNED
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_running_safe_retry_proceeds")


async def test_reassignment_no_suitable_agent_cap_reached():
    db, tmp_name, registry, assigner, lm, rm, reassigner = await _setup_env()
    try:
        _insert_agent(db, "agent-old")
        # Fill registry to cap (7 total including agent-old).
        for i in range(6):
            await registry.spawn(f"agent-cap-{i}", AgentRole.BACKEND_BUILDER, "mock-model")
        await registry.spawn("agent-old", AgentRole.BACKEND_BUILDER, "mock-model")
        _insert_task(
            db, "task-1", "Task One", "assigned", assigned_agent_id="agent-old"
        )
        record = await reassigner.reassign_task(
            task_id="task-1",
            old_agent_id="agent-old",
            required_role=AgentRole.BACKEND_BUILDER,
        )
        assert record.result == ReassignmentResult.NO_SUITABLE_AGENT
    finally:
        _close_db(db, tmp_name)
    print("PASS: test_reassignment_no_suitable_agent_cap_reached")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

if __name__ == "__main__":
    async def _main():
        await asyncio.gather(
            test_lease_acquisition_success(),
            test_lease_competing_claims_prevented(),
            test_lease_renewal_extends_expiry(),
            test_lease_renewal_wrong_owner_rejected(),
            test_lease_release_and_reacquire(),
            test_lease_revoke_then_reacquire(),
            test_completed_task_cannot_be_leased(),
            test_get_active_lease_for_task(),
            test_expire_stale_leases_marks_expired(),
            test_recovery_preserve_completed_task(),
            test_recovery_permanent_failure_failed_task(),
            test_recovery_permanent_failure_cancelled_task(),
            test_recovery_non_retryable_error(),
            test_recovery_safe_to_retry_no_artifacts(),
            test_recovery_unsafe_running_with_active_lease(),
            test_recovery_unsafe_with_artifacts(),
            test_recovery_retry_exhausted(),
            test_recovery_task_not_found(),
            test_recover_on_startup_recovers_interrupted_tasks(),
            test_recover_worker_failure_revokes_leases(),
            test_reassignment_selects_replacement(),
            test_reassignment_no_suitable_agent_replacement_missing(),
            test_reassignment_completed_task_not_reassigned(),
            test_reassignment_task_not_found(),
            test_reassignment_running_with_active_lease_unsafe(),
            test_reassignment_running_safe_retry_proceeds(),
            test_reassignment_no_suitable_agent_cap_reached(),
        )

    asyncio.run(_main())
    print("All M7.8 tests passed.")
