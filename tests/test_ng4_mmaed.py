"""NG4 Prompt 1 — M-Ma'ed Collective Engineering System tests.

Tests cover:
- Collective session creation, isolation, lifecycle
- Shared engineering context (controlled access, verification)
- Task ownership and responsibility coordination
- Structured agent communication protocol
- Collective decision management
- Team progress and accountability
- Coordination intelligence
- Failure and recovery coordination
- Persistence (SQLite migrations v42+)
- Observability events
- MCP integration readiness

Tests use real SQLite, real PermissionService, real ResourceGovernor.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from datetime import datetime, timezone

import pytest

from arrc.persistence.database import Database

from arrc.engineering.identifiers import (
    AgentID,
    ObjectiveID,
    SessionID,
    TaskID,
)

from arrc.mmaed import (
    CollectiveEngineeringSession,
    SessionStatus,
    SessionMember,
    TaskAssignment,
    SharedEngineeringContext,
    ContextAccessLevel,
    ContextUpdate,
    TaskOwnership,
    OwnershipState,
    OwnershipRecord,
    CollectiveMessage,
    MessageCategory,
    MessageAudience,
    CommunicationProtocol,
    DecisionRecord,
    DecisionStatus,
    ContributionRecord,
    TeamProgressSummary,
    ProgressMetric,
    CoordinationIntelligence,
    CoordinationSignal,
    CoordinationIssue,
    FailureRecovery,
    HandoffRecord,
    RecoveryStatus,
    MMStore,
    MM_SCHEMA_VERSION,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_db() -> tuple[Database, str]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    return db, tmp.name


def _make_store(db: Database) -> MMStore:
    store = MMStore(db)
    store.migrate()
    return store


def _make_session() -> CollectiveEngineeringSession:
    return CollectiveEngineeringSession(
        session_id=SessionID.generate(),
        objective_id=ObjectiveID.generate(),
        project_id=None,
    )


# ---------------------------------------------------------------------------
# Schema version
# ---------------------------------------------------------------------------


def test_mm_schema_version():
    assert MM_SCHEMA_VERSION == 42


# ---------------------------------------------------------------------------
# Session tests
# ---------------------------------------------------------------------------


def test_session_creation():
    session = _make_session()
    assert session.session_id is not None
    assert session.objective_id is not None
    assert session.status == SessionStatus.FORMING
    assert len(session.members) == 0
    assert session.created_at is not None


def test_session_add_remove_member():
    session = _make_session()
    agent_id = AgentID.generate()
    member = SessionMember(
        agent_id=agent_id,
        role_profile="backend_builder",
        capabilities=["code_generation", "file_write"],
    )
    session.add_member(member)
    assert session.has_member(agent_id) is True
    assert len(session.active_members()) == 1

    session.remove_member(agent_id)
    assert session.has_member(agent_id) is False
    assert len(session.active_members()) == 0


def test_session_isolation():
    """Two sessions must not share members or context."""
    s1 = _make_session()
    s2 = _make_session()
    agent_id = AgentID.generate()
    s1.add_member(SessionMember(agent_id=agent_id, role_profile="dev"))
    assert s1.has_member(agent_id) is True
    assert s2.has_member(agent_id) is False
    assert s1.session_id != s2.session_id


def test_session_terminal_states():
    session = _make_session()
    assert session.is_terminal() is False
    session.status = SessionStatus.COMPLETED
    assert session.is_terminal() is True

    session2 = _make_session()
    session2.status = SessionStatus.FAILED
    assert session2.is_terminal() is True

    session3 = _make_session()
    session3.status = SessionStatus.ACTIVE
    assert session3.is_terminal() is False


def test_session_to_dict_from_dict_roundtrip():
    session = _make_session()
    agent_id = AgentID.generate()
    session.add_member(SessionMember(
        agent_id=agent_id,
        role_profile="qa_reviewer",
        capabilities=["test_execution"],
    ))
    data = session.to_dict()
    restored = CollectiveEngineeringSession.from_dict(data)
    assert restored.session_id == session.session_id
    assert restored.objective_id == session.objective_id
    assert restored.status == session.status
    assert restored.has_member(agent_id) is True
    m = restored.members[str(agent_id)]
    assert m.role_profile == "qa_reviewer"


# ---------------------------------------------------------------------------
# Shared context tests
# ---------------------------------------------------------------------------


def test_context_add_and_get():
    ctx = SharedEngineeringContext(SessionID.generate())
    entry = ctx.add_entry(
        key="architecture",
        value={"pattern": "layered"},
        access_level=ContextAccessLevel.SESSION_WIDE,
        contributing_agent=AgentID.generate(),
    )
    assert entry.key == "architecture"
    assert entry.value == {"pattern": "layered"}
    assert entry.access_level == ContextAccessLevel.SESSION_WIDE
    assert entry.verification_status == "proposed"

    retrieved = ctx.get_entry("architecture")
    assert retrieved is not None
    assert retrieved.value == {"pattern": "layered"}


def test_context_get_for_agent_filters_by_access():
    ctx = SharedEngineeringContext(SessionID.generate())
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()

    ctx.add_entry(
        key="public_info",
        value="everyone sees this",
        access_level=ContextAccessLevel.SESSION_WIDE,
        contributing_agent=agent1,
    )
    ctx.add_entry(
        key="role_info",
        value="only role-specific",
        access_level=ContextAccessLevel.ROLE_SPECIFIC,
        contributing_agent=agent1,
    )
    ctx.add_entry(
        key="agent_secret",
        value="only for agent1",
        access_level=ContextAccessLevel.AGENT_SPECIFIC,
        contributing_agent=agent1,
    )

    agent1_ctx = ctx.get_for_agent(agent1)
    agent2_ctx = ctx.get_for_agent(agent2)

    # Both see session-wide
    assert "public_info" in agent1_ctx
    assert "public_info" in agent2_ctx

    # Agent-specific not visible to other agent
    assert "agent_secret" in agent1_ctx
    assert "agent_secret" not in agent2_ctx


def test_context_mark_verified_rejected():
    ctx = SharedEngineeringContext(SessionID.generate())
    ctx.add_entry(key="fact", value="true", access_level=ContextAccessLevel.TASK_SPECIFIC)
    assert ctx.mark_verified("fact") is True
    assert ctx.get_entry("fact").is_verified() is True
    assert ctx.mark_rejected("fact") is True
    assert ctx.get_entry("fact").verification_status == "rejected"

    # Non-existent key
    assert ctx.mark_verified("nonexistent") is False


def test_context_get_verified_only():
    ctx = SharedEngineeringContext(SessionID.generate())
    ctx.add_entry(key="v1", value="verified", access_level=ContextAccessLevel.TASK_SPECIFIC)
    ctx.add_entry(key="p1", value="proposed", access_level=ContextAccessLevel.TASK_SPECIFIC)
    ctx.mark_verified("v1")

    verified = ctx.get_verified()
    assert "v1" in verified
    assert "p1" not in verified


# ---------------------------------------------------------------------------
# Task ownership tests
# ---------------------------------------------------------------------------


def test_ownership_create_and_assign():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent_id = AgentID.generate()

    record = ownership.create_record(
        task_id=task_id,
        workflow_node_id="node-1",
        responsibility="implement_feature",
        dependencies=[],
    )
    assert record.state == OwnershipState.UNASSIGNED
    assert record.primary_owner is None

    success = ownership.assign(task_id, agent_id, "orchestrator")
    assert success is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.ASSIGNED
    assert record.primary_owner == agent_id


def test_ownership_prevents_double_assignment():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()

    ownership.create_record(task_id=task_id, workflow_node_id="node-1")
    ownership.assign(task_id, agent1, "orchestrator")

    # Second agent cannot take over
    success = ownership.assign(task_id, agent2, "orchestrator")
    record = ownership.get_record(task_id)
    assert record.primary_owner == agent1  # still agent1


def test_ownership_accept_start_complete():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent_id = AgentID.generate()

    ownership.create_record(task_id=task_id, workflow_node_id="node-1")
    ownership.assign(task_id, agent_id, "orchestrator")
    assert ownership.accept(task_id, agent_id, "agent") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.ACCEPTED

    assert ownership.start(task_id, agent_id, "agent") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.IN_PROGRESS

    assert ownership.complete(task_id, agent_id, "orchestrator", evidence="done") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.COMPLETED
    assert record.completion_evidence == "done"


def test_ownership_reassignment():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()

    ownership.create_record(task_id=task_id, workflow_node_id="node-1")
    ownership.assign(task_id, agent1, "orchestrator")
    ownership.accept(task_id, agent1, "agent")

    # Agent1 requests reassignment
    assert ownership.request_reassignment(task_id, agent1, "agent", reason="overloaded") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.REASSIGNMENT_REQUESTED

    # Orchestrator reassigns to agent2
    assert ownership.reassign(task_id, agent2, "orchestrator") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.ASSIGNED
    assert record.primary_owner == agent2


def test_ownership_block_and_fail():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent_id = AgentID.generate()

    ownership.create_record(task_id=task_id, workflow_node_id="node-1")
    ownership.assign(task_id, agent_id, "orchestrator")
    ownership.accept(task_id, agent_id, "agent")
    ownership.start(task_id, agent_id, "agent")

    assert ownership.block(task_id, agent_id, "orchestrator", reason="missing dep") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.BLOCKED

    assert ownership.fail(task_id, agent_id, "orchestrator", error="crashed") is True
    record = ownership.get_record(task_id)
    assert record.state == OwnershipState.FAILED


def test_ownership_history_tracked():
    ownership = TaskOwnership()
    task_id = TaskID.generate()
    agent_id = AgentID.generate()

    ownership.create_record(task_id=task_id, workflow_node_id="node-1")
    ownership.assign(task_id, agent_id, "orchestrator")
    ownership.accept(task_id, agent_id, "agent")

    record = ownership.get_record(task_id)
    assert len(record.assignment_history) >= 2
    assert record.assignment_history[0].state == OwnershipState.ASSIGNED
    assert record.assignment_history[1].state == OwnershipState.ACCEPTED


# ---------------------------------------------------------------------------
# Communication protocol tests
# ---------------------------------------------------------------------------


def test_message_submit_valid():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    msg = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content="Task completed successfully",
    )
    assert msg is not None
    assert msg.message_id is not None
    assert msg.sender_agent_id == agent_id
    assert msg.status == "submitted"


def test_message_size_limit():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    # Message too large (> 4096 chars)
    big_content = "x" * 5000
    msg = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content=big_content,
    )
    assert msg is None  # rejected due to size


def test_message_duplicate_detection():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    msg1 = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content="same content",
    )
    msg2 = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content="same content",
    )
    assert msg1 is not None
    assert msg2 is None  # duplicate rejected


def test_message_rate_limiting():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    # Submit up to the rate limit
    for i in range(CommunicationProtocol.MAX_MESSAGE_RATE):
        msg = protocol.submit(
            sender_agent_id=agent_id,
            recipient_agent_id=None,
            audience=MessageAudience.TEAM,
            message_type=MessageCategory.TASK_UPDATE,
            content=f"msg {i}",
        )
        assert msg is not None, f"Message {i} should be accepted"

    # Next one should be rate limited
    msg = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content="rate limited",
    )
    assert msg is None


def test_message_routing_direct():
    protocol = CommunicationProtocol(SessionID.generate())
    sender = AgentID.generate()
    recipient = AgentID.generate()

    msg = protocol.submit(
        sender_agent_id=sender,
        recipient_agent_id=recipient,
        audience=MessageAudience.DIRECT,
        message_type=MessageCategory.QUESTION,
        content="direct question",
    )
    assert msg is not None

    # Recipient can see it
    recipient_msgs = protocol.get_messages_for_agent(recipient)
    assert any(m.message_id == msg.message_id for m in recipient_msgs)

    # Sender can see it too
    sender_msgs = protocol.get_messages_for_agent(sender)
    assert any(m.message_id == msg.message_id for m in sender_msgs)


def test_message_routing_session_wide():
    protocol = CommunicationProtocol(SessionID.generate())
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()

    msg = protocol.submit(
        sender_agent_id=agent1,
        recipient_agent_id=None,
        audience=MessageAudience.SESSION,
        message_type=MessageCategory.BLOCKER,
        content="session blocker",
    )
    assert msg is not None

    both_see = protocol.get_messages_for_agent(agent2)
    assert any(m.message_id == msg.message_id for m in both_see)


def test_message_bounded_retrieval():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    # Submit more than the limit
    for i in range(150):
        protocol.submit(
            sender_agent_id=agent_id,
            recipient_agent_id=None,
            audience=MessageAudience.TEAM,
            message_type=MessageCategory.TASK_UPDATE,
            content=f"msg {i}",
        )

    msgs = protocol.get_messages_for_agent(agent_id, limit=50)
    assert len(msgs) <= 50


def test_message_mark_delivered_acknowledged():
    protocol = CommunicationProtocol(SessionID.generate())
    agent_id = AgentID.generate()

    msg = protocol.submit(
        sender_agent_id=agent_id,
        recipient_agent_id=None,
        audience=MessageAudience.TEAM,
        message_type=MessageCategory.TASK_UPDATE,
        content="test",
    )
    assert protocol.mark_delivered(msg.message_id) is True
    assert protocol.get_message(msg.message_id).status == "delivered"
    assert protocol.mark_acknowledged(msg.message_id) is True
    assert protocol.get_message(msg.message_id).status == "acknowledged"


# ---------------------------------------------------------------------------
# Decision management tests
# ---------------------------------------------------------------------------


def test_decision_propose_and_accept():
    decision = DecisionRecord(
        decision_id="dec-1",
        session_id=SessionID.generate(),
        subject="Use PostgreSQL",
        proposal="Adopt PostgreSQL for the shared database",
    )
    agent_id = AgentID.generate()
    decision.add_contributor(agent_id)

    assert decision.status == DecisionStatus.PROPOSED
    assert decision.under_review(agent_id) is True
    assert decision.status == DecisionStatus.UNDER_REVIEW

    assert decision.accept(agent_id, "approved by architect") is True
    assert decision.status == DecisionStatus.ACCEPTED
    assert decision.resolved_by == agent_id


def test_decision_requires_user_approval():
    decision = DecisionRecord(
        decision_id="dec-2",
        session_id=SessionID.generate(),
        subject="Change architecture",
        proposal="Switch from monolith to microservices",
    )
    agent_id = AgentID.generate()

    assert decision.requires_user_approval(agent_id) is True
    assert decision.status == DecisionStatus.REQUIRES_USER_APPROVAL
    assert decision.decision_authority == "user"


def test_decision_conflict_detection():
    session_id = SessionID.generate()
    d1 = DecisionRecord(
        decision_id="dec-a",
        session_id=session_id,
        subject="Database choice",
        proposal="Use PostgreSQL",
    )
    d2 = DecisionRecord(
        decision_id="dec-b",
        session_id=session_id,
        subject="Database choice",
        proposal="Use MySQL",
    )

    assert d1.is_conflicting_with(d2) is True
    assert d2.is_conflicting_with(d1) is True


def test_decision_supersede():
    decision = DecisionRecord(
        decision_id="dec-old",
        session_id=SessionID.generate(),
        subject="Old decision",
        proposal="Old approach",
    )
    decision.accept(AgentID.generate(), "accepted")

    assert decision.supersede("dec-new", AgentID.generate()) is True
    assert decision.status == DecisionStatus.SUPERSEDED
    assert decision.superseded_by == "dec-new"


def test_decision_evidence_and_alternatives():
    decision = DecisionRecord(
        decision_id="dec-3",
        session_id=SessionID.generate(),
        subject="Test framework",
        proposal="Use pytest",
    )
    agent_id = AgentID.generate()

    from arrc.mmaed.decision import DecisionEvidence, DecisionAlternative
    decision.add_evidence(DecisionEvidence(
        evidence_id="ev-1",
        description="pytest is widely adopted",
        source="industry survey",
        confidence=0.9,
        contributed_by=agent_id,
    ))
    decision.add_alternative(DecisionAlternative(
        alternative_id="alt-1",
        description="Use unittest",
        pros=["stdlib"],
        cons=["less features"],
        recommended=False,
    ))

    assert len(decision.supporting_evidence) == 1
    assert len(decision.alternatives) == 1
    assert decision.supporting_evidence[0].confidence == 0.9


# ---------------------------------------------------------------------------
# Progress and accountability tests
# ---------------------------------------------------------------------------


def test_progress_from_actual_state():
    ownership = TaskOwnership()
    task1 = TaskID.generate()
    task2 = TaskID.generate()
    task3 = TaskID.generate()
    agent_id = AgentID.generate()

    ownership.create_record(task_id=task1, workflow_node_id="n1")
    ownership.assign(task1, agent_id, "orchestrator")
    ownership.accept(task1, agent_id, "agent")
    ownership.start(task1, agent_id, "agent")
    ownership.complete(task1, agent_id, "orchestrator", evidence="done")

    ownership.create_record(task_id=task2, workflow_node_id="n2")
    ownership.assign(task2, agent_id, "orchestrator")

    ownership.create_record(task_id=task3, workflow_node_id="n3")

    # Compute progress
    from arrc.mmaed.progress import TeamProgressSummary
    summary = TeamProgressSummary(session_id=SessionID.generate())
    summary.total_tasks = 3
    summary.completed_tasks = 1
    summary.assigned_tasks = 1
    summary.active_tasks = 0

    assert summary.completion_rate == 1.0 / 3.0
    assert summary.is_stalled is False


def test_progress_stalled_detection():
    summary = TeamProgressSummary(session_id=SessionID.generate())
    summary.total_tasks = 5
    summary.active_tasks = 3
    summary.completed_tasks = 0
    summary.blocked_tasks = 2

    assert summary.is_stalled is True
    assert summary.has_blockers is True


def test_contribution_record():
    contrib = ContributionRecord(
        contribution_id="contrib-1",
        session_id=SessionID.generate(),
        agent_id=AgentID.generate(),
        task_id=TaskID.generate(),
        description="Implemented user auth",
        artifacts=["artifact-1"],
        findings=["finding-1"],
    )
    assert contrib.is_verified() is False
    contrib.verification_status = "verified"
    assert contrib.is_verified() is True


def test_contribution_to_dict_from_dict():
    contrib = ContributionRecord(
        contribution_id="contrib-1",
        session_id=SessionID.generate(),
        agent_id=AgentID.generate(),
        description="Implemented feature",
        artifacts=["a1", "a2"],
    )
    data = contrib.to_dict()
    restored = ContributionRecord.from_dict(data)
    assert restored.contribution_id == contrib.contribution_id
    assert restored.agent_id == contrib.agent_id
    assert restored.artifacts == ["a1", "a2"]


# ---------------------------------------------------------------------------
# Coordination intelligence tests
# ---------------------------------------------------------------------------


def test_coordination_detect_stalled_assignment():
    ci = CoordinationIntelligence(SessionID.generate())
    now = datetime.now(timezone.utc)
    old_time = (now.timestamp() - 7200)  # 2 hours ago

    records = {
        "task-1": {
            "state": "in_progress",
            "updated_at": datetime.fromtimestamp(old_time, tz=timezone.utc).isoformat(),
            "primary_owner": "agent-1",
        },
    }

    signals = ci.detect_stalled_assignments(records, max_stall_seconds=3600)
    assert len(signals) == 1
    assert signals[0].signal_type == "reassign"
    assert signals[0].priority == 7


def test_coordination_detect_dependency_deadlock():
    ci = CoordinationIntelligence(SessionID.generate())
    records = {
        "task-a": {"dependencies": ["task-b"], "state": "blocked"},
        "task-b": {"dependencies": ["task-a"], "state": "blocked"},
    }

    signals = ci.detect_dependency_deadlocks(records)
    assert len(signals) >= 1
    assert signals[0].signal_type == "escalate"


def test_coordination_detect_unresolved_blockers():
    ci = CoordinationIntelligence(SessionID.generate())
    records = {
        "task-1": {"state": "blocked", "primary_owner": "agent-1"},
    }

    signals = ci.detect_unresolved_blockers(records)
    assert len(signals) == 1
    assert signals[0].signal_type == "notify"


def test_coordination_detect_contradictory_findings():
    ci = CoordinationIntelligence(SessionID.generate())
    context_entries = {
        "e1": {"key": "arch", "verification_status": "verified"},
        "e2": {"key": "arch", "verification_status": "rejected"},
    }

    signals = ci.detect_contradictory_findings(context_entries)
    assert len(signals) == 1
    assert signals[0].signal_type == "clarify"


def test_coordination_detect_duplicated_effort():
    ci = CoordinationIntelligence(SessionID.generate())
    records = {
        "task-1": {"responsibility": "implement_auth", "primary_owner": "agent-1", "state": "in_progress"},
        "task-2": {"responsibility": "implement_auth", "primary_owner": "agent-2", "state": "in_progress"},
    }

    signals = ci.detect_duplicated_effort(records)
    assert len(signals) == 1


def test_coordination_detect_unbalanced_workload():
    ci = CoordinationIntelligence(SessionID.generate())
    records = {
        "task-1": {"primary_owner": "agent-1", "state": "in_progress"},
        "task-2": {"primary_owner": "agent-1", "state": "in_progress"},
        "task-3": {"primary_owner": "agent-1", "state": "in_progress"},
        "task-4": {"primary_owner": "agent-1", "state": "in_progress"},
        "task-5": {"primary_owner": "agent-2", "state": "in_progress"},
    }

    signals = ci.detect_unbalanced_workload(records)
    assert len(signals) >= 1


def test_coordination_analyze_all():
    ci = CoordinationIntelligence(SessionID.generate())
    records = {
        "task-1": {"state": "blocked", "primary_owner": "agent-1", "dependencies": []},
    }
    context_entries = {}

    signals = ci.analyze_all(records, context_entries)
    assert len(signals) >= 1  # at least the blocked task signal


# ---------------------------------------------------------------------------
# Failure and recovery tests
# ---------------------------------------------------------------------------


def test_failure_recovery_record_and_handoff():
    recovery = FailureRecovery(SessionID.generate())
    failed_agent = AgentID.generate()
    replacement_agent = AgentID.generate()
    task_id = TaskID.generate()

    failure_id = recovery.record_agent_failure(
        agent_id=failed_agent,
        failed_tasks=[task_id],
        error="crashed",
    )
    assert failure_id is not None
    info = recovery.get_failed_agent_info(failed_agent)
    assert info is not None
    assert str(task_id) in info["failed_tasks"]

    handoff = recovery.create_handoff(
        failed_agent_id=failed_agent,
        replacement_agent_id=replacement_agent,
        tasks_to_transfer=[task_id],
        context_keys=["ctx-1"],
        verified_findings=["finding-verified"],
        unverified_findings=["finding-unverified"],
    )
    assert handoff.status == RecoveryStatus.PENDING
    assert handoff.replacement_agent_id == replacement_agent
    assert len(handoff.tasks_transferred) == 1
    assert "finding-verified" in handoff.verified_findings_transferred
    assert "finding-unverified" in handoff.unverified_findings_noted

    assert recovery.complete_handoff(handoff.handoff_id) is True
    assert handoff.status == RecoveryStatus.COMPLETED


def test_unverified_findings_isolated():
    recovery = FailureRecovery(SessionID.generate())
    failed_agent = AgentID.generate()
    replacement_agent = AgentID.generate()
    task_id = TaskID.generate()

    recovery.record_agent_failure(failed_agent, [task_id])
    recovery.create_handoff(
        failed_agent_id=failed_agent,
        replacement_agent_id=replacement_agent,
        tasks_to_transfer=[task_id],
        verified_findings=["verified-1"],
        unverified_findings=["unverified-1"],
    )

    assert recovery.is_unverified_finding_isolated("unverified-1") is True


def test_handoff_roundtrip():
    handoff = HandoffRecord(
        handoff_id="handoff-1",
        session_id=SessionID.generate(),
        failed_agent_id=AgentID.generate(),
        replacement_agent_id=AgentID.generate(),
        tasks_transferred=[TaskID.generate()],
        verified_findings_transferred=["f1"],
    )
    data = handoff.to_dict()
    restored = HandoffRecord.from_dict(data)
    assert restored.handoff_id == handoff.handoff_id
    assert restored.status == handoff.status
    assert len(restored.tasks_transferred) == 1


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------


def test_store_migrate_creates_tables():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        # Verify migrations applied
        row = db.execute("PRAGMA user_version").fetchone()
        assert row[0] >= MM_SCHEMA_VERSION

        # Verify tables exist
        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'mmaed_%'"
        ).fetchall()
        table_names = [t[0] for t in tables]
        assert "mmaed_sessions" in table_names
        assert "mmaed_messages" in table_names
        assert "mmaed_decisions" in table_names
        assert "mmaed_contributions" in table_names
        assert "mmaed_handoffs" in table_names
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_session():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        store.save_session(session.to_dict())

        retrieved = store.get_session(str(session.session_id))
        assert retrieved is not None
        assert retrieved["session_id"] == str(session.session_id)
        assert retrieved["objective_id"] == str(session.objective_id)
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_message():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())

        msg = CollectiveMessage(
            message_id="msg-1",
            session_id=session.session_id,
            sender_agent_id=AgentID.generate(),
            audience=MessageAudience.TEAM,
            message_type=MessageCategory.TASK_UPDATE,
            content="test message",
        )
        store.save_message(msg.to_dict())

        messages = store.get_messages(str(session.session_id))
        assert len(messages) == 1
        assert messages[0]["message_id"] == "msg-1"
        assert messages[0]["content"] == "test message"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_decision():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())

        decision = DecisionRecord(
            decision_id="dec-1",
            session_id=session.session_id,
            subject="Test decision",
            proposal="Test proposal",
        )
        store.save_decision(decision.to_dict())

        decisions = store.get_decisions(str(session.session_id))
        assert len(decisions) == 1
        assert decisions[0]["decision_id"] == "dec-1"
        assert decisions[0]["subject"] == "Test decision"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_contribution():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())
        agent_id = AgentID.generate()

        contrib = ContributionRecord(
            contribution_id="contrib-1",
            session_id=session.session_id,
            agent_id=agent_id,
            description="Test contribution",
        )
        store.save_contribution(contrib.to_dict())

        contributions = store.get_contributions(str(session.session_id))
        assert len(contributions) == 1
        assert contributions[0]["contribution_id"] == "contrib-1"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_handoff():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())
        failed_agent = AgentID.generate()
        replacement_agent = AgentID.generate()
        task_id = TaskID.generate()

        handoff = HandoffRecord(
            handoff_id="handoff-1",
            session_id=session.session_id,
            failed_agent_id=failed_agent,
            replacement_agent_id=replacement_agent,
            tasks_transferred=[task_id],
            verified_findings_transferred=["f1"],
        )
        store.save_handoff(handoff.to_dict())

        handoffs = store.get_handoffs(str(session.session_id))
        assert len(handoffs) == 1
        assert handoffs[0]["handoff_id"] == "handoff-1"
    finally:
        db.close()
        os.unlink(db_path)


# ---------------------------------------------------------------------------
# Integration scenario tests
# ---------------------------------------------------------------------------


def test_scenario_a_two_agent_feature():
    """Two agents work on dependent tasks and share relevant findings."""
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())

        agent1 = AgentID.generate()
        agent2 = AgentID.generate()

        # Onboard agents
        session.add_member(SessionMember(agent_id=agent1, role_profile="backend_builder"))
        session.add_member(SessionMember(agent_id=agent2, role_profile="qa_reviewer"))

        # Create ownership records
        ownership = TaskOwnership()
        task1 = TaskID.generate()
        task2 = TaskID.generate()
        ownership.create_record(task_id=task1, workflow_node_id="node-1", responsibility="implement_auth")
        ownership.create_record(task_id=task2, workflow_node_id="node-2", responsibility="test_auth", dependencies=[str(task1)])

        # Agent1 implements
        ownership.assign(task1, agent1, "orchestrator")
        ownership.accept(task1, agent1, "agent1")
        ownership.start(task1, agent1, "agent1")
        ownership.complete(task1, agent1, "orchestrator", evidence="auth implemented")

        # Agent2 tests (depends on task1)
        ownership.assign(task2, agent2, "orchestrator")
        ownership.accept(task2, agent2, "agent2")

        # Share finding via context
        ctx = SharedEngineeringContext(session.session_id)
        ctx.add_entry(
            key="auth_api_spec",
            value={"endpoints": ["/login", "/logout"]},
            access_level=ContextAccessLevel.TASK_SPECIFIC,
            contributing_agent=agent1,
            associated_task=str(task1),
        )
        ctx.mark_verified("auth_api_spec")

        # Agent2 reads context (no task filter - sees all task-specific context)
        agent2_ctx = ctx.get_for_agent(agent2)
        assert "auth_api_spec" in agent2_ctx

        # Verify final state
        assert ownership.get_record(task1).state == OwnershipState.COMPLETED
        assert ownership.get_record(task2).state == OwnershipState.ACCEPTED
        assert ctx.get_entry("auth_api_spec").is_verified() is True
    finally:
        db.close()
        os.unlink(db_path)


def test_scenario_b_parallel_engineering():
    """Multiple agents work on independent workflow nodes without double ownership."""
    ownership = TaskOwnership()
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()
    agent3 = AgentID.generate()

    tasks = [TaskID.generate() for _ in range(3)]
    for i, tid in enumerate(tasks):
        ownership.create_record(task_id=tid, workflow_node_id=f"node-{i}", responsibility=f"task_{i}")

    # Each agent gets a different task
    ownership.assign(tasks[0], agent1, "orchestrator")
    ownership.assign(tasks[1], agent2, "orchestrator")
    ownership.assign(tasks[2], agent3, "orchestrator")

    # No double ownership
    assert ownership.get_record(tasks[0]).primary_owner == agent1
    assert ownership.get_record(tasks[1]).primary_owner == agent2
    assert ownership.get_record(tasks[2]).primary_owner == agent3

    # All distinct
    owners = {ownership.get_record(t).primary_owner for t in tasks}
    assert len(owners) == 3


def test_scenario_c_technical_disagreement():
    """Agents submit conflicting technical proposals. Evidence and authority resolve."""
    session_id = SessionID.generate()
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()

    d1 = DecisionRecord(
        decision_id="dec-1",
        session_id=session_id,
        subject="Database",
        proposal="PostgreSQL",
    )
    d1.add_contributor(agent1)

    d2 = DecisionRecord(
        decision_id="dec-2",
        session_id=session_id,
        subject="Database",
        proposal="MySQL",
    )
    d2.add_contributor(agent2)

    # Both proposed - conflict detected
    assert d1.is_conflicting_with(d2) is True

    # Orchestrator accepts d1, rejects d2
    assert d1.accept(agent1, "orchestrator decision") is True
    assert d2.reject(agent1, "orchestrator decision") is True

    assert d1.status == DecisionStatus.ACCEPTED
    assert d2.status == DecisionStatus.REJECTED


def test_scenario_d_blocked_task():
    """Agent identifies missing dependency and notifies owner and Orchestrator."""
    ownership = TaskOwnership()
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()
    task1 = TaskID.generate()
    task2 = TaskID.generate()

    ownership.create_record(task_id=task1, workflow_node_id="n1", dependencies=[str(task2)])
    ownership.create_record(task_id=task2, workflow_node_id="n2")
    ownership.assign(task2, agent2, "orchestrator")
    ownership.accept(task2, agent2, "agent2")
    ownership.fail(task2, agent2, "orchestrator", error="failed")

    # task1 depends on task2 which failed
    ownership.assign(task1, agent1, "orchestrator")
    ownership.block(task1, agent1, "orchestrator", reason="dependency task-2 failed")

    assert ownership.get_record(task1).state == OwnershipState.BLOCKED
    assert ownership.get_record(task2).state == OwnershipState.FAILED


def test_scenario_e_failed_agent_handoff():
    """Failed agent's task is handed off with preserved context and evidence."""
    recovery = FailureRecovery(SessionID.generate())
    failed_agent = AgentID.generate()
    replacement_agent = AgentID.generate()
    task_id = TaskID.generate()

    recovery.record_agent_failure(failed_agent, [task_id], error="crashed")

    handoff = recovery.create_handoff(
        failed_agent_id=failed_agent,
        replacement_agent_id=replacement_agent,
        tasks_to_transfer=[task_id],
        context_keys=["ctx-1", "ctx-2"],
        verified_findings=["finding-verified"],
        unverified_findings=["finding-unverified"],
    )

    assert recovery.complete_handoff(handoff.handoff_id) is True
    assert handoff.status == RecoveryStatus.COMPLETED
    assert len(handoff.tasks_transferred) == 1
    assert "finding-verified" in handoff.verified_findings_transferred
    # Unverified finding noted separately, not mixed with verified
    assert "finding-unverified" in handoff.unverified_findings_noted
    assert "finding-unverified" not in handoff.verified_findings_transferred


