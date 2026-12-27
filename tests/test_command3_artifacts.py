"""Command 3 Tests — Artifacts and Shared Context.

Tests for ArtifactManager and ContextManager:
- Artifact creation
- Artifact retrieval
- Artifact ownership
- Integrity verification
- Workspace containment
- Artifact handoff
- Context persistence
- Context recovery
- Context size limits
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.artifact_manager import ArtifactManager
from arrc.core.context_manager import ContextManager
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# ArtifactManager tests
# ------------------------------------------------------------------

async def test_artifact_creation():
    """Test artifact creation with metadata persistence."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    artifact = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-1",
        artifact_type="source_file",
        relative_path="src/hello.py",
        content='print("hello world")',
        metadata={"lines": 1},
    )

    assert artifact.artifact_id.startswith("art-")
    assert artifact.task_id == "task-1"
    assert artifact.producing_agent_id == "agent-1"
    assert artifact.artifact_type == "source_file"
    assert artifact.integrity_hash is not None
    assert len(artifact.integrity_hash) == 64  # SHA-256 hex
    assert artifact.verification_status == "unverified"

    # Verify file was created
    expected_path = os.path.join(ws_dir, "src/hello.py")
    assert os.path.exists(expected_path)

    with open(expected_path, "r") as f:
        assert f.read() == 'print("hello world")'

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_creation")


async def test_artifact_retrieval():
    """Test artifact retrieval by ID."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    artifact = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-1",
        artifact_type="document",
        relative_path="docs/readme.md",
        content="# Hello",
    )

    retrieved = mgr.get_artifact(artifact.artifact_id)
    assert retrieved is not None
    assert retrieved.artifact_id == artifact.artifact_id
    assert retrieved.task_id == "task-1"
    assert retrieved.integrity_hash == artifact.integrity_hash

    # Content retrieval
    content = mgr.read_artifact_content(artifact.artifact_id)
    assert content == "# Hello"

    # Non-existent artifact
    assert mgr.get_artifact("art-nonexistent") is None
    assert mgr.read_artifact_content("art-nonexistent") is None

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_retrieval")


async def test_artifact_integrity_verification():
    """Test artifact integrity verification."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    artifact = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-1",
        artifact_type="source_file",
        relative_path="src/verify.py",
        content='x = 1',
    )

    # Verification should pass (file matches hash)
    assert mgr.verify_artifact(artifact.artifact_id) is True

    # Retrieve and verify status updated
    retrieved = mgr.get_artifact(artifact.artifact_id)
    assert retrieved.verification_status == "verified"

    # Tamper with the file
    with open(artifact.storage_location, "w") as f:
        f.write("x = 2  # tampered")

    # Verification should fail
    assert mgr.verify_artifact(artifact.artifact_id) is False

    retrieved = mgr.get_artifact(artifact.artifact_id)
    assert retrieved.verification_status == "failed"

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_integrity_verification")


async def test_artifact_workspace_containment():
    """Test that artifacts cannot be written outside the workspace."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    # Try to write outside workspace
    try:
        mgr.create_artifact(
            task_id="task-1",
            producing_agent_id="agent-1",
            artifact_type="source_file",
            relative_path="../../../etc/passwd",
            content="malicious",
        )
        assert False, "Should have raised ValueError for workspace escape"
    except ValueError:
        pass  # Expected

    # Symlink escape attempt
    # Create a symlink inside workspace pointing outside
    outside_file = os.path.join(tempfile.mkdtemp(), "outside.txt")
    with open(outside_file, "w") as f:
        f.write("outside content")

    symlink_path = os.path.join(ws_dir, "link_to_outside")
    os.symlink(outside_file, symlink_path)

    try:
        mgr.create_artifact(
            task_id="task-1",
            producing_agent_id="agent-1",
            artifact_type="source_file",
            relative_path="link_to_outside",
            content="should not write through symlink",
        )
        assert False, "Should have raised ValueError for symlink escape"
    except ValueError:
        pass  # Expected

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_workspace_containment")


async def test_artifact_ownership_and_handoff():
    """Test artifact ownership tracking and handoff."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    artifact = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-builder",
        artifact_type="source_file",
        relative_path="src/module.py",
        content="def foo(): pass",
    )

    # Handoff from builder to QA reviewer
    assert mgr.handoff_artifact(
        artifact_id=artifact.artifact_id,
        from_agent_id="agent-builder",
        to_agent_id="agent-qa",
        to_task_id="task-2",
    ) is True

    # Verify handoff recorded in metadata
    retrieved = mgr.get_artifact(artifact.artifact_id)
    assert len(retrieved.metadata["handoffs"]) == 1
    assert retrieved.metadata["handoffs"][0]["from_agent"] == "agent-builder"
    assert retrieved.metadata["handoffs"][0]["to_agent"] == "agent-qa"
    assert retrieved.metadata["handoffs"][0]["to_task"] == "task-2"

    # Producing agent remains the original
    assert retrieved.producing_agent_id == "agent-builder"

    # Handoff to nonexistent artifact
    assert mgr.handoff_artifact(
        artifact_id="art-nonexistent",
        from_agent_id="agent-1",
        to_agent_id="agent-2",
        to_task_id="task-3",
    ) is False

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_ownership_and_handoff")


