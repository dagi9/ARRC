"""Milestone 9 — Full Integration & Hardening tests.

End-to-end test that ties all milestones together:
- Multiple concurrent agents with same role
- Seven-agent hard limit
- LiteLLM model routing (mock)
- NVIDIA NIM failure simulation
- Redis restart and recovery
- SQLite recovery
- Bash execution
- Modular MCP
- PSE proposal workflow
- Dashboard/backend communication
- Agent delegation
- Independent QA
- System startup and shutdown
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
from arrc.core.config import ARRCConfig, ResourceConfig, LiteLLMConfig, RedisConfig, NIMConfig
from arrc.core.delegation import DelegationTracker
from arrc.core.gateway_client import GatewayClient, ModelError
from arrc.core.model_router import ModelRouter
from arrc.core.orchestrator import Orchestrator
from arrc.core.qa_reviewer import QAReviewer
from arrc.core.task import Task, TaskStatus, TaskPriority
from arrc.persistence.database import Database, init_db, close_db
from arrc.persistence.redis_coordination import RedisCoordination
from arrc.mcp.modular_server import ModularMCP, CapabilityManifest, BASH_TOOL_DEFINITION
from arrc.mcp.pse_server import PSEServer, ProposalStatus


# ------------------------------------------------------------------
# Mock LiteLLM server for integration
# ------------------------------------------------------------------

class MockLiteLLMHandler:
    """Simple in-memory mock for testing - no HTTP server needed."""
    responses: dict = {}
    fail_next: bool = False
    rate_limit_next: bool = False
    call_count: int = 0


async def test_seven_agent_hard_limit():
    """Test that 7 is the absolute maximum number of concurrent agents."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    config = ARRCConfig(resources=ResourceConfig(max_agents=7))
    orch = Orchestrator(config=config, db=db)

    # Spawn 7 agents (including orchestrator role counts as one)
    spawned = []
    for i in range(7):
        try:
            agent = await orch.registry.spawn(
                agent_id=f"agent-{i}",
                role=AgentRole.BACKEND_BUILDER,
                model="nim/llama-3.1-8b-instruct",
            )
            spawned.append(agent)
        except RuntimeError as exc:
            print(f"  Agent {i} rejected: {exc}")
            break

    assert len(spawned) == 7, f"Expected 7 agents, got {len(spawned)}"

    # 8th agent should be rejected
    stats = await orch.registry.stats()
    assert stats["available"] == 0, f"Expected 0 available slots, got {stats['available']}"

    try:
        await orch.registry.spawn(
            agent_id="agent-overflow",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/llama-3.1-8b-instruct",
        )
        assert False, "Should have raised RuntimeError for 8th agent"
    except RuntimeError:
        pass  # Expected

    # Remove one and verify slot opens
    await orch.registry.remove("agent-0")
    stats = await orch.registry.stats()
    assert stats["available"] == 1

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_seven_agent_hard_limit")