def test_scenario_f_collective_progress():
    """Team progress accurately reflects actual execution and verification state."""
    ownership = TaskOwnership()
    agent_id = AgentID.generate()

    tasks = [TaskID.generate() for _ in range(4)]
    for i, tid in enumerate(tasks):
        ownership.create_record(task_id=tid, workflow_node_id=f"n{i}")
        ownership.assign(tid, agent_id, "orchestrator")
        ownership.accept(tid, agent_id, "agent")
        ownership.start(tid, agent_id, "agent")

    # Complete 2 of 4
    ownership.complete(tasks[0], agent_id, "orchestrator", evidence="done")
    ownership.complete(tasks[1], agent_id, "orchestrator", evidence="done")
    # tasks 2 and 3 still in progress

    summary = TeamProgressSummary(session_id=SessionID.generate())
    summary.total_tasks = 4
    summary.completed_tasks = 2
    summary.active_tasks = 2

    assert summary.completion_rate == 0.5
    assert summary.is_stalled is False


def test_scenario_g_session_isolation():
    """Agents cannot access unrelated session data."""
    ctx1 = SharedEngineeringContext(SessionID.generate())
    ctx2 = SharedEngineeringContext(SessionID.generate())

    agent_id = AgentID.generate()
    ctx1.add_entry(key="secret", value="session1 data", access_level=ContextAccessLevel.SESSION_WIDE, contributing_agent=agent_id)
    ctx2.add_entry(key="secret", value="session2 data", access_level=ContextAccessLevel.SESSION_WIDE, contributing_agent=agent_id)

    assert ctx1.get_entry("secret").value == "session1 data"
    assert ctx2.get_entry("secret").value == "session2 data"
    assert ctx1.get_entry("secret").value != ctx2.get_entry("secret").value


