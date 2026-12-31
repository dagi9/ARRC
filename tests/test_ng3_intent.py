"""NG3 Prompt 1 — Intent Engineering System (IES) tests.

Tests use real temporary databases for persistence and real PIS integration
where available. No mocked execution is described as real integration.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from arrc.engineering.identifiers import ObjectiveID, ProjectID

from arrc.intent.engine import IntentEngine
from arrc.intent.modes import InteractionMode, ModeSelector
from arrc.intent.clarification import ClarificationPolicy, ClarificationSession, ClarificationNeed
from arrc.intent.persistence import IntentStore, IES_SCHEMA_VERSION
from arrc.intent.specification import (
    ApprovalStatus,
    EngineeringSpecification,
    Requirement,
    SpecificationCategory,
)
from arrc.persistence.database import Database


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_store() -> tuple[IntentStore, Database]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    store = IntentStore(db)
    return store, db


# ---------------------------------------------------------------------------
# Schema version
# ---------------------------------------------------------------------------


def test_ies_schema_version():
    assert IES_SCHEMA_VERSION == 35


# ---------------------------------------------------------------------------
# Specification model
# ---------------------------------------------------------------------------


def test_specification_creation_and_round_trip():
    spec = EngineeringSpecification(
        specification_id="spec-1",
        original_objective="Create a CLI greeting tool",
        normalized_objective="Create a CLI greeting tool",
        objective_category=SpecificationCategory.FEATURE_IMPLEMENTATION,
        requested_outcome="A working CLI greeting tool",
    )
    spec.acceptance_criteria = ["Tool prints a greeting", "Tests pass"]
    spec.expected_deliverables = ["cli_tool.py"]

    data = spec.to_dict()
    restored = EngineeringSpecification.from_dict(data)
    assert restored.specification_id == spec.specification_id
    assert restored.original_objective == "Create a CLI greeting tool"
    assert restored.objective_category == SpecificationCategory.FEATURE_IMPLEMENTATION
    assert restored.acceptance_criteria == ["Tool prints a greeting", "Tests pass"]
    assert restored.expected_deliverables == ["cli_tool.py"]


def test_specification_lifecycle_transitions():
    spec = EngineeringSpecification(
        specification_id="spec-2",
        original_objective="Test objective",
        normalized_objective="Test objective",
    )
    assert spec.approval_status == ApprovalStatus.DRAFT

    # Draft -> Processing
    spec.transition(ApprovalStatus.PROCESSING)
    assert spec.approval_status == ApprovalStatus.PROCESSING

    # Processing -> Ready for review
    spec.transition(ApprovalStatus.READY_FOR_REVIEW)
    assert spec.approval_status == ApprovalStatus.READY_FOR_REVIEW

    # Ready for review -> Approved
    spec.transition(ApprovalStatus.APPROVED)
    assert spec.approval_status == ApprovalStatus.APPROVED

    # Approved -> Completed
    spec.transition(ApprovalStatus.COMPLETED)
    assert spec.approval_status == ApprovalStatus.COMPLETED
    assert spec.is_terminal() is True


def test_specification_invalid_transition_rejected():
    spec = EngineeringSpecification(
        specification_id="spec-3",
        original_objective="Test",
        normalized_objective="Test",
    )
    # Draft -> Approved directly is invalid
    with pytest.raises(ValueError):
        spec.transition(ApprovalStatus.APPROVED)


def test_specification_stated_vs_inferred_requirements():
    spec = EngineeringSpecification(
        specification_id="spec-4",
        original_objective="Build a CLI tool",
        normalized_objective="Build a CLI tool",
    )
    spec.functional_requirements = [
        Requirement(
            requirement_id="r1",
            description="Create CLI",
            category="functional",
            source="stated",
            confidence=0.9,
        ),
        Requirement(
            requirement_id="r2",
            description="Add logging",
            category="functional",
            source="inferred",
            confidence=0.6,
        ),
    ]
    assert spec.stated_requirement_count() == 1
    assert spec.requirement_count() == 2


# ---------------------------------------------------------------------------
# Intent engine
# ---------------------------------------------------------------------------


def test_ies_direct_mode_clear_objective():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a Python function that adds two numbers",
        mode=InteractionMode.DIRECT,
    )
    assert result.mode == InteractionMode.DIRECT
    assert result.specification_id is not None
    spec = engine.get_specification(result.specification_id)
    assert spec is not None
    assert spec.original_objective == "Create a Python function that adds two numbers"


def test_ies_guided_mode_ambiguous_objective():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Make the app better",
        mode=InteractionMode.GUIDED,
    )
    assert result.mode == InteractionMode.GUIDED
    # Ambiguous objective should trigger clarification
    assert result.clarification_needed is True
    assert len(result.clarification_questions) > 0


def test_ies_expert_mode_exposes_assumptions():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Refactor the authentication module",
        mode=InteractionMode.EXPERT,
    )
    assert result.mode == InteractionMode.EXPERT
    # Expert mode exposes assumptions
    assert len(result.assumptions_exposed) > 0


def test_ies_explicit_vs_inferred_requirements():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a REST API endpoint for user registration",
        mode=InteractionMode.DIRECT,
    )
    spec = engine.get_specification(result.specification_id)
    assert spec is not None
    # Should have at least one stated requirement
    assert spec.stated_requirement_count() >= 1


def test_ies_assumption_and_unknown_tracking():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Build something",
        mode=InteractionMode.GUIDED,
    )
    spec = engine.get_specification(result.specification_id)
    assert spec is not None
    # Ambiguous objective should have unresolved questions
    assert spec.has_unresolved_questions() is True


def test_ies_clarification_generation():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Improve the system",
        mode=InteractionMode.GUIDED,
    )
    assert result.clarification_needed is True
    questions = result.clarification_questions
    assert len(questions) > 0
    for q in questions:
        assert isinstance(q, str) and len(q) > 0


def test_ies_specification_revision():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a CLI tool",
        mode=InteractionMode.DIRECT,
    )
    spec_id = result.specification_id
    spec = engine.get_specification(spec_id)
    original_version = spec.version

    # Refine the specification
    updated = engine.refine_specification(
        spec_id,
        {"requested_outcome": "A CLI tool with greeting and farewell"},
    )
    assert updated is not None
    assert updated.version == original_version + 1
    assert updated.requested_outcome == "A CLI tool with greeting and farewell"


def test_ies_specification_supersede():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a CLI tool",
        mode=InteractionMode.DIRECT,
    )
    spec_id = result.specification_id

    # Create a new spec that supersedes the old one
    new_spec = EngineeringSpecification(
        specification_id="spec-new",
        original_objective="Create a CLI tool v2",
        normalized_objective="Create a CLI tool v2",
    )
    engine._specifications["spec-new"] = new_spec
    engine.supersede_specification(spec_id, "spec-new")

    old_spec = engine.get_specification(spec_id)
    assert old_spec.approval_status == ApprovalStatus.SUPERSEDED
    assert old_spec.superseded_by == "spec-new"
    assert new_spec.supersedes == spec_id


def test_ies_readiness_assessment():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a Python function that adds two numbers",
        mode=InteractionMode.DIRECT,
    )
    readiness = engine.assess_readiness(result.specification_id)
    assert "ready" in readiness
    assert "specification_id" in readiness
    assert "approval_status" in readiness


def test_ies_persistence_survives_restart():
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a CLI tool",
        mode=InteractionMode.DIRECT,
    )
    spec_id = result.specification_id

    # Persist via store
    store, db = _make_store()
    try:
        spec = engine.get_specification(spec_id)
        store.upsert_specification(spec)

        # Reopen the same database
        db.close()
        db2 = Database(db.path)
        db2.connect()
        db2.migrate()
        store2 = IntentStore(db2)
        try:
            got = store2.get_specification(spec_id)
            assert got is not None
            assert got["original_objective"] == "Create a CLI tool"
            assert got["specification_id"] == spec_id
        finally:
            db2.close()
    finally:
        db.close()
        os.unlink(db.path)


# ---------------------------------------------------------------------------
# Mode selector
# ---------------------------------------------------------------------------


def test_mode_selector_explicit_mode():
    selector = ModeSelector(default_mode=InteractionMode.DIRECT)
    decision = selector.select(
        objective="Build something",
        explicit_mode=InteractionMode.EXPERT,
    )
    assert decision.selected_mode == InteractionMode.EXPERT
    assert decision.reason == "explicit_user_preference"


def test_mode_selector_high_ambiguity_guided():
    selector = ModeSelector(default_mode=InteractionMode.DIRECT)
    decision = selector.select(
        objective="Make it better",
        ambiguity_score=0.8,
    )
    assert decision.selected_mode == InteractionMode.GUIDED
    assert decision.ambiguity_detected is True


# ---------------------------------------------------------------------------
# Clarification policy
# ---------------------------------------------------------------------------


def test_clarification_policy_classification():
    policy = ClarificationPolicy()
    # Safe to infer
    assert (
        policy.classify_need("implementation_detail", is_reversible=True)
        == "safe_to_infer"
    )
    # Requires authorization
    assert (
        policy.classify_need(
            "implementation_detail",
            is_security_relevant=True,
        )
        == "requires_user_authorization"
    )
    # Scope change
    assert (
        policy.classify_need("implementation_detail", changes_scope=True)
        == "requires_user_clarification"
    )


def test_clarification_session():
    session = ClarificationSession(
        session_id="session-1", specification_id="spec-1"
    )
    session.add_need(
        ClarificationNeed(
            need_id="need-1",
            category="requires_user_clarification",
            question="What should the tool output?",
            why_it_matters="Defines success criteria",
        )
    )
    assert session.unanswered_count() == 1
    session.answer_need("need-1", "It should print a greeting")
    assert session.unanswered_count() == 0
    assert session.all_answered() is True


# ---------------------------------------------------------------------------
# Integration scenarios (IES portion)
# ---------------------------------------------------------------------------


def test_scenario_b_ambiguous_feature_request_clarification():
    """Scenario B: Ambiguous feature request -> clarification instead of
    inventing product behavior."""
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Add some features to the app",
        mode=InteractionMode.GUIDED,
    )
    assert result.clarification_needed is True
    assert len(result.clarification_questions) > 0
    # Should not auto-approve ambiguous requests
    assert result.auto_approved is False


def test_scenario_c_greenfield_application():
    """Scenario C: Greenfield application -> specification without existing
    repository context."""
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Build a desktop application for wire jewelry design",
        mode=InteractionMode.DIRECT,
    )
    spec = engine.get_specification(result.specification_id)
    assert spec is not None
    assert spec.objective_category == SpecificationCategory.GREENFIELD_DEVELOPMENT
    assert len(spec.expected_deliverables) > 0


def test_scenario_h_scope_protection():
    """Scenario H: Adaptation does not silently change user requirements."""
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Create a CLI tool that greets users",
        mode=InteractionMode.DIRECT,
    )
    spec = engine.get_specification(result.specification_id)
    original_outcome = spec.requested_outcome

    # Refine should preserve the core objective, not silently change it
    updated = engine.refine_specification(
        spec.specification_id,
        {"requested_outcome": spec.requested_outcome},
    )
    assert updated.requested_outcome == original_outcome
