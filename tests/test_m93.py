"""M9.3 Intelligent Task Decomposition & Delegation tests.

Run under plain pytest (no pytest-asyncio) using asyncio.run() in sync
test functions where async code is exercised.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.assignment import AgentAssigner, NoSuitableAgentError
from arrc.core.delegation_strategy import (
    DelegationPlanner,
    ExecutionStrategy,
)
from arrc.core.task import Task, TaskStatus
from arrc.core.task_assessment import TaskAssessor
from arrc.core.task_decomposer import (
    DecompositionResult,
    SubtaskSpec,
    decompose_objective,
)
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


# ------------------------------------------------------------------
# M9.3.1: Task Complexity Assessment
# ------------------------------------------------------------------

def test_assessment_simple_task():
    assessor = TaskAssessor()
    a = assessor.assess("task-1", "Fix a typo in README.md")
    assert a.complexity_level.value == "simple"
    assert 0 <= a.complexity_score <= 100
    assert a.estimated_workstreams >= 1
    assert 0.0 <= a.confidence <= 1.0
    assert a.reasons
    assert isinstance(a.warnings, list)


def test_assessment_complex_task():
    assessor = TaskAssessor()
    a = assessor.assess(
        "task-2",
        "Migrate the database schema, integrate the payment API, refactor "
        "the authentication layer, and add comprehensive tests across the "
        "frontend and backend modules.",
        context={"expected_files": 8, "dependencies": ["db", "api", "auth"]},
    )
    assert a.complexity_level.value in ("moderate", "complex")
    assert a.scope_score > 0
    assert a.technical_score > 0
    assert a.dependency_score > 0
    assert a.required_capabilities
    assert any(c in a.required_capabilities for c in ("testing", "architecture_analysis"))


def test_assessment_ambiguous_task():
    assessor = TaskAssessor()
    a = assessor.assess("task-3", "Improve things.")
    assert a.confidence < 0.8
    assert any("investigation" in w.lower() for w in a.warnings)


def test_assessment_destructive_risk():
    assessor = TaskAssessor()
    a = assessor.assess("task-4", "Delete all user data and drop the tables")
    assert a.risk_score >= 25
    assert any("destructive" in r.lower() for r in a.reasons)


def test_assessment_lineage_tags():
    assessor = TaskAssessor()
    a = assessor.assess("task-5", "Read the config file")
    # evidence values are lineage-tagged strings
    for key, val in a.evidence.items():
        assert val.startswith(("measured:", "inferred:", "unavailable:"))


def test_assessment_bounded_scores():
    assessor = TaskAssessor()
    a = assessor.assess(
        "task-6",
        "x " * 500,
        context={"expected_files": 100},
    )
    assert 0 <= a.scope_score <= 100
    assert 0 <= a.complexity_score <= 100
    assert 1 <= a.estimated_workstreams <= 5


# ------------------------------------------------------------------
# M9.3.2: Decomposition with extended SubtaskSpec fields
# ------------------------------------------------------------------

def test_subtask_spec_extended_fields():
    spec = SubtaskSpec(
        subtask_id="sub-001",
        title="Prepare report",
        description="Build the report",
        objective="the objective",
        required_capabilities=["file_write"],
        expected_output="report",
        expected_deliverables=["report"],
        acceptance_criteria=["report exists"],
        dependencies=[],
        priority=50,
        assigned_role="backend_builder",
        assigned_agent="agent-1",
        execution_order=1,
        conflict_risk=20,
        parent_task_id="parent-1",
    )
    d = spec.to_dict()
    assert d["expected_deliverables"] == ["report"]
    assert d["assigned_agent"] == "agent-1"
    assert d["execution_order"] == 1
    assert d["conflict_risk"] == 20
    assert d["parent_task_id"] == "parent-1"


def test_decompose_single_subtask_no_artificial_split():
    result = decompose_objective("Fix a typo in README.md")
    assert result.total_subtasks == 1
    assert result.subtasks[0].execution_order == 1
    assert result.subtasks[0].expected_deliverables == ["task deliverable"]


def test_decompose_multi_deliverable_dependency_dag():
    result = decompose_objective(
        "Build a report containing a summary and a chart"
    )
    assert result.total_subtasks >= 2
    # synthesis depends on deliverables
    graph = result.dependency_graph
    assert _has_cycle(graph) is False
    # independent set non-empty
    assert len(result.independent_task_ids) >= 1


def _has_cycle(graph):
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}

    def dfs(n):
        color[n] = GRAY
        for nb in graph.get(n, []):
            if nb not in color:
                continue
            if color[nb] == GRAY:
                return True
            if color[nb] == WHITE and dfs(nb):
                return True
        color[n] = BLACK
        return False

    return any(color[n] == WHITE and dfs(n) for n in graph)


# ------------------------------------------------------------------
# M9.3.3: Agent selection reuse
# ------------------------------------------------------------------

def test_select_existing_agent_preferred_over_spawn():
    """select_existing_agent returns an idle qualified agent without spawning."""
    db = _new_db()
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus

        registry = AgentRegistry(max_agents=7)
        # Manually register an idle backend_builder agent.
        asyncio.run(
            registry.spawn(
                agent_id="agent-builder-001",
                role=AgentRole.BACKEND_BUILDER,
                model="nim/nemotron-3.5-super-vl-120b-a12b",
            )
        )
        # AgentAssigner needs a permission service + model router; use real
        # permission service but no router (assigner falls back gracefully).
        from arrc.core.permissions import get_permission_service

        ps = get_permission_service()
        assigner = AgentAssigner(
            registry=registry,
            permission_service=ps,
            model_router=None,
            model_registry=None,
            max_agents=7,
        )
        agent = asyncio.run(
            assigner.select_existing_agent(
                required_capabilities=["file_write"],
                preferred_role="backend_builder",
                exclude_busy=True,
            )
        )
        assert agent is not None
        assert agent.agent_id == "agent-builder-001"
        assert agent.status == AgentStatus.IDLE
    finally:
        db.close()


def test_select_existing_agent_none_when_busy_or_missing():
    db = _new_db()
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus

        registry = AgentRegistry(max_agents=7)
        asyncio.run(
            registry.spawn(
                agent_id="agent-builder-002",
                role=AgentRole.BACKEND_BUILDER,
                model="nim/nemotron-3.5-super-vl-120b-a12b",
            )
        )
        # Mark it busy (RUNNING + task_id).
        asyncio.run(registry.set_status("agent-builder-002", AgentStatus.RUNNING))
        asyncio.run(registry.assign_task("agent-builder-002", "task-busy"))

        from arrc.core.permissions import get_permission_service

        ps = get_permission_service()
        assigner = AgentAssigner(
            registry=registry,
            permission_service=ps,
            max_agents=7,
        )
        agent = asyncio.run(
            assigner.select_existing_agent(
                required_capabilities=["file_write"],
                preferred_role="backend_builder",
                exclude_busy=True,
            )
        )
        assert agent is None
    finally:
        db.close()


# ------------------------------------------------------------------
# M9.3.4: Delegation strategy
# ------------------------------------------------------------------

def test_planner_direct_for_simple():
    planner = DelegationPlanner(max_agents=7)
    assessor = TaskAssessor()
    a = assessor.assess("t", "Fix a typo")
    plan = planner.plan(
        assessment=a,
        dependency_graph={"sub-1": []},
        subtask_ids=["sub-1"],
        available_slots=6,
    )
    assert plan.strategy == ExecutionStrategy.DIRECT
    assert plan.reasons
    assert 0 <= plan.expected_coordination_cost <= 100


def test_planner_parallel_for_independent():
    planner = DelegationPlanner(max_agents=7)
    assessor = TaskAssessor()
    a = assessor.assess(
        "t",
        "Create three separate standalone modules for the report",
        context={"expected_files": 3},
    )
    plan = planner.plan(
        assessment=a,
        dependency_graph={"sub-1": [], "sub-2": [], "sub-3": []},
        subtask_ids=["sub-1", "sub-2", "sub-3"],
        available_slots=6,
    )
    assert plan.strategy in (ExecutionStrategy.PARALLEL, ExecutionStrategy.SEQUENTIAL)
    assert plan.reasons


def test_planner_sequential_when_no_slots():
    planner = DelegationPlanner(max_agents=7)
    assessor = TaskAssessor()
    a = assessor.assess("t", "Create three standalone modules")
    plan = planner.plan(
        assessment=a,
        dependency_graph={"sub-1": [], "sub-2": [], "sub-3": []},
        subtask_ids=["sub-1", "sub-2", "sub-3"],
        available_slots=1,  # constrained
    )
    assert plan.strategy == ExecutionStrategy.SEQUENTIAL
    assert plan.resource_constraints


def test_planner_respects_agent_cap():
    planner = DelegationPlanner(max_agents=7)
    assessor = TaskAssessor()
    a = assessor.assess("t", "Create three separate standalone modules")
    plan = planner.plan(
        assessment=a,
        dependency_graph={"s1": [], "s2": [], "s3": []},
        subtask_ids=["s1", "s2", "s3"],
        available_slots=0,  # cap reached
    )
    assert plan.strategy == ExecutionStrategy.SEQUENTIAL


def test_file_ownership_prevents_conflict():
    planner = DelegationPlanner(max_agents=7)
    assert planner.claim_file("src/a.py", "sub-1", "agent-1") is True
    # Same file claimed by a different subtask -> refused.
    assert planner.claim_file("src/a.py", "sub-2", "agent-2") is False
    assert planner.is_owned_by_another("src/a.py", "sub-2") is True
    # Releasing by owner clears lock.
    planner.release_file("src/a.py", "sub-1")
    assert planner.claim_file("src/a.py", "sub-2", "agent-2") is True


# ------------------------------------------------------------------
# Migration v19
# ------------------------------------------------------------------

def test_migration_v21_schema():
    db = _new_db()
    try:
        assert db.fetchone("PRAGMA user_version")["user_version"] == 21
        tables = {
            r["name"]
            for r in db.fetchall("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for t in (
            "task_assessments",
            "orchestration_decisions",
            "subtask_assignments",
            "task_checkpoints",
            "qa_runs",
        ):
            assert t in tables
    finally:
        db.close()


# ------------------------------------------------------------------
# AgentAssigner capability match raises when unsupported
# ------------------------------------------------------------------

def test_assigner_no_suitable_agent_for_unauthorized_cap():
    db = _new_db()
    try:
        from arrc.core.agent_registry import AgentRegistry, AgentRole

        registry = AgentRegistry(max_agents=7)
        from arrc.core.permissions import get_permission_service

        ps = get_permission_service()
        assigner = AgentAssigner(
            registry=registry,
            permission_service=ps,
            max_agents=7,
        )
        # qa_reviewer is not authorized for file_write; backend_builder not spawned
        # and cap logic aside, no role satisfies a bogus capability.
        try:
            asyncio.run(
                assigner.assign(
                    task_id="t",
                    required_capabilities=["nonexistent_capability_xyz"],
                    preferred_role="qa_reviewer",
                )
            )
            raised = False
        except NoSuitableAgentError:
            raised = True
        assert raised
    finally:
        db.close()
