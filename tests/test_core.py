"""Tests for ARRC Core (Milestone 1).

These tests verify the orchestrator starts independently, the 7-agent
cap is enforced, delegation works, and the orchestrator delegates
rather than implementing everything itself.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

# Ensure arrc package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
from arrc.core.config import load_config, ARRCConfig
from arrc.core.delegation import DelegationTracker
from arrc.core.orchestrator import Orchestrator
from arrc.core.task import Task, TaskPriority, TaskStatus
from arrc.persistence.database import Database, init_db, close_db


async def test_agent_registry_cap():
    """7-agent hard cap is enforced."""
    reg = AgentRegistry(max_agents=3)
    assert await reg.can_spawn() is True

    agents = []
    for i in range(3):
        a = await reg.spawn(
            agent_id=f"agent-{i}",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/llama-3.1-8b-instruct",
        )
        agents.append(a)
    assert await reg.can_spawn() is False

    try:
        await reg.spawn(
            agent_id="agent-overflow",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/llama-3.1-8b-instruct",
        )
        assert False, "Should have raised RuntimeError"
    except RuntimeError:
        pass

    # Remove one, should be able to spawn again
    await reg.remove("agent-0")
    assert await reg.can_spawn() is True
    print("PASS: test_agent_registry_cap")


async def test_agent_role_counts():
    """Role-specific counts are tracked correctly."""
    reg = AgentRegistry(max_agents=7)
    await reg.spawn("a1", AgentRole.FRONTEND_BUILDER, "m1")
    await reg.spawn("a2", AgentRole.FRONTEND_BUILDER, "m1")
    await reg.spawn("a3", AgentRole.BACKEND_BUILDER, "m2")

    stats = await reg.stats()
    assert stats["by_role"]["frontend_builder"] == 2
    assert stats["by_role"]["backend_builder"] == 1
    assert stats["total"] == 3
    assert stats["available"] == 4
    print("PASS: test_agent_role_counts")


async def test_delegation_metrics():
    """Delegation tracker records events correctly."""
    tracker = DelegationTracker()
    tracker.record_delegation("task-1", "agent-1", "builder")
    tracker.record_completion("task-1", succeeded=True)
    tracker.record_orchestrator_execution("task-2")

    metrics = tracker.get_metrics()
    assert metrics.tasks_delegated == 1
    assert metrics.tasks_completed_by_agents == 1
    assert metrics.orchestrator_executed_tasks == 1
    print("PASS: test_delegation_metrics")


async def test_task_lifecycle():
    """Task transitions through all lifecycle states."""
    task = Task(
        task_id="task-1",
        title="Test task",
        description="A test",
        priority=int(TaskPriority.HIGH),
    )
    assert task.status == TaskStatus.PENDING

    task.transition(TaskStatus.ASSIGNED, changed_by="agent-1")
    assert task.status == TaskStatus.ASSIGNED

    task.transition(TaskStatus.RUNNING, changed_by="agent-1")
    assert task.status == TaskStatus.RUNNING

    task.result = {"output": "done"}
    task.transition(TaskStatus.AWAITING_REVIEW, changed_by="agent-1")
    assert task.status == TaskStatus.AWAITING_REVIEW

    task.transition(TaskStatus.COMPLETED, changed_by="agent-1")
    assert task.status == TaskStatus.COMPLETED
    assert task.completed_at is not None

    d = task.to_dict()
    assert d["task_id"] == "task-1"
    assert d["status"] == "completed"

    t2 = Task.from_dict(d)
    assert t2.status == TaskStatus.COMPLETED
    assert t2.result == {"output": "done"}
    print("PASS: test_task_lifecycle")


async def test_task_transition_validation():
    """Invalid task transitions are rejected."""
    task = Task(task_id="task-1", title="Test")
    assert task.status == TaskStatus.PENDING

    # PENDING -> COMPLETED is invalid
    try:
        task.transition(TaskStatus.COMPLETED, changed_by="agent-1")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass

    # PENDING -> ASSIGNED is valid
    task.transition(TaskStatus.ASSIGNED, changed_by="agent-1")
    assert task.status == TaskStatus.ASSIGNED

    print("PASS: test_task_transition_validation")


async def test_orchestrator_delegates():
    """Orchestrator creates tasks and delegates them (does not implement everything itself)."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    from arrc.core.model_router import ModelRouter
    from arrc.core.gateway_client import GatewayClient
    from arrc.mcp.modular_server import ModularMCP

    orch = Orchestrator(db=db)

    # Set up a minimal mock gateway client and model router
    mock_gateway = GatewayClient(base_url="http://localhost:1", timeout=1.0, max_retries=1)
    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"frontend_builder": "nim/llama-3.1-8b-instruct"},
        fallback_map={},
    )
    orch.set_model_router(router)

    mcp = ModularMCP()
    orch.set_modular_mcp(mcp)

    await orch.registry.spawn(
        agent_id="orchestrator-agent",
        role=AgentRole.ORCHESTRATOR,
        model="nim/llama-3.1-8b-instruct",
    )

    task = await orch.create_task(
        title="Build a frontend component",
        description="Create a React button component",
        role_required="frontend_builder",
    )

    # Before scheduling, task is pending
    assert task.status == TaskStatus.PENDING

    # Run one scheduling iteration
    await orch._schedule_pending()

    # Task should now be assigned (agent slot available)
    tasks = await orch.list_tasks()
    assigned = [t for t in tasks if t.status == TaskStatus.ASSIGNED]
    assert len(assigned) >= 1, f"Expected at least one assigned task, got {[t.status for t in tasks]}"

    stats = await orch.stats()
    assert stats["orchestrator"]["tasks_delegated"] >= 1

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_orchestrator_delegates")


async def test_orchestrator_health():
    """Orchestrator health endpoint returns correct status."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    orch = Orchestrator(db=db)
    health = await orch.health()
    assert health["running"] is False  # not started yet

    await orch.start()
    health = await orch.health()
    assert health["running"] is True

    await orch.stop()
    health = await orch.health()
    assert health["running"] is False

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_orchestrator_health")


async def main():
    print("Running ARRC Core tests (Milestone 1)...")
    await test_agent_registry_cap()
    await test_agent_role_counts()
    await test_delegation_metrics()
    await test_task_lifecycle()
    await test_task_transition_validation()
    await test_orchestrator_delegates()
    await test_orchestrator_health()
    print("All Milestone 1 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