async def test_artifact_listing():
    """Test listing artifacts by task and agent."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()

    ws_dir = tempfile.mkdtemp()
    mgr = ArtifactManager(db, workspace_root=ws_dir)

    # Create artifacts for task-1 by agent-1
    a1 = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-1",
        artifact_type="source_file",
        relative_path="src/a.py",
        content="a",
    )
    a2 = mgr.create_artifact(
        task_id="task-1",
        producing_agent_id="agent-1",
        artifact_type="test_file",
        relative_path="tests/test_a.py",
        content="test a",
    )

    # Create artifact for task-2 by agent-2
    a3 = mgr.create_artifact(
        task_id="task-2",
        producing_agent_id="agent-2",
        artifact_type="document",
        relative_path="docs/doc.md",
        content="doc",
    )

    # List by task
    task1_artifacts = mgr.list_artifacts_for_task("task-1")
    assert len(task1_artifacts) == 2

    task2_artifacts = mgr.list_artifacts_for_task("task-2")
    assert len(task2_artifacts) == 1

    # List by agent
    agent1_artifacts = mgr.list_artifacts_for_agent("agent-1")
    assert len(agent1_artifacts) == 2

    agent2_artifacts = mgr.list_artifacts_for_agent("agent-2")
    assert len(agent2_artifacts) == 1

    db.close()
    os.unlink(tmp.name)
    import shutil
    shutil.rmtree(ws_dir)
    print("PASS: test_artifact_listing")


# ------------------------------------------------------------------
# ContextManager tests
# ------------------------------------------------------------------

async def test_context_manager_basic():
    """Test basic context manager operations."""
    cm = ContextManager(max_messages=10, max_tokens=8000)

    cm.add_system("You are an assistant.")
    cm.add_user("Hello")
    cm.add_assistant("Hi there!")
    cm.add_tool('{"result": "ok"}', tool_call_id="call-1")

    messages = cm.get_messages()
    assert len(messages) == 4  # system + user + assistant + tool
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == "You are an assistant."
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "Hello"
    assert messages[2]["role"] == "assistant"
    assert messages[3]["role"] == "tool"
    assert messages[3]["tool_call_id"] == "call-1"

    print("PASS: test_context_manager_basic")


async def test_context_manager_sliding_window():
    """Test context manager sliding window limits."""
    cm = ContextManager(max_messages=5, max_tokens=8000)

    cm.add_system("System prompt")
    for i in range(10):
        cm.add_user(f"User message {i}")
        cm.add_assistant(f"Assistant response {i}")

    messages = cm.get_messages()
    # System + last 4 non-system messages (max_messages=5 total)
    assert len(messages) <= 5
    assert messages[0]["role"] == "system"

    print("PASS: test_context_manager_sliding_window")


async def test_context_manager_token_estimate():
    """Test context manager token estimation."""
    cm = ContextManager(max_messages=100, max_tokens=100)

    cm.add_system("A" * 400)  # ~100 tokens
    assert cm.is_within_limits()

    cm.add_user("B" * 400)  # ~100 more tokens, total ~200
    assert not cm.is_within_limits()  # Over 100 token limit

    print("PASS: test_context_manager_token_estimate")


async def test_context_manager_summarization():
    """Test context manager summarization of older entries."""
    cm = ContextManager(max_messages=100, max_tokens=8000)

    cm.add_system("System prompt")
    for i in range(10):
        cm.add_user(f"User message {i}")
        cm.add_assistant(f"Assistant response {i}")

    assert cm.entry_count == 21  # 1 system + 20 entries

    summary = cm.summarize_older_entries(keep_recent=4)
    assert summary != ""
    assert "Context summary" in summary

    # After summarization, older entries are replaced
    assert cm.entry_count <= 6  # system summary + 4 recent

    print("PASS: test_context_manager_summarization")


async def main():
    print("Running Command 3 — Artifacts and Shared Context tests...")
    await test_artifact_creation()
    await test_artifact_retrieval()
    await test_artifact_integrity_verification()
    await test_artifact_workspace_containment()
    await test_artifact_ownership_and_handoff()
    await test_artifact_listing()
    await test_context_manager_basic()
    await test_context_manager_sliding_window()
    await test_context_manager_token_estimate()
    await test_context_manager_summarization()
    print("All Command 3 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
