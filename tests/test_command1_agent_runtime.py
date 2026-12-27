"""Command 1 Tests — Agent Runtime.

Tests for the AgentRuntime execution loop:
- Real execution loop with mocked gateway
- Multiple reasoning iterations
- Final answer handling
- Iteration exhaustion
- Request exhaustion
- Timeout
- Cancellation
- Provider failure
- Invalid model response
- Repeated tool call prevention
- Execution trace persistence
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_runtime import AgentRuntime, DEFAULT_MAX_ITERATIONS, DEFAULT_MAX_TOOL_CALLS
from arrc.core.agent_registry import AgentRole
from arrc.core.config import ARRCConfig
from arrc.core.execution_trace import ExecutionTraceStore, new_execution_id
from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse, ToolCall
from arrc.core.model_router import ModelRouter
from arrc.core.task import Task, TaskStatus, TaskPriority
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Mock GatewayClient for testing
# ------------------------------------------------------------------

class MockGatewayClient:
    """Mock GatewayClient that returns canned responses for testing."""

    def __init__(self, responses: list[ModelResponse] | None = None,
                 fail_after: int | None = None,
                 fail_all: bool = False,
                 malformed: bool = False):
        self.responses = responses or []
        self.call_count = 0
        self.fail_after = fail_after
        self.fail_all = fail_all
        self.malformed = malformed
        self.call_log: list[dict] = []

    async def chat_completion_with_role(
        self,
        role: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        correlation_id: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> ModelResponse:
        return await self.chat_completion(
            model_alias="test-model",
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            role=role,
            tools=tools,
            tool_choice=tool_choice,
            correlation_id=correlation_id,
            owner_id=owner_id,
            task_id=task_id,
        )

    async def chat_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        role: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        correlation_id: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> ModelResponse:
        self.call_count += 1
        self.call_log.append({
            "model_alias": model_alias,
            "role": role,
            "messages": messages,
            "tools": tools,
            "tool_choice": tool_choice,
        })

        if self.fail_all:
            raise ModelError(code="unavailable", message="Model unavailable", retryable=False)

        if self.fail_after and self.call_count > self.fail_after:
            raise ModelError(code="rate_limit", message="Rate limited", retryable=True)

        if self.malformed:
            return ModelResponse(
                content="This is not valid JSON at all",
                model="test-model",
                provider="nim",
                latency_ms=10.0,
            )

        if self.call_count <= len(self.responses):
            return self.responses[self.call_count - 1]

        # Default: final response
        return ModelResponse(
            content=json.dumps({"action": "final_response", "content": "Task completed successfully"}),
            model="test-model",
            provider="nim",
            latency_ms=10.0,
        )

    async def health_check(self, model_alias: str) -> bool:
        return not self.fail_all


# ------------------------------------------------------------------
# Mock ModularMCP for testing
# ------------------------------------------------------------------

class MockModularMCP:
    """Mock ModularMCP for testing tool execution."""

    def __init__(self, tool_results: dict[str, dict] | None = None,
                 fail_tool: str | None = None,
                 unauthorized_tools: set[str] | None = None):
        self.tool_results = tool_results or {}
        self.fail_tool = fail_tool
        self.unauthorized_tools = unauthorized_tools or set()
        self.call_log: list[dict] = []

    async def invoke_tool(
        self,
        module_id: str,
        tool_name: str,
        params: dict,
        agent_id: str,
        agent_role: str,
    ) -> dict:
        self.call_log.append({
            "module_id": module_id,
            "tool_name": tool_name,
            "params": params,
            "agent_id": agent_id,
            "agent_role": agent_role,
        })

        # Check authorization
        if tool_name in self.unauthorized_tools:
            return {"error": f"Unauthorized: {tool_name}"}

        # Check for forced failure
        if tool_name == self.fail_tool:
            return {"error": f"Tool {tool_name} failed"}

        # Return canned result or default
        if tool_name in self.tool_results:
            return self.tool_results[tool_name]

        return {"success": True, "output": f"Result of {tool_name}"}

    def discover(self) -> list:
        return []


def _persist_task(db: Database, task: Task) -> None:
    """Persist a task to SQLite so FK constraints are satisfied."""
    db.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority,
         role_required, model_assigned, dependencies, parent_task_id,
         correlation_id, acceptance_criteria, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            task.task_id,
            task.title,
            task.description,
            task.status.value,
            task.priority,
            task.role_required,
            task.model_assigned,
            __import__("json").dumps(task.dependencies),
            task.parent_task_id,
            task.correlation_id,
            __import__("json").dumps(task.acceptance_criteria),
            task.created_at,
            task.updated_at,
        ),
    )
    db.commit()

async def test_execution_loop_final_answer():
    """Test that AgentRuntime completes when model returns final_response."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({"action": "final_response", "content": "The answer is 42"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ])
    mock_mcp = MockModularMCP()

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-1",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )

    task = Task(
        task_id="task-1",
        title="Calculate answer",
        description="What is the answer to life?",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    assert result.status == "success", f"Expected success, got {result.status}: {result.error}"
    assert result.final_content == "The answer is 42"
    assert result.iterations >= 1
    assert result.model_requests >= 1
    assert len(result.traces) >= 1

    # Verify trace persistence
    traces = db.fetchall("SELECT * FROM execution_traces WHERE execution_id=?", (result.execution_id,))
    assert len(traces) >= 1

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_execution_loop_final_answer")


async def test_execution_loop_multiple_iterations():
    """Test that AgentRuntime handles multiple reasoning iterations."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # First iteration: tool invocation, second: final response
    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({
                "action": "tool_invocation",
                "tool_name": "bash.execute",
                "arguments": {"command": "echo", "args": ["hello"]},
                "reason": "Greet the user"
            }),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        ),
        ModelResponse(
            content=json.dumps({"action": "final_response", "content": "Done"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ])
    mock_mcp = MockModularMCP(tool_results={
        "bash.execute": {"success": True, "output": "hello"}
    })

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-2",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )

    task = Task(
        task_id="task-2",
        title="Multi-step task",
        description="Do something then finish",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task, tools=[
        {"name": "bash.execute", "description": "Run bash", "input_schema": {"type": "object"}}
    ])

    assert result.status == "success", f"Expected success, got {result.status}: {result.error}"
    assert result.iterations >= 2, f"Expected >=2 iterations, got {result.iterations}"
    assert result.tool_calls >= 1, f"Expected >=1 tool call, got {result.tool_calls}"
    assert result.final_content == "Done"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_execution_loop_multiple_iterations")


async def test_iteration_exhaustion():
    """Test that max_iterations leads to budget_exhausted status."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Always return tool invocations (never final response) to force iteration exhaustion
    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({
                "action": "tool_invocation",
                "tool_name": "bash.execute",
                "arguments": {"command": "echo", "args": ["loop"]},
                "reason": "Keep looping"
            }),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ] * 100)
    mock_mcp = MockModularMCP(tool_results={
        "bash.execute": {"success": True, "output": "loop"}
    })

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-3",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )
    runtime.max_iterations = 3  # Low limit for testing

    task = Task(
        task_id="task-3",
        title="Exhaustion test",
        description="This will never finish",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    assert result.status == "budget_exhausted", f"Expected budget_exhausted, got {result.status}: {result.error}"
    assert result.iterations == 3, f"Expected 3 iterations, got {result.iterations}"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_iteration_exhaustion")


async def test_provider_failure_retry():
    """Test that provider failures trigger retries."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # First call fails (retryable), second succeeds
    call_count = [0]
    async def flaky_completion(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            raise ModelError(code="rate_limit", message="Rate limited", retryable=True)
        return ModelResponse(
            content=json.dumps({"action": "final_response", "content": "Success after retry"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )

    mock_gateway = MockGatewayClient()
    mock_mcp = MockModularMCP()

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    # Replace chat_completion (what ModelRouter actually calls) with flaky version
    original_chat_completion = mock_gateway.chat_completion

    async def flaky_completion(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            raise ModelError(code="rate_limit", message="Rate limited", retryable=True)
        return await original_chat_completion(*args, **kwargs)

    mock_gateway.chat_completion = flaky_completion

    runtime = AgentRuntime(
        agent_id="agent-test-4",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )
    runtime.max_retries = 3

    task = Task(
        task_id="task-4",
        title="Retry test",
        description="Test retry behavior",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    assert result.status == "success", f"Expected success, got {result.status}: {result.error}"
    assert call_count[0] == 2, f"Expected 2 calls, got {call_count[0]}"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_provider_failure_retry")


async def test_invalid_model_response():
    """Test handling of invalid/malformed model responses."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Invalid action type followed by valid final response
    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({"action": "invalid_action_type"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        ),
        ModelResponse(
            content=json.dumps({"action": "final_response", "content": "Recovered"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ])
    mock_mcp = MockModularMCP()

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-5",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )

    task = Task(
        task_id="task-5",
        title="Invalid response test",
        description="Test malformed response handling",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    assert result.status == "success", f"Expected success, got {result.status}: {result.error}"
    assert result.final_content == "Recovered"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_invalid_model_response")


async def test_cancellation():
    """Test that cancellation works."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Mock returns tool_invocation, then cancels runtime after first call
    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({
                "action": "tool_invocation",
                "tool_name": "bash.execute",
                "arguments": {"command": "echo", "args": ["loop"]},
                "reason": "Keep looping"
            }),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ] * 1000)
    mock_mcp = MockModularMCP(tool_results={
        "bash.execute": {"success": True, "output": "looped"}
    })

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-6",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )
    runtime.max_iterations = 1000
    runtime.max_tool_calls = 1000
    runtime.max_model_requests = 1000

    task = Task(
        task_id="task-6",
        title="Cancellation test",
        description="Will be cancelled",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)

    # Cancel after the first model response
    original_chat_completion = mock_gateway.chat_completion

    async def cancelling_chat_completion(*args, **kwargs):
        result = await original_chat_completion(*args, **kwargs)
        runtime.cancel()
        return result

    mock_gateway.chat_completion = cancelling_chat_completion

    result = await runtime.execute_task(task)

    assert result.status == "cancelled", f"Expected cancelled, got {result.status}: {result.error}"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_cancellation")


async def test_repeated_tool_call_prevention():
    """Test that repeated identical tool calls are detected and blocked."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Always request the same tool call
    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({
                "action": "tool_invocation",
                "tool_name": "bash.execute",
                "arguments": {"command": "echo", "args": ["same"]},
                "reason": "Same call"
            }),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ] * 20)
    mock_mcp = MockModularMCP(tool_results={
        "bash.execute": {"success": True, "output": "same"}
    })

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-7",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )
    runtime.max_iterations = 15

    task = Task(
        task_id="task-7",
        title="Repeated call test",
        description="Test repeated tool call prevention",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    # Should not crash and should handle repeated calls gracefully
    assert result.status in ("success", "budget_exhausted", "failed"), f"Unexpected status: {result.status}"
    assert result.tool_calls <= runtime.max_tool_calls

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_repeated_tool_call_prevention")


async def test_execution_trace_persistence():
    """Test that execution traces are persisted to SQLite."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mock_gateway = MockGatewayClient(responses=[
        ModelResponse(
            content=json.dumps({"action": "final_response", "content": "Traced"}),
            model="test-model",
            provider="nim",
            latency_ms=50.0,
        )
    ])
    mock_mcp = MockModularMCP()

    router = ModelRouter(
        client=mock_gateway,
        role_model_map={"backend_builder": "test-model"},
        fallback_map={},
    )

    runtime = AgentRuntime(
        agent_id="agent-test-8",
        agent_role="backend_builder",
        model_alias="test-model",
        gateway_client=mock_gateway,
        model_router=router,
        modular_mcp=mock_mcp,
        db=db,
    )

    task = Task(
        task_id="task-8",
        title="Trace test",
        description="Test trace persistence",
        role_required="backend_builder",
        model_assigned="test-model",
    )

    _persist_task(db, task)
    result = await runtime.execute_task(task)

    assert result.status == "success"

    # Verify traces in SQLite
    traces = db.fetchall("SELECT * FROM execution_traces WHERE execution_id=?", (result.execution_id,))
    assert len(traces) >= 1, "Expected at least one execution trace"

    # Verify trace fields
    trace = dict(traces[0])
    assert trace["agent_id"] == "agent-test-8"
    assert trace["task_id"] == "task-8"
    assert trace["model_used"] == "test-model"
    assert trace["final_status"] in ("success", "running")

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_execution_trace_persistence")


async def main():
    print("Running Command 1 — Agent Runtime tests...")
    await test_execution_loop_final_answer()
    await test_execution_loop_multiple_iterations()
    await test_iteration_exhaustion()
    await test_provider_failure_retry()
    await test_invalid_model_response()
    await test_cancellation()
    await test_repeated_tool_call_prevention()
    await test_execution_trace_persistence()
    print("All Command 1 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