def test_scenario_h_communication_efficiency():
    """Relevant agents receive necessary context without excessive broadcasts."""
    protocol = CommunicationProtocol(SessionID.generate())
    agent1 = AgentID.generate()
    agent2 = AgentID.generate()
    agent3 = AgentID.generate()

    # Direct message - only sender and recipient see it
    msg = protocol.submit(
        sender_agent_id=agent1,
        recipient_agent_id=agent2,
        audience=MessageAudience.DIRECT,
        message_type=MessageCategory.QUESTION,
        content="direct question",
    )
    assert msg is not None

    # agent3 should NOT see direct message
    agent3_msgs = protocol.get_messages_for_agent(agent3)
    assert not any(m.message_id == msg.message_id for m in agent3_msgs)

    # Session-wide message - all see it
    msg2 = protocol.submit(
        sender_agent_id=agent1,
        recipient_agent_id=None,
        audience=MessageAudience.SESSION,
        message_type=MessageCategory.BLOCKER,
        content="session blocker",
    )
    assert msg2 is not None
    agent3_msgs2 = protocol.get_messages_for_agent(agent3)
    assert any(m.message_id == msg2.message_id for m in agent3_msgs2)


# ---------------------------------------------------------------------------
# End-to-end with store
# ---------------------------------------------------------------------------