async def test_same_role_concurrent_agents():
    """Test two agents with the same role operating concurrently."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    config = ARRCConfig()
    orch = Orchestrator(config=config, db=db)
    await orch.start()

    # Spawn two backend builders
    a1 = await orch.registry.spawn("builder-1", AgentRole.BACKEND_BUILDER, "nim/llama-3.1-8b-instruct")
    a2 = await orch.registry.spawn("builder-2", AgentRole.BACKEND_BUILDER, "nim/llama-3.1-8b-instruct")

    same_role = await orch.registry.list_by_role(AgentRole.BACKEND_BUILDER)
    assert len(same_role) == 2

    # Both should be able to have tasks
    await orch.registry.assign_task("builder-1", "task-1")
    await orch.registry.assign_task("builder-2", "task-2")

    b1 = await orch.registry.get("builder-1")
    b2 = await orch.registry.get("builder-2")
    assert b1.task_id == "task-1"
    assert b2.task_id == "task-2"

    await orch.stop()
    db.close()
    os.unlink(tmp.name)
    print("PASS: test_same_role_concurrent_agents")


# ------------------------------------------------------------------
# Mock LiteLLM server for integration
# ------------------------------------------------------------------

class MockLiteLLMHandler:
    """Simple in-memory mock for testing - no HTTP server needed."""
    responses: dict = {}
    fail_next: bool = False
    rate_limit_next: bool = False
    call_count: int = 0


class MockGatewayClient:
    """Mock GatewayClient that simulates model routing behavior for testing."""

    def __init__(self, fail_models: set | None = None, fail_all: bool = False) -> None:
        self.fail_models = fail_models or set()
        self.fail_all = fail_all
        self.call_log: list[str] = []

    async def chat_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        role: str | None = None,
        correlation_id: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ):
        from arrc.core.gateway_client import ModelResponse
        import time

        self.call_log.append(model_alias)

        if self.fail_all or model_alias in self.fail_models:
            from arrc.core.gateway_client import ModelError
            raise ModelError(
                code="unavailable",
                message=f"Model {model_alias} unavailable",
                retryable=False,
            )

        return ModelResponse(
            content=f"Response from {model_alias}",
            model=model_alias,
            provider="nim",
            latency_ms=10.0,
            tokens_in=5,
            tokens_out=5,
        )

    async def health_check(self, model_alias: str) -> bool:
        return model_alias not in self.fail_models and not self.fail_all


async def test_litellm_routing_with_fallback():
    """Test LiteLLM model routing with fallback chain - actually verifies fallback behavior."""
    from arrc.core.gateway_client import GatewayClient, ModelError

    # Primary model fails, fallback succeeds
    client = MockGatewayClient(fail_models={"nim/llama-3.1-8b-instruct"})
    router = ModelRouter(
        client=client,
        role_model_map={
            "orchestrator": "nim/llama-3.1-8b-instruct",
            "qa_reviewer": "nim/nemotron-mini-4b-instruct",
        },
        fallback_map={
            "orchestrator": ["nim/nemotron-mini-4b-instruct"],
            "qa_reviewer": ["nim/llama-3.1-8b-instruct"],
        },
    )

    # Verify role-to-model mapping
    assert router.get_model_for_role("orchestrator") == "nim/llama-3.1-8b-instruct"
    assert router.get_model_for_role("qa_reviewer") == "nim/nemotron-mini-4b-instruct"
    assert router.get_fallbacks("orchestrator") == ["nim/nemotron-mini-4b-instruct"]
    assert router.get_fallbacks("qa_reviewer") == ["nim/llama-3.1-8b-instruct"]
    assert router.get_fallbacks("nonexistent") == []

    # Verify fallback: orchestrator primary fails, falls back to nemotron
    response = await router.chat_completion_with_role(
        role="orchestrator",
        messages=[{"role": "user", "content": "test"}],
    )
    assert response.model == "nim/nemotron-mini-4b-instruct"
    assert "nim/llama-3.1-8b-instruct" in client.call_log
    assert "nim/nemotron-mini-4b-instruct" in client.call_log

    # Verify qa_reviewer uses primary (no failure)
    client2 = MockGatewayClient()
    router2 = ModelRouter(
        client=client2,
        role_model_map={"qa_reviewer": "nim/nemotron-mini-4b-instruct"},
        fallback_map={"qa_reviewer": ["nim/llama-3.1-8b-instruct"]},
    )
    response2 = await router2.chat_completion_with_role(
        role="qa_reviewer",
        messages=[{"role": "user", "content": "test"}],
    )
    assert response2.model == "nim/nemotron-mini-4b-instruct"

    # Verify all models fail -> RuntimeError
    client3 = MockGatewayClient(fail_all=True)
    router3 = ModelRouter(
        client=client3,
        role_model_map={"orchestrator": "nim/llama-3.1-8b-instruct"},
        fallback_map={"orchestrator": ["nim/nemotron-mini-4b-instruct"]},
    )
    try:
        await router3.chat_completion_with_role(
            role="orchestrator",
            messages=[{"role": "user", "content": "test"}],
        )
        assert False, "Should have raised RuntimeError when all models fail"
    except ModelError as exc:
        assert "All models failed" in exc.message

    print("PASS: test_litellm_routing_with_fallback")


async def test_redis_restart_and_sqlite_recovery():
    """Test that Redis failure doesn't destroy durable SQLite records."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Write durable records to SQLite
    db.execute(
        """INSERT INTO agents (agent_id, role, model, status, task_id, resource_allocation)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("agent-durable", "researcher", "nim/llama-3.1-8b-instruct", "idle", None, '{"model": "nim/llama-3.1-8b-instruct"}'),
    )
    db.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority, correlation_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("task-durable", "Durable task", "Test", "pending", 50, "corr-durable"),
    )
    db.commit()

    # Simulate Redis being unavailable
    coord = RedisCoordination(host="nonexistent", port=9999)
    try:
        await coord.connect()
        assert False, "Should have failed to connect"
    except Exception:
        pass  # Expected - Redis is down

    # SQLite records are still intact
    row = db.fetchone("SELECT * FROM agents WHERE agent_id=?", ("agent-durable",))
    assert row is not None
    assert row["role"] == "researcher"

    task_row = db.fetchone("SELECT * FROM tasks WHERE task_id=?", ("task-durable",))
    assert task_row is not None
    assert task_row["status"] == "pending"

    # Now connect to real Redis and recover
    real_coord = RedisCoordination()
    await real_coord.connect()
    await real_coord._redis.flushdb()
    await real_coord.recover_from_sqlite(db_path=tmp.name)

    state = await real_coord.get_agent_state("agent-durable")
    assert state is not None
    assert state["role"] == "researcher"

    await real_coord.disconnect()
    db.close()
    os.unlink(tmp.name)
    print("PASS: test_redis_restart_and_sqlite_recovery")


async def test_bash_execution_integration():
    """Test bash execution with real commands."""
    from arrc.bash_exec.executor import BashExecutor

    ex = BashExecutor("agent-integration")

    # Simple command
    r = await ex.execute("echo", ["integration-test"])
    assert r.status == "success"
    assert "integration-test" in r.stdout

    # Command with args
    r = await ex.execute("printf", ["%s-%s", "hello", "world"])
    assert r.status == "success"
    assert "hello-world" in r.stdout

    # Non-zero exit
    r = await ex.execute("sh", ["-c", "exit 7"])
    assert r.status == "failed"
    assert r.exit_code == 7

    print("PASS: test_bash_execution_integration")


async def test_modular_mcp_integration():
    """Test Modular MCP with bash tool integration."""
    mcp = ModularMCP()

    manifest = CapabilityManifest(
        module_id="integration-bash",
        version="1.0.0",
        description="Integration bash module",
        capabilities=["bash.execute"],
        tool_definitions=[BASH_TOOL_DEFINITION],
        permissions=["bash:run"],
    )
    await mcp.register_module(manifest)
    await mcp.activate_module("integration-bash")

    # Invoke tool with permission
    result = await mcp.invoke_tool(
        module_id="integration-bash",
        tool_name="bash.execute",
        params={"command": "echo", "args": ["mcp-works"]},
        agent_id="agent-integration",
        agent_role="backend_builder",
    )
    assert result["success"] is True

    # Health check
    health = await mcp.health_check("integration-bash")
    assert health == "healthy" or health.value == "healthy"

    print("PASS: test_modular_mcp_integration")


async def test_pse_workflow_integration():
    """Test PSE proposal workflow end-to-end."""
    pse = PSEServer()

    # Report problem
    problem = await pse.report_problem(
        description="Integration test problem",
        evidence={"test": True, "severity": "high"},
        severity="high",
    )

    # Investigate and propose
    proposal = await pse.investigate_and_propose(problem.problem_id)
    assert proposal is not None
    assert len(proposal.alternatives) >= 3
    assert proposal.status == ProposalStatus.PROPOSED

    # Evaluate
    evaluation = await pse.evaluate_proposal(proposal.proposal_id)
    assert evaluation is not None
    assert proposal.status == ProposalStatus.EVALUATED

    # Approve
    success = await pse.approve_proposal(proposal.proposal_id, approver="integration-test-user")
    assert success is True
    assert proposal.status == ProposalStatus.APPROVED

    print("PASS: test_pse_workflow_integration")


async def test_independent_qa_rejection():
    """Test that independent QA can reject incorrect implementations."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    config = ARRCConfig()
    orch = Orchestrator(config=config, db=db)

    # Create a mock model router that returns "REJECTED" for QA reviews
    rejecting_client = MockGatewayClient()
    rejecting_client.call_log = []  # ensure clean

    # Override chat_completion to always return REJECTED content for QA
    async def rejected_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        role: str | None = None,
        correlation_id: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ):
        from arrc.core.gateway_client import ModelResponse
        return ModelResponse(
            content="REJECTED: The implementation has critical security issues.",
            model=model_alias,
            provider="nim",
            latency_ms=10.0,
        )

    rejecting_client.chat_completion = rejected_completion.__get__(rejecting_client, MockGatewayClient)

    router = ModelRouter(
        client=rejecting_client,
        role_model_map={"qa_reviewer": "nim/nemotron-mini-4b-instruct"},
        fallback_map={},
    )

    orch.set_model_router(router)

    # Create a task and delegate it
    task = await orch.create_task(
        title="QA rejection test",
        description="Test that QA can reject",
        role_required="backend_builder",
    )
    await orch._schedule_pending()

    # Wait for execution + QA
    await asyncio.sleep(5.0)

    updated = await orch.get_task(task.task_id)
    assert updated is not None
    # QA should have rejected the task (task status should be REJECTED or RETRY_PENDING due to QA rejection)
    assert updated.status in (TaskStatus.REJECTED, TaskStatus.RETRY_PENDING), f"Expected REJECTED/RETRY_PENDING, got {updated.status}"
    error_msg = updated.error_message or ""
    assert "qa_findings" in error_msg, f"Expected QA findings in error_message, got {error_msg}"
    print("PASS: test_independent_qa_rejection (QA rejected the task)")

    db.close()
    os.unlink(tmp.name)


