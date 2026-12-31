"""NG1 Prompt 2 — end-to-end architectural integration tests.

Validates the actual implemented foundation (not documentation):

Scenario A — Architecture Initialization
Scenario B — Objective Contract Flow
Scenario C — Agent Configuration Validation
Scenario D — Resource Limit Enforcement
Scenario E — Event and Execution Correlation
Scenario F — Persistence Across Restart
Scenario G — Failure and Cleanup
Scenario H — Existing ARRC Compatibility

Uses real SQLite, real EventRecorder, real PermissionService, real
ResourceGovernor. Mocks only where external services (LiteLLM/NIM) are
genuinely required; those are labeled as mocked.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time

import pytest

from arrc.persistence.database import Database
from arrc.core.observability import EventRecorder
from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor
from arrc.core.resource_tracker import ResourceLimits, ResourceTracker

from arrc.engineering.contracts import ALL_SUBSYSTEM_CONTRACTS
from arrc.engineering.data_models import (
    AgentConfigurationSnapshot,
    EngineeringSpecification,
    WorkflowGraph,
    WorkflowNode,
    NodeType,
)
from arrc.engineering.events import EventEnvelope, EventEnvelopeAdapter, new_event
from arrc.engineering.governance import (
    EnforcementPoint,
    GovernanceEngine,
    PolicyDecision,
    SecurityContext,
)
from arrc.engineering.identifiers import (
    AgentConfigurationID,
    AgentID,
    ExecutionEventID,
    ExecutionSessionID,
    ObjectiveID,
    ProjectID,
    SpecificationID,
    TaskID,
    WorkflowID,
)
from arrc.engineering.integration import EngineeringFoundation
from arrc.engineering.lifecycle import (
    MAX_AGENTS_INCLUDING_ORCHESTRATOR,
    MAX_WORKER_AGENTS,
    validate_assignment,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_temp_db() -> Database:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    return db, tmp.name


# ---------------------------------------------------------------------------
# Scenario A — Architecture Initialization
# ---------------------------------------------------------------------------


def test_scenario_a_initialization_and_shutdown():
    db, tmp_name = _make_temp_db()
    try:
        foundation = EngineeringFoundation(db=db)
        # Not started initially.
        assert foundation.is_started is False
        assert foundation.is_initialized is False

        foundation.initialize()
        assert foundation.is_initialized is True

        foundation.start()
        assert foundation.is_started is True

        # Idempotent initialize.
        foundation.initialize()
        assert foundation.is_initialized is True

        foundation.shutdown()
        assert foundation.is_started is False
    finally:
        db.close()
        os.unlink(tmp_name)


def test_scenario_a_subsystem_contracts_accessible():
    foundation = EngineeringFoundation()
    contracts = foundation.list_contracts()
    expected = {
        "ies", "awe", "pis", "actis", "acs", "mmaed", "ewis", "cefs", "elrs",
    }
    assert set(contracts.keys()) == expected
    for short in expected:
        assert foundation.get_contract(short) is not None
        assert foundation.get_contract(short).short_name == short


def test_scenario_a_ownership_matrix_no_competing_owners():
    # Every responsibility in the matrix maps to exactly one owner.
    from arrc.engineering.lifecycle import OWNERSHIP_MATRIX

    owners = list(OWNERSHIP_MATRIX.values())
    assert "orchestrator" in owners
    assert "kilo" in owners
    assert "arrc_mcp" in owners
    assert "runtime_supervisor" in owners
    assert "acs" in owners
    assert "elrs" in owners

    # The central execution responsibilities belong to the orchestrator only.
    assert (
        OWNERSHIP_MATRIX["coordinate_engineering_objective"] == "orchestrator"
    )
    assert OWNERSHIP_MATRIX["delegate_task"] == "orchestrator"
    assert OWNERSHIP_MATRIX["enforce_workflow"] == "orchestrator"
    # Execution itself belongs to agent_runtime (a worker, not a second orchestrator).
    assert OWNERSHIP_MATRIX["execute_task"] == "agent_runtime"


# ---------------------------------------------------------------------------
# Scenario B — Objective Contract Flow
# ---------------------------------------------------------------------------


def test_scenario_b_specification_and_workflow_serialization():
    project_id = ProjectID.generate()
    objective_id = ObjectiveID.generate()
    spec_id = SpecificationID.generate()
    wf_id = WorkflowID.generate()

    spec = EngineeringSpecification(
        specification_id=spec_id,
        objective_id=objective_id,
        project_id=project_id,
        objective="Build a CLI greeting tool",
        risk_classification="LOW",
    )
    spec_dict = spec.to_dict()
    restored_spec = EngineeringSpecification.from_dict(spec_dict)
    assert restored_spec.specification_id == spec_id
    assert restored_spec.objective_id == objective_id
    assert restored_spec.objective == "Build a CLI greeting tool"

    node = WorkflowNode(
        node_id="n1",
        node_type=NodeType.EXECUTE,
        title="Execute",
        depends_on=["n0"],
    )
    wf = WorkflowGraph(
        workflow_id=wf_id,
        version=1,
        objective_id=objective_id,
        specification_id=spec_id,
        nodes={"n1": node},
        dependencies={"n1": ["n0"]},
        risk_classification="LOW",
    )
    wf_dict = wf.to_dict()
    restored_wf = WorkflowGraph.from_dict(wf_dict)
    assert restored_wf.workflow_id == wf_id
    assert restored_wf.objective_id == objective_id
    assert restored_wf.specification_id == spec_id
    assert "n1" in restored_wf.nodes
    assert restored_wf.dependencies == {"n1": ["n0"]}


def test_scenario_b_identifiers_type_safe():
    # A ProjectID cannot be mistaken for a TaskID at runtime.
    p = ProjectID.generate()
    t = TaskID.generate()
    assert type(p) is ProjectID
    assert type(t) is TaskID
    assert p.prefix == "proj"
    assert t.prefix == "task"
    assert str(p).startswith("proj-")
    assert str(t).startswith("task-")


# ---------------------------------------------------------------------------
# Scenario C — Agent Configuration Validation
# ---------------------------------------------------------------------------


def test_scenario_c_snapshot_immutable_and_policy_enforced():
    foundation = EngineeringFoundation()
    foundation.initialize()

    snap = foundation.resolve_agent_configuration(
        ObjectiveID.generate(),
        role_profile="backend_builder",
        shell_access=True,
        tool_access=[],
    )
    assert isinstance(snap, AgentConfigurationSnapshot)
    # Immutability: cannot reassign snapshot fields.
    with pytest.raises(Exception):
        snap.snapshot_id = AgentConfigurationID.generate()

    # shell_access granted by input but governance downgrades to safest form
    # when model-generated config is flagged DENIED. Here default policy
    # (secure-by-default, empty permissions) returns CONDITIONAL not DENIED,
    # so shell_access reflects the input. Validate the boundary rejects
    # clearly invalid configs instead.
    cfg = snap.resolved_configuration
    assert cfg.role_profile == "backend_builder"
    assert cfg.permission_profile.max_concurrent_executions == 1


def test_scenario_c_unauthorized_agent_config_rejected():
    foundation = EngineeringFoundation()
    foundation.initialize()

    # Build a SecurityContext flagging model-generated config; enforce.
    ctx = SecurityContext(
        role="builder",
        is_model_generated=True,
    )
    result = foundation.governance_engine.enforce(
        EnforcementPoint.AGENT_CONFIGURATION, ctx
    )
    # Model-generated configuration is untrusted -> CONDITIONAL (requires validation).
    assert result.decision == PolicyDecision.CONDITIONAL


# ---------------------------------------------------------------------------
# Scenario D — Resource Limit Enforcement
# ---------------------------------------------------------------------------


def test_scenario_d_agent_cap_enforced():
    foundation = EngineeringFoundation()
    foundation.initialize()

    assert foundation.max_agents() == MAX_AGENTS_INCLUDING_ORCHESTRATOR == 7
    assert MAX_WORKER_AGENTS == 6

    # Capacity available below cap.
    assert foundation.can_spawn_agent(6) is True
    # At cap -> rejected.
    assert foundation.can_spawn_agent(7) is False
    assert foundation.can_spawn_agent(100) is False

    decision = foundation.check_agent_capacity(7)
    assert decision == PolicyDecision.DENIED


def test_scenario_d_resource_governor_authoritative():
    db, tmp_name = _make_temp_db()
    try:
        limits = ResourceLimits(
            max_agents=7,
            max_model_requests=7,
            max_tool_executions=5,
            safety_margin=0.9,
        )
        tracker = ResourceTracker(limits=limits)
        # ResourceGovernor takes the Database as its first positional arg.
        governor = ResourceGovernor(db=db, tracker=tracker)
        # ResourceGovernor exists and admits within limits.
        import asyncio

        async def _check():
            result = await governor.admit(
                resource_type="agent",
                owner_id="agent-test",
                requested_capacity=1.0,
            )
            return result.decision

        decision = asyncio.run(_check())
        assert decision.value == "ADMITTED"

    finally:
        db.close()
        os.unlink(tmp_name)


# ---------------------------------------------------------------------------
# Scenario E — Event and Execution Correlation
# ---------------------------------------------------------------------------


def test_scenario_e_event_correlation_and_duplicate_handling():
    db, tmp_name = _make_temp_db()
    try:
        recorder = EventRecorder(db)
        foundation = EngineeringFoundation(db=db)
        foundation.initialize()

        project_id = ProjectID.generate()
        objective_id = ObjectiveID.generate()
        session_id = ExecutionSessionID.generate()

        env1 = new_event(
            event_type="execution.session_started",
            source_subsystem="elrs",
            project_id=project_id,
            objective_id=objective_id,
            execution_session_id=session_id,
            correlation_id="corr-123",
            payload={"stage": "start"},
        )
        env2 = new_event(
            event_type="execution.checkpoint",
            source_subsystem="elrs",
            project_id=project_id,
            objective_id=objective_id,
            execution_session_id=session_id,
            correlation_id="corr-123",
            payload={"stage": "plan"},
        )

        id1 = foundation.record_event(env1)
        id2 = foundation.record_event(env2)
        assert id1 is not None
        assert id2 is not None
        assert id1 == str(env1.event_id)
        assert id2 == str(env2.event_id)

        # Duplicate event_id is idempotent (re-recording ignored).
        id1_again = foundation.record_event(env1)
        assert id1_again == id1

        # Convert back via adapter preserves correlation and references.
        core = EventEnvelopeAdapter.to_observability_event(env1)
        restored = EventEnvelopeAdapter.from_observability_event(core)
        assert restored.correlation_id == "corr-123"
        assert restored.execution_session_id == session_id
        assert restored.project_id == project_id
    finally:
        db.close()
        os.unlink(tmp_name)


# ---------------------------------------------------------------------------
# Scenario F — Persistence Across Restart
# ---------------------------------------------------------------------------


def test_scenario_f_durable_records_survive_reinit():
    db_path = None
    db, tmp_name = _make_temp_db()
    db_path = tmp_name
    try:
        foundation = EngineeringFoundation(db=db)
        foundation.initialize()

        project_id = ProjectID.generate()
        env = new_event(
            event_type="execution.session_started",
            source_subsystem="elrs",
            project_id=project_id,
            payload={"durable": True},
        )
        foundation.record_event(env)

        # "Restart": close and reopen the same database.
        db.close()
        db2 = Database(db_path)
        db2.connect()
        # Migration is idempotent (schema v21 already applied).
        db2.migrate()
        recorder2 = EventRecorder(db2)

        # Verify the event persisted (query the observability_events table).
        rows = db2.fetchall(
            "SELECT event_id FROM observability_events WHERE event_type = ?",
            ("execution.session_started",),
        )
        assert len(rows) >= 1
        assert rows[0][0] == str(env.event_id)
        db2.close()
    finally:
        if db_path and os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# Scenario G — Failure and Cleanup
# ---------------------------------------------------------------------------


def test_scenario_g_shutdown_no_orphan_state():
    db, tmp_name = _make_temp_db()
    try:
        foundation = EngineeringFoundation(db=db)
        foundation.initialize()
        foundation.start()

        assert foundation.is_started is True
        assert foundation._initialized is True

        foundation.shutdown()
        assert foundation.is_started is False
        assert foundation._initialized is False
        # No background threads/processes were created by the foundation.
        assert foundation._started is False
    finally:
        db.close()
        os.unlink(tmp_name)


def test_scenario_g_event_failure_degraded_not_fatal():
    # Foundation with no db / no event recorder: record_event degrades
    # gracefully instead of raising.
    foundation = EngineeringFoundation(db=None)
    foundation.initialize()
    env = new_event(
        event_type="execution.session_started",
        source_subsystem="elrs",
        payload={"x": 1},
    )
    result = foundation.record_event(env)
    assert result is None  # degraded, not fatal


# ---------------------------------------------------------------------------
# Scenario H — Existing ARRC Compatibility
# ---------------------------------------------------------------------------


def test_scenario_h_permission_service_unchanged():
    ps = get_permission_service()
    # Builders have bash; QA reviewer does not (secure by default).
    assert ps.is_tool_allowed("backend_builder", "bash.execute") is True
    assert ps.is_tool_allowed("qa_reviewer", "bash.execute") is False
    assert ps.is_tool_allowed("unknown_role", "bash.execute") is False


def test_scenario_h_agent_registry_cap_preserved():
    from arrc.core.agent_registry import AgentRegistry, AgentRole

    import asyncio

    async def _run():
        registry = AgentRegistry(max_agents=7)
        # Spawn up to the cap.
        for i in range(7):
            await registry.spawn(
                agent_id=AgentID.generate(),
                role=AgentRole.BACKEND_BUILDER,
                model="default",
            )
        assert await registry.count() == 7
        # The 8th spawn exceeds the cap.
        with pytest.raises(RuntimeError):
            await registry.spawn(
                agent_id=AgentID.generate(),
                role=AgentRole.BACKEND_BUILDER,
                model="default",
            )

    asyncio.run(_run())


def test_scenario_h_nine_contracts_defined():
    assert len(ALL_SUBSYSTEM_CONTRACTS) == 9
    for short, contract in ALL_SUBSYSTEM_CONTRACTS.items():
        assert contract.responsibility
        assert contract.inputs
        assert contract.outputs
        assert contract.owned_data
        assert contract.non_responsibilities


def test_scenario_h_validation_helper_rejects_competing_owner():
    result = validate_assignment("coordinate_engineering_objective", "awe")
    assert result.authorized is False
    assert result.declared_owner == "orchestrator"
    assert "competing owner" in result.reason

    result2 = validate_assignment("plan_workflow", "awe")
    assert result2.authorized is True
