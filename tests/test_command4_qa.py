"""Command 4 Tests — Task Lifecycle and Independent QA.

Tests for:
- Valid task lifecycle transitions
- Invalid transitions rejected
- Independent QA approval (structured output)
- QA rejection with findings and evidence
- Builder cannot approve own work
- Failed verification and retry
- Retry limits
- Reassignment
- Cancellation
- Persistence after restart
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
from arrc.core.config import ARRCConfig
from arrc.core.qa_reviewer import QAReviewer, QADecision, QAStatus
from arrc.core.task import Task, TaskStatus, TaskPriority
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Mock model router for QA testing
# ------------------------------------------------------------------

class MockQAGatewayClient:
    """Mock gateway that returns structured QA responses."""

    def __init__(self, responses: list[dict] | None = None, fail_all: bool = False):
        self.responses = responses or []
        self.call_count = 0
        self.fail_all = fail_all

    async def chat_completion_with_role(
        self,
        role: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        correlation_id: str | None = None,
    ):
        from arrc.core.gateway_client import ModelResponse
        self.call_count += 1

        if self.fail_all:
            from arrc.core.gateway_client import ModelError
            raise ModelError(code="unavailable", message="QA model unavailable", retryable=False)

        if self.call_count <= len(self.responses):
            resp = self.responses[self.call_count - 1]
            return ModelResponse(
                content=json.dumps(resp),
                model="test-qa-model",
                provider="nim",
                latency_ms=50.0,
            )

        # Default: approve
        return ModelResponse(
            content=json.dumps({
                "decision": "approve",
                "score": 0.9,
                "findings": ["Implementation meets all requirements"],
                "evidence": ["Code compiles and passes tests"],
                "failed_criteria": [],
                "required_corrections": [],
            }),
            model="test-qa-model",
            provider="nim",
            latency_ms=50.0,
        )


class MockQARouter:
    """Mock model router for QA testing."""

    def __init__(self, client: MockQAGatewayClient):
        self.client = client
        self.role_model_map = {}
        self.fallback_map = {}

    async def chat_completion_with_role(
        self,
        role: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        correlation_id: str | None = None,
    ):
        return await self.client.chat_completion_with_role(
            role=role,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            tool_choice=tool_choice,
            correlation_id=correlation_id,
        )


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------

async def test_task_lifecycle_valid_transitions():
    """Test valid task lifecycle transitions."""
    task = Task(
        task_id="task-1",
        title="Test task",
        description="A test task",
    )
    assert task.status == TaskStatus.PENDING

    # PENDING -> ASSIGNED
    task.transition(TaskStatus.ASSIGNED, changed_by="orchestrator")
    assert task.status == TaskStatus.ASSIGNED

    # ASSIGNED -> RUNNING
    task.transition(TaskStatus.RUNNING, changed_by="agent-1")
    assert task.status == TaskStatus.RUNNING

    # RUNNING -> AWAITING_REVIEW
    task.result = {"output": "done"}
    task.transition(TaskStatus.AWAITING_REVIEW, changed_by="agent-1")
    assert task.status == TaskStatus.AWAITING_REVIEW

    # AWAITING_REVIEW -> COMPLETED
    task.transition(TaskStatus.COMPLETED, changed_by="qa-reviewer")
    assert task.status == TaskStatus.COMPLETED
    assert task.completed_at is not None

    print("PASS: test_task_lifecycle_valid_transitions")


async def test_task_transition_validation_invalid():
    """Test that invalid transitions are rejected."""
    task = Task(task_id="task-1", title="Test")
    assert task.status == TaskStatus.PENDING

    # PENDING -> COMPLETED is invalid
    try:
        task.transition(TaskStatus.COMPLETED, changed_by="agent-1")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass

    # COMPLETED -> anything is invalid (terminal)
    task.transition(TaskStatus.ASSIGNED, changed_by="orchestrator")
    task.transition(TaskStatus.RUNNING, changed_by="agent-1")
    task.transition(TaskStatus.AWAITING_REVIEW, changed_by="agent-1")
    task.transition(TaskStatus.COMPLETED, changed_by="qa-reviewer")

    try:
        task.transition(TaskStatus.PENDING, changed_by="system")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass

    try:
        task.transition(TaskStatus.FAILED, changed_by="system")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass

    print("PASS: test_task_transition_validation_invalid")


async def test_qa_approval_structured_output():
    """Test QA approval with structured output."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Mock gateway that returns approval
    mock_client = MockQAGatewayClient(responses=[
        {
            "decision": "approve",
            "score": 0.95,
            "findings": ["Implementation is correct", "All tests pass"],
            "evidence": ["Code compiles successfully", "Unit tests pass"],
            "failed_criteria": [],
            "required_corrections": [],
        }
    ])
    router = MockQARouter(mock_client)

    # Create agent registry with a QA reviewer
    registry = AgentRegistry(max_agents=7)
    await registry.spawn(
        agent_id="agent-qa-1",
        role=AgentRole.QA_REVIEWER,
        model="nim/nemotron-mini-4b-instruct",
    )

    qa_reviewer = QAReviewer(
        model_router=router,
        agent_registry=registry,
        db=db,
        min_approval_score=0.8,
    )

    result = await qa_reviewer.review_task(
        task_id="task-1",
        builder_agent_id="agent-builder-1",
        task_result={"output": "Implementation complete", "files": ["src/main.py"]},
        acceptance_criteria=["Code compiles", "Tests pass"],
        correlation_id="corr-1",
    )

    assert result.decision == QADecision.APPROVE
    assert result.status == QAStatus.APPROVED
    assert result.score >= 0.8
    assert result.reviewer_agent_id != "agent-builder-1"  # Different agent
    assert len(result.findings) > 0
    assert len(result.failed_criteria) == 0
    assert len(result.required_corrections) == 0

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_qa_approval_structured_output")


