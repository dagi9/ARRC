"""Tests for arrc.engineering.events — shared event architecture."""

import pytest
import json

from arrc.engineering.events import (
    EventEnvelope,
    EventCategory,
    new_event,
    EventEnvelopeAdapter,
    category_for,
)
from arrc.engineering.identifiers import (
    ExecutionEventID,
    ExecutionSessionID,
    ObjectiveID,
    ProjectID,
)


def test_new_event_envelope():
    env = new_event(
        event_type="intent.specification_created",
        source_subsystem="ies",
        project_id=ProjectID.generate(),
        objective_id=ObjectiveID.generate(),
        payload={"spec_id": "spec-1"},
    )
    assert env.event_type == "intent.specification_created"
    assert env.source_subsystem == "ies"
    assert env.event_version == 1
    assert env.event_id.prefix == "evt"
    assert env.provenance == "inferred"
    assert env.timestamp


def test_envelope_round_trip():
    env = new_event(
        event_type="workflow.planned",
        source_subsystem="awe",
        correlation_id="corr-123",
        payload={"wf": "wf-1"},
    )
    data = env.to_dict()
    restored = EventEnvelope.from_dict(data)
    assert restored.event_id == env.event_id
    assert restored.correlation_id == "corr-123"
    assert restored.payload == {"wf": "wf-1"}


def test_event_categories_cover_all_subsystems():
    cats = EventCategory.all()
    assert "intent" in cats
    assert "workflow" in cats
    assert "project_intelligence" in cats
    assert "agent_configuration" in cats
    assert "agent_lifecycle" in cats
    assert "capability_execution" in cats
    assert "collaboration" in cats
    assert "workspace" in cats
    assert "integration" in cats
    assert "verification" in cats
    assert "recovery" in cats
    assert "execution_history" in cats


def test_category_mapping():
    assert category_for("intent.received") == EventCategory.INTENT
    assert category_for("workflow.planned") == EventCategory.WORKFLOW
    assert category_for("unknown.type") == EventCategory.EXECUTION_HISTORY


def test_adapter_to_and_from_observability():
    env = new_event(
        event_type="agent.spawned",
        source_subsystem="acs",
        project_id=ProjectID.generate(),
        objective_id=ObjectiveID.generate(),
        execution_session_id=ExecutionSessionID.generate(),
        correlation_id="corr-999",
        payload={"agent_id": "agent-1"},
    )
    core_event = EventEnvelopeAdapter.to_observability_event(env)
    assert core_event.event_type == "agent.spawned"
    assert core_event.category == EventCategory.AGENT_LIFECYCLE
    meta = json.loads(core_event.metadata)
    assert meta["_ng1_event_id"] == str(env.event_id)
    assert meta["_ng1_source_subsystem"] == "acs"

    restored = EventEnvelopeAdapter.from_observability_event(core_event)
    assert restored.event_id == env.event_id
    assert restored.source_subsystem == "acs"
    assert restored.correlation_id == "corr-999"
    assert restored.payload.get("agent_id") == "agent-1"
