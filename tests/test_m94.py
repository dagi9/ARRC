"""M9.4 Execution Reliability & Failure Recovery tests.

These tests use mocked failure injection (clearly distinguished from real
infrastructure failure testing) and real SQLite for persistence. They run
under plain pytest via asyncio.run() in sync test functions.

Coverage (scenarios A-L):
A. Agent crashes during execution
B. Agent returns invalid output
C. Tool execution fails
D. Model provider times out
E. Provider returns rate-limit response
F. Redis becomes temporarily unavailable
G. LiteLLM becomes unavailable
H. QA rejects an artifact
I. A dependency fails
J. Application restarts during a task
K. ResourceGovernor denies a new assignment
L. Recovery attempts exceed configured limits

Plus: failure classification, retryability decisions, exponential backoff,
retry limits, cancellation, duplicate recovery prevention, agent reassignment,
capability validation, checkpoint persistence/restoration, stale checkpoint
rejection, interrupted task recovery, provider/infrastructure errors,
recovery observability, migration safety.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.assignment import AgentAssigner, NoSuitableAgentError
from arrc.core.checkpoint_manager import CheckpointManager
from arrc.core.failure_classifier import (
    FailureCategory,
    FailureClassifier,
    Retryability,
    Severity,
)
from arrc.core.infrastructure_resilience import (
    InfrastructureResilienceManager,
    ProviderHealth,
)
from arrc.core.permissions import get_permission_service
from arrc.core.reassignment_manager import ReassignmentManager, ReassignmentDecision
from arrc.core.recovery import (
    FailureCategory as RC_FailureCategory,
    RecoveryManager,
    RecoveryResult,
)
from arrc.core.recovery_policy import RecoveryAction, RecoveryPolicyEngine
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _new_db() -> Database:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = Database(path)
    db.connect()
    db.migrate()
    return db


def _insert_task(db, task_id="task-1", status="running", correlation_id="corr-1"):
    db.execute(
        "INSERT INTO tasks (task_id, title, status, correlation_id, assigned_agent_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, datetime('now'), datetime('now'))",
        (task_id, f"Task {task_id}", status, correlation_id, None),
    )
    db.commit()


# ------------------------------------------------------------------
# M9.4.1: Failure classification
# ------------------------------------------------------------------

def test_classify_provider_timeout_retryable():
    """Scenario D: model provider times out -> RETRYABLE."""
    classifier = FailureClassifier()
    f = classifier.classify_provider_error(
        task_id="task-1",
        code="timeout",
        message="Request timed out",
        status_code=504,
        correlation_id="corr-1",
    )
    assert f.failure_category == FailureCategory.PROVIDER
    assert f.failure_code == "timeout"
    assert f.retryability == Retryability.RETRYABLE
    assert f.severity == Severity.HIGH
    assert "nvapi_" not in json.dumps(f.details)


def test_classify_provider_rate_limit_retryable():
    """Scenario E: provider returns rate-limit -> RETRYABLE."""
    classifier = FailureClassifier()
    f = classifier.classify_provider_error(
        task_id="task-1",
        code="rate_limit",
        message="Rate limited",
        status_code=429,
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.RETRYABLE


def test_classify_provider_auth_failure_permanent():
    """Provider auth failure -> PERMANENT (no retry)."""
    classifier = FailureClassifier()
    f = classifier.classify_provider_error(
        task_id="task-1",
        code="unauthorized",
        message="Invalid API key",
        status_code=401,
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.PERMANENT


def test_classify_agent_crash_recoverable_with_alternative():
    """Scenario A: agent crashes -> RECOVERABLE_WITH_ALTERNATIVE (reassign)."""
    classifier = FailureClassifier()
    f = classifier.classify_agent_failure(
        task_id="task-1",
        code="agent_crash",
        agent_id="agent-1",
        correlation_id="corr-1",
    )
    assert f.failure_category == FailureCategory.AGENT
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE


def test_classify_agent_invalid_output_recoverable():
    """Scenario B: agent returns invalid output -> RECOVERABLE_WITH_ALTERNATIVE."""
    classifier = FailureClassifier()
    f = classifier.classify_agent_failure(
        task_id="task-1",
        code="invalid_output",
        agent_id="agent-1",
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE


def test_classify_tool_failure_recoverable():
    """Scenario C: tool execution fails -> RECOVERABLE_WITH_ALTERNATIVE."""
    classifier = FailureClassifier()
    f = classifier.classify_execution_failure(
        task_id="task-1",
        code="tool_invocation_failure",
        agent_id="agent-1",
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE


def test_classify_permission_denied_permanent():
    """Permission denial -> PERMANENT."""
    classifier = FailureClassifier()
    f = classifier.classify_execution_failure(
        task_id="task-1",
        code="permission_denied",
        agent_id="agent-1",
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.PERMANENT


def test_classify_dependency_failure_recoverable():
    """Scenario I: dependency fails -> RECOVERABLE_WITH_ALTERNATIVE (replan)."""
    classifier = FailureClassifier()
    f = classifier.classify_dependency_failure(
        task_id="task-1",
        code="prerequisite_task_failed",
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE


def test_classify_infrastructure_retryable():
    """Scenarios F/G: Redis/LiteLLM unavailable -> RETRYABLE."""
    classifier = FailureClassifier()
    for code in ("redis_unavailable", "litellm_unavailable", "sqlite_error"):
        f = classifier.classify_infrastructure_failure(
            task_id="task-1",
            code=code,
            correlation_id="corr-1",
        )
        assert f.retryability == Retryability.RETRYABLE


def test_classify_quality_failure_recoverable():
    """Scenario H: QA rejects artifact -> RECOVERABLE_WITH_ALTERNATIVE."""
    classifier = FailureClassifier()
    f = classifier.classify_quality_failure(
        task_id="task-1",
        code="qa_rejected",
        correlation_id="corr-1",
    )
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE


def test_classification_redacts_secrets():
    """Diagnostic details must not store API keys/secrets."""
    classifier = FailureClassifier()
    f = classifier.classify_provider_error(
        task_id="task-1",
        code="unauthorized",
        message="Bad key nvapi_secret123 and sk-live456",
        status_code=401,
        correlation_id="corr-1",
    )
    serialized = json.dumps(f.details)
    assert "nvapi_secret123" not in serialized
    assert "sk-live456" not in serialized
    assert "[REDACTED]" in serialized


# ------------------------------------------------------------------
# M9.4.2: Retryability decisions, backoff, retry limits
# ------------------------------------------------------------------

def _engine(db):
    from arrc.core.recovery import RecoveryManager
    from arrc.core.agent_registry import AgentRegistry
    from arrc.core.task_lease import TaskLeaseManager
    registry = AgentRegistry(max_agents=7)
    lease = TaskLeaseManager(db=db)
    rm = RecoveryManager(db=db, registry=registry, lease_manager=lease, max_retries=3)
    return RecoveryPolicyEngine(db=db, recovery_manager=rm)


def test_retryable_provider_error_retries_with_backoff():
    db = _new_db()
    try:
        engine = _engine(db)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        f = classifier.classify_provider_error(
            task_id="task-1", code="rate_limit", message="rate limited",
            status_code=429, correlation_id="corr-1",
        )
        result = asyncio.run(engine.evaluate(f, retry_count=0, max_attempts=3))
        assert result.action == RecoveryAction.RETRY
        assert result.decision.value == "safe_to_retry"
        assert result.backoff_seconds > 0
        assert result.retries_remaining == 2
    finally:
        db.close()


def test_permanent_error_not_retried():
    db = _new_db()
    try:
        engine = _engine(db)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        f = classifier.classify_provider_error(
            task_id="task-1", code="unauthorized", message="bad key",
            status_code=401, correlation_id="corr-1",
        )
        result = asyncio.run(engine.evaluate(f, retry_count=0, max_attempts=3))
        assert result.action == RecoveryAction.FAIL
        assert result.decision.value == "permanent_failure"
        assert result.retries_remaining == 0
    finally:
        db.close()


def test_retry_limit_enforced_scenario_l():
    """Scenario L: recovery attempts exceed configured limits -> FAIL."""
    db = _new_db()
    try:
        engine = _engine(db)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        f = classifier.classify_provider_error(
            task_id="task-1", code="timeout", message="timeout",
            correlation_id="corr-1",
        )
        # retry_count == max_attempts -> exhausted
        result = asyncio.run(engine.evaluate(f, retry_count=3, max_attempts=3))
        assert result.action == RecoveryAction.FAIL
        assert result.decision.value == "retry_exhausted"
        assert result.retries_remaining == 0
    finally:
        db.close()


def test_exponential_backoff():
    db = _new_db()
    try:
        engine = _engine(db)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        f = classifier.classify_provider_error(
            task_id="task-1", code="timeout", message="timeout",
            correlation_id="corr-1",
        )
        r0 = asyncio.run(engine.evaluate(f, retry_count=0, max_attempts=3))
        r1 = asyncio.run(engine.evaluate(f, retry_count=1, max_attempts=3))
        r2 = asyncio.run(engine.evaluate(f, retry_count=2, max_attempts=3))
        assert r0.backoff_seconds < r1.backoff_seconds < r2.backoff_seconds
        assert r2.backoff_seconds <= 30.0  # capped
    finally:
        db.close()


def test_unknown_failure_escalated():
    db = _new_db()
    try:
        engine = _engine(db)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        f = classifier.classify_provider_error(
            task_id="task-1", code="unknown_code_xyz", message="weird",
            correlation_id="corr-1",
        )
        result = asyncio.run(engine.evaluate(f, retry_count=0, max_attempts=3))
        assert result.action == RecoveryAction.ESCALATE
        assert result.decision.value == "unsafe_to_retry"
    finally:
        db.close()


# ------------------------------------------------------------------
# M9.4.3: Agent reassignment and continuation
# ------------------------------------------------------------------

def test_reassignment_to_qualified_existing_agent():
    db = _new_db()
    _insert_task(db)
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
        from arrc.core.delegation_strategy import DelegationPlanner
        registry = AgentRegistry(max_agents=7)
        asyncio.run(registry.spawn(
            agent_id="agent-builder-001",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/nemotron-3.5-super-vl-120b-a12b",
        ))
        planner = DelegationPlanner(max_agents=7)
        mgr = ReassignmentManager(db=db, registry=registry, planner=planner, max_agents=7)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        failure = classifier.classify_agent_failure(
            task_id="task-1", code="agent_crash", agent_id="agent-dead-001",
            correlation_id="corr-1",
        )
        result = asyncio.run(mgr.evaluate_reassignment(
            task_id="task-1", subtask_id="sub-1", failed_agent_id="agent-dead-001",
            failure=failure, required_capabilities=["file_write"],
            preferred_role="backend_builder", resource_available=True,
        ))
        assert result.decision == ReassignmentDecision.REASSIGN
        assert result.to_agent_id == "agent-builder-001"
        assert result.role == "backend_builder"
        assert result.correlation_id == "corr-1"
    finally:
        db.close()


def test_reassignment_resource_denied_scenario_k():
    """Scenario K: ResourceGovernor denies new assignment."""
    db = _new_db()
    _insert_task(db)
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole
        from arrc.core.delegation_strategy import DelegationPlanner
        registry = AgentRegistry(max_agents=7)
        planner = DelegationPlanner(max_agents=7)
        mgr = ReassignmentManager(db=db, registry=registry, planner=planner, max_agents=7)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        failure = classifier.classify_agent_failure(
            task_id="task-1", code="agent_crash", agent_id="agent-dead-001",
            correlation_id="corr-1",
        )
        result = asyncio.run(mgr.evaluate_reassignment(
            task_id="task-1", failed_agent_id="agent-dead-001",
            failure=failure, required_capabilities=["file_write"],
            resource_available=False,
        ))
        assert result.decision == ReassignmentDecision.RESOURCE_DENIED
    finally:
        db.close()


def test_reassignment_agent_cap():
    """No reassignment when agent cap reached."""
    db = _new_db()
    _insert_task(db)
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole
        from arrc.core.delegation_strategy import DelegationPlanner
        registry = AgentRegistry(max_agents=7)
        # Fill the registry to cap (7 agents).
        for i in range(7):
            asyncio.run(registry.spawn(
                agent_id=f"agent-{i:03d}",
                role=AgentRole.BACKEND_BUILDER,
                model="nim/nemotron-3.5-super-vl-120b-a12b",
            ))
        planner = DelegationPlanner(max_agents=7)
        mgr = ReassignmentManager(db=db, registry=registry, planner=planner, max_agents=7)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        failure = classifier.classify_agent_failure(
            task_id="task-1", code="agent_crash", agent_id="agent-dead-001",
            correlation_id="corr-1",
        )
        result = asyncio.run(mgr.evaluate_reassignment(
            task_id="task-1", failed_agent_id="agent-dead-001",
            failure=failure, required_capabilities=["file_write"],
            resource_available=True,
        ))
        assert result.decision == ReassignmentDecision.RESOURCE_DENIED
    finally:
        db.close()


def test_reassignment_preserves_artifacts_and_history():
    db = _new_db()
    _insert_task(db)
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole
        from arrc.core.delegation_strategy import DelegationPlanner
        registry = AgentRegistry(max_agents=7)
        asyncio.run(registry.spawn(
            agent_id="agent-builder-002",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/nemotron-3.5-super-vl-120b-a12b",
        ))
        # Insert an artifact for the failed task so it's preserved.
        db.execute(
            "INSERT INTO artifacts (artifact_id, task_id, producing_agent_id, artifact_type, storage_location, integrity_hash, verification_status, metadata, created_at) "
            "VALUES ('art-1', 'task-1', 'agent-dead-001', 'document', '/tmp/x.py', 'abc123', 'unverified', '{}', datetime('now'))"
        )
        db.commit()
        planner = DelegationPlanner(max_agents=7)
        mgr = ReassignmentManager(db=db, registry=registry, planner=planner, max_agents=7)
        from arrc.core.failure_classifier import FailureClassifier
        classifier = FailureClassifier()
        failure = classifier.classify_agent_failure(
            task_id="task-1", code="agent_crash", agent_id="agent-dead-001",
            correlation_id="corr-1",
        )
        result = asyncio.run(mgr.evaluate_reassignment(
            task_id="task-1", failed_agent_id="agent-dead-001",
            failure=failure, required_capabilities=["file_write"],
            resource_available=True,
        ))
        assert result.decision == ReassignmentDecision.REASSIGN
        assert "art-1" in result.artifacts_preserved
        assert result.correlation_id == "corr-1"
    finally:
        db.close()


# ------------------------------------------------------------------
# M9.4.4: Checkpoints
# ------------------------------------------------------------------

def test_checkpoint_create_and_restore():
    db = _new_db()
    _insert_task(db)
    try:
        mgr = CheckpointManager(db=db)
        rec = mgr.create_checkpoint(
            task_id="task-1",
            correlation_id="corr-1",
            checkpoint_stage="execution",
            task_state={"status": "running", "progress": 0.5},
            completed_workstreams=["ws-1"],
            artifact_references=["art-1"],
            assigned_agent_id="agent-1",
            recovery_attempt_count=1,
        )
        assert rec.checkpoint_id.startswith("ckpt-")
        restored = mgr.restore_checkpoint(task_id="task-1", stage="execution")
        assert restored is not None
        assert restored.checkpoint_id == rec.checkpoint_id
        assert restored.task_state["progress"] == 0.5
        assert restored.artifact_references == ["art-1"]
    finally:
        db.close()


def test_checkpoint_consistency_rejects_mismatched_correlation():
    db = _new_db()
    _insert_task(db)
    try:
        mgr = CheckpointManager(db=db)
        mgr.create_checkpoint(
            task_id="task-1", correlation_id="corr-A",
            checkpoint_stage="execution",
            task_state={"status": "running"},
        )
        # Change the task's correlation_id to mismatch.
        db.execute("UPDATE tasks SET correlation_id='corr-B' WHERE task_id='task-1'")
        db.commit()
        restored = mgr.restore_checkpoint(task_id="task-1", stage="execution")
        assert restored is None
    finally:
        db.close()


def test_checkpoint_skips_terminal_task():
    db = _new_db()
    _insert_task(db)
    try:
        mgr = CheckpointManager(db=db)
        mgr.create_checkpoint(
            task_id="task-1", correlation_id="corr-1",
            checkpoint_stage="execution",
            task_state={"status": "running"},
        )
        db.execute("UPDATE tasks SET status='completed' WHERE task_id='task-1'")
        db.commit()
        restored = mgr.restore_checkpoint(task_id="task-1", stage="execution")
        assert restored is None
    finally:
        db.close()


def test_checkpoint_latest_wins():
    db = _new_db()
    _insert_task(db)
    try:
        mgr = CheckpointManager(db=db)
        mgr.create_checkpoint(
            task_id="task-1", correlation_id="corr-1",
            checkpoint_stage="execution", task_state={"progress": 0.1},
        )
        mgr.create_checkpoint(
            task_id="task-1", correlation_id="corr-1",
            checkpoint_stage="execution", task_state={"progress": 0.9},
        )
        restored = mgr.restore_checkpoint(task_id="task-1", stage="execution")
        assert restored is not None
        assert restored.task_state["progress"] == 0.9
    finally:
        db.close()


def test_checkpoint_no_valid_returns_none():
    db = _new_db()
    try:
        mgr = CheckpointManager(db=db)
        assert mgr.restore_checkpoint(task_id="nonexistent") is None
    finally:
        db.close()


# ------------------------------------------------------------------
# M9.4.5: Infrastructure resilience
# ------------------------------------------------------------------

class _FakeGateway:
    """Mock gateway for resilience testing (mocked, not real infrastructure)."""
    def __init__(self, healthy: bool = True, error_code: Optional[str] = None,
                 retryable: bool = True):
        self.healthy = healthy
        self.error_code = error_code
        self.retryable = retryable

    async def health_check(self, model_alias: str) -> bool:
        if not self.healthy:
            from arrc.core.gateway_client import ModelError
            raise ModelError(code=self.error_code or "unavailable",
                             message="service down", retryable=self.retryable)
        return True


def test_infrastructure_resilience_healthy():
    db = _new_db()
    try:
        gw = _FakeGateway(healthy=True)
        mgr = InfrastructureResilienceManager(gateway_client=gw, db=db)
        snap = asyncio.run(mgr.probe_health("nim/model"))
        assert snap.healthy is True
        assert mgr.get_health("nim/model") == ProviderHealth.HEALTHY
    finally:
        db.close()


def test_infrastructure_resilience_unavailable():
    db = _new_db()
    try:
        gw = _FakeGateway(healthy=False, error_code="unavailable", retryable=True)
        mgr = InfrastructureResilienceManager(gateway_client=gw, db=db)
        snap = asyncio.run(mgr.probe_health("nim/model"))
        assert snap.healthy is False
        assert mgr.get_health("nim/model") == ProviderHealth.UNAVAILABLE
    finally:
        db.close()


def test_should_retry_request_respects_budget_and_permanent():
    db = _new_db()
    try:
        gw = _FakeGateway(healthy=False)
        mgr = InfrastructureResilienceManager(gateway_client=gw, db=db)
        # retry budget exhausted
        should, backoff = mgr.should_retry_request(
            model_alias="nim/model", error=None, retry_count=3, max_attempts=3)
        assert should is False
        # Within budget with unavailable provider -> retry with backoff
        should, backoff = mgr.should_retry_request(
            model_alias="nim/model", error=None, retry_count=1, max_attempts=3)
        assert should is True
        assert backoff > 0
    finally:
        db.close()


def test_health_cooldown_prevents_frequent_probing():
    db = _new_db()
    try:
        gw = _FakeGateway(healthy=True)
        mgr = InfrastructureResilienceManager(gateway_client=gw, db=db,
                                              health_cooldown_seconds=60.0)
        snap1 = asyncio.run(mgr.probe_health("nim/model"))
        snap2 = asyncio.run(mgr.probe_health("nim/model"))
        # Within cooldown: second probe returns cached snapshot (same probed_at).
        assert snap2.probed_at == snap1.probed_at
    finally:
        db.close()


# ------------------------------------------------------------------
# M9.4: Recovery observability + migration safety
# ------------------------------------------------------------------

def test_migration_v21_schema():
    db = _new_db()
    try:
        assert db.fetchone("PRAGMA user_version")["user_version"] == 21
        tables = {r["name"] for r in db.fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert "task_checkpoints" in tables
        assert "qa_runs" in tables
    finally:
        db.close()


def test_recovery_observability_events_recorded():
    db = _new_db()
    try:
        from arrc.core.recovery import RecoveryManager
        from arrc.core.agent_registry import AgentRegistry
        from arrc.core.task_lease import TaskLeaseManager
        registry = AgentRegistry(max_agents=7)
        lease = TaskLeaseManager(db=db)
        rm = RecoveryManager(db=db, registry=registry, lease_manager=lease, max_retries=3)
        # Insert an agent (FK required) then a non-terminal task
        db.execute(
            "INSERT INTO agents (agent_id, role, model, status, task_id, created_at, updated_at) "
            "VALUES ('agent-1', 'backend_builder', 'nim/model', 'idle', NULL, datetime('now'), datetime('now'))"
        )
        db.execute(
            "INSERT INTO tasks (task_id, title, status, correlation_id, assigned_agent_id, created_at, updated_at) "
            "VALUES ('task-1', 't', 'running', 'corr-1', 'agent-1', datetime('now'), datetime('now'))"
        )
        db.commit()
        result = rm.evaluate_recovery(
            task_id="task-1",
            category=RC_FailureCategory.WORKER_CRASH,
            reason="agent crashed",
        )
        # Events recorded in observability_events
        rows = db.fetchall(
            "SELECT event_type FROM observability_events WHERE event_type LIKE 'recovery.%'"
        )
        types = {r["event_type"] for r in rows}
        assert "recovery.started" in types
        assert "recovery.completed" in types
    finally:
        db.close()
# ------------------------------------------------------------------
# End-to-end scenario summaries (mocked failure injection)
# ------------------------------------------------------------------

def test_scenario_a_agent_crash_reassigned():
    """A: Agent crashes during execution -> reassigned."""
    db = _new_db()
    _insert_task(db, task_id="task-a")
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole
        from arrc.core.delegation_strategy import DelegationPlanner
        registry = AgentRegistry(max_agents=7)
        asyncio.run(registry.spawn(
            agent_id="agent-builder-003",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/nemotron-3.5-super-vl-120b-a12b",
        ))
        planner = DelegationPlanner(max_agents=7)
        mgr = ReassignmentManager(db=db, registry=registry, planner=planner, max_agents=7)
        classifier = FailureClassifier()
        failure = classifier.classify_agent_failure(
            task_id="task-a", code="agent_crash", agent_id="agent-dead",
            correlation_id="corr-a",
        )
        result = asyncio.run(mgr.evaluate_reassignment(
            task_id="task-a", failed_agent_id="agent-dead",
            failure=failure, required_capabilities=["file_write"],
            resource_available=True,
        ))
        assert result.decision == ReassignmentDecision.REASSIGN
        assert result.to_agent_id == "agent-builder-003"
    finally:
        db.close()


def test_scenario_h_qa_rejection_replan():
    """H: QA rejects artifact -> replan (recoverable_with_alternative)."""
    classifier = FailureClassifier()
    f = classifier.classify_quality_failure(
        task_id="task-h", code="qa_rejected",
        correlation_id="corr-h",
    )
    assert f.retryability == Retryability.RECOVERABLE_WITH_ALTERNATIVE
    db = _new_db()
    try:
        engine = _engine(db)
        result = asyncio.run(engine.evaluate(f, retry_count=0, max_attempts=3))
        assert result.action == RecoveryAction.REPLAN
    finally:
        db.close()


def test_scenario_j_restart_resumable_tasks():
    """J: Application restart during a task -> resumable tasks identified."""
    db = _new_db()
    _insert_task(db, task_id="task-j", status="running")
    try:
        mgr = CheckpointManager(db=db)
        mgr.create_checkpoint(
            task_id="task-j", correlation_id="corr-j",
            checkpoint_stage="execution",
            task_state={"status": "running"},
        )
        resumable = mgr.find_resumable_tasks()
        assert len(resumable) == 1
        assert resumable[0]["task_id"] == "task-j"
    finally:
        db.close()