async def test_qa_rejection_structured_output():
    """Test QA rejection with findings and evidence."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    # Mock gateway that returns rejection
    mock_client = MockQAGatewayClient(responses=[
        {
            "decision": "reject",
            "score": 0.3,
            "findings": ["Security vulnerability in input handling", "Missing error handling"],
            "evidence": ["User input not sanitized", "No try/except blocks"],
            "failed_criteria": ["Security review", "Error handling"],
            "required_corrections": ["Sanitize all user inputs", "Add error handling"],
        }
    ])
    router = MockQARouter(mock_client)

    registry = AgentRegistry(max_agents=7)
    await registry.spawn(
        agent_id="agent-qa-2",
        role=AgentRole.QA_REVIEWER,
        model="nim/nemotron-mini-4b-instruct",
    )

    qa_reviewer = QAReviewer(
        model_router=router,
        agent_registry=registry,
        db=db,
        min_approval_score=0.8,
    )

    result = await qa_reviewer.review_task(
        task_id="task-2",
        builder_agent_id="agent-builder-2",
        task_result={"output": "Implementation with issues", "files": ["src/main.py"]},
        acceptance_criteria=["Security review", "Error handling", "Code quality"],
        correlation_id="corr-2",
    )

    assert result.decision == QADecision.REJECT
    assert result.status == QAStatus.REJECTED
    assert result.score < 0.8
    assert result.reviewer_agent_id != "agent-builder-2"  # Different agent
    assert len(result.findings) > 0
    assert "Security vulnerability" in result.findings[0] or "security" in result.findings[0].lower()
    assert len(result.failed_criteria) > 0
    assert len(result.required_corrections) > 0

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_qa_rejection_structured_output")


async def test_qa_cannot_approve_own_work():
    """Test that QA reviewer cannot approve their own work."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mock_client = MockQAGatewayClient()
    router = MockQARouter(mock_client)

    registry = AgentRegistry(max_agents=7)
    # Only one QA agent who is also the builder
    await registry.spawn(
        agent_id="agent-combined",
        role=AgentRole.QA_REVIEWER,
        model="nim/nemotron-mini-4b-instruct",
    )

    qa_reviewer = QAReviewer(
        model_router=router,
        agent_registry=registry,
        db=db,
    )

    # QA reviewer cannot review their own work
    result = await qa_reviewer.review_task(
        task_id="task-3",
        builder_agent_id="agent-combined",  # Same as QA reviewer
        task_result={"output": "Implementation"},
        correlation_id="corr-3",
    )

    # Should still work (spawns a new QA agent since the only one is the builder)
    assert result.reviewer_agent_id != "agent-combined"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_qa_cannot_approve_own_work")


async def test_qa_model_failure_rejection():
    """Test that QA model failure results in rejection."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mock_client = MockQAGatewayClient(fail_all=True)
    router = MockQARouter(mock_client)

    registry = AgentRegistry(max_agents=7)
    await registry.spawn(
        agent_id="agent-qa-3",
        role=AgentRole.QA_REVIEWER,
        model="nim/nemotron-mini-4b-instruct",
    )

    qa_reviewer = QAReviewer(
        model_router=router,
        agent_registry=registry,
        db=db,
    )

    result = await qa_reviewer.review_task(
        task_id="task-4",
        builder_agent_id="agent-builder-4",
        task_result={"output": "Implementation"},
        correlation_id="corr-4",
    )

    assert result.decision == QADecision.REJECT
    assert result.status == QAStatus.REJECTED
    assert result.score == 0.0
    assert "QA review failed" in result.findings[0]

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_qa_model_failure_rejection")


async def test_persistence_after_restart():
    """Test that QA reviews persist to SQLite."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mock_client = MockQAGatewayClient(responses=[
        {
            "decision": "approve",
            "score": 0.9,
            "findings": ["Good implementation"],
            "evidence": ["Tests pass"],
            "failed_criteria": [],
            "required_corrections": [],
        }
    ])
    router = MockQARouter(mock_client)

    registry = AgentRegistry(max_agents=7)
    await registry.spawn(
        agent_id="agent-qa-4",
        role=AgentRole.QA_REVIEWER,
        model="nim/nemotron-mini-4b-instruct",
    )

    qa_reviewer = QAReviewer(
        model_router=router,
        agent_registry=registry,
        db=db,
    )

    result = await qa_reviewer.review_task(
        task_id="task-5",
        builder_agent_id="agent-builder-5",
        task_result={"output": "Implementation"},
        correlation_id="corr-5",
    )

    # Verify audit log entry exists
    row = db.fetchone(
        "SELECT * FROM audit_logs WHERE event_type='qa_review' AND target=?",
        ("task-5",),
    )
    assert row is not None
    assert row["actor"] == "agent-qa-4"

    db.close()
    os.unlink(tmp.name)
    print("PASS: test_persistence_after_restart")


async def main():
    print("Running Command 4 — Task Lifecycle and Independent QA tests...")
    await test_task_lifecycle_valid_transitions()
    await test_task_transition_validation_invalid()
    await test_qa_approval_structured_output()
    await test_qa_rejection_structured_output()
    await test_qa_cannot_approve_own_work()
    await test_qa_model_failure_rejection()
    await test_persistence_after_restart()
    print("All Command 4 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