async def test_delegation_enforcement():
    """Test that orchestrator delegates rather than implementing everything."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    config = ARRCConfig()
    orch = Orchestrator(config=config, db=db)
    await orch.start()
    await orch.registry.spawn("orch-1", AgentRole.ORCHESTRATOR, "nim/llama-3.1-8b-instruct")

    # Create multiple tasks
    for i in range(3):
        await orch.create_task(
            title=f"Delegated task {i}",
            description=f"Task {i} for delegation testing",
            role_required="backend_builder",
            priority=int(TaskPriority.NORMAL),
        )

    # Run scheduling
    await orch._schedule_pending()
    await asyncio.sleep(4.0)  # Wait for execution

    stats = await orch.stats()
    # Orchestrator should have delegated tasks, not executed them itself
    assert stats["orchestrator"]["tasks_delegated"] >= 1
    # Tasks should have been processed (not all pending)
    non_pending = [t for t in await orch.list_tasks() if t.status != TaskStatus.PENDING]
    assert len(non_pending) >= 1, f"Expected at least one non-pending task, got {[t.status for t in await orch.list_tasks()]}"
    assert stats["delegation"]["orchestrator_executed_tasks"] == 0

    await orch.stop()
    db.close()
    os.unlink(tmp.name)
    print("PASS: test_delegation_enforcement")


async def main():
    print("=" * 60)
    print("Milestone 9 — Full Integration & Hardening Tests")
    print("=" * 60)

    await test_seven_agent_hard_limit()
    await test_same_role_concurrent_agents()
    await test_litellm_routing_with_fallback()
    await test_redis_restart_and_sqlite_recovery()
    await test_bash_execution_integration()
    await test_modular_mcp_integration()
    await test_pse_workflow_integration()
    await test_independent_qa_rejection()
    await test_delegation_enforcement()

    print()
    print("=" * 60)
    print("All Milestone 9 integration tests passed.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