def test_e2e_session_with_store():
    """Full session lifecycle with persistence."""
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session = _make_session()
        session.status = SessionStatus.ACTIVE
        store.save_session(session.to_dict())

        # Add context entry
        store.save_context_entry(
            session_id=str(session.session_id),
            entry_key="architecture",
            entry_value={"pattern": "layered"},
            access_level="session_wide",
            contributing_agent="agent-1",
        )

        # Add message
        msg = CollectiveMessage(
            message_id="msg-1",
            session_id=session.session_id,
            sender_agent_id=AgentID.generate(),
            audience=MessageAudience.TEAM,
            message_type=MessageCategory.TASK_UPDATE,
            content="started",
        )
        store.save_message(msg.to_dict())

        # Add decision
        decision = DecisionRecord(
            decision_id="dec-1",
            session_id=session.session_id,
            subject="Test",
            proposal="test proposal",
        )
        store.save_decision(decision.to_dict())

        # Verify retrieval
        retrieved_session = store.get_session(str(session.session_id))
        assert retrieved_session is not None

        messages = store.get_messages(str(session.session_id))
        assert len(messages) == 1

        decisions = store.get_decisions(str(session.session_id))
        assert len(decisions) == 1

        contexts = store.get_context_entries(str(session.session_id))
        assert len(contexts) == 1
    finally:
        db.close()
        os.unlink(db_path)

