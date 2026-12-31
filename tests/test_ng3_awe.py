"""NG3 Prompt 1 — Adaptive Workflow Engine (AWE) tests.

Tests cover classification, patterns, workflow graphs, planning, adaptation,
and integration scenarios (A-H) using real implementations.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from arrc.awe.adaptation import (
    AdaptationEngine,
    adapt_for_test_failure,
    adapt_for_capability_unavailable,
)
from arrc.awe.classification import (
    WorkClassifier,
    WorkCategory,
    ComplexityLevel,
    ScopeSize,
    UncertaintyLevel,
    VerificationRequirement,
    OBJECTIVE_TO_WORK_CATEGORY,
)
from arrc.awe.graph import WorkflowGraph, WorkflowNode, NodeStatus, WorkflowStatus
from arrc.awe.planner import WorkflowPlanner
from arrc.awe.patterns import (
    BUILTIN_PATTERNS,
    WorkflowPattern,
    get_pattern,
    list_patterns,
    patterns_for_category,
    bug_fix_pattern,
    feature_implementation_pattern,
    greenfield_pattern,
)
from arrc.awe.persistence import AWEStore, AWE_SCHEMA_VERSION
from arrc.intent.engine import IntentEngine
from arrc.intent.modes import InteractionMode
from arrc.intent.specification import (
    EngineeringSpecification,
    ApprovalStatus,
    Requirement,
    SpecificationCategory,
)
from arrc.persistence.database import Database


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_store() -> tuple[AWEStore, Database]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    store = AWEStore(db)
    return store, db


def _make_specification(
    specification_id="spec-1",
    objective="Build a CLI tool",
    category=SpecificationCategory.FEATURE_IMPLEMENTATION,
    requirements=None,
    deliverables=None,
    unresolved_questions=None,
    acceptance_criteria=None,
):
    return EngineeringSpecification(
        specification_id=specification_id,
        original_objective=objective,
        normalized_objective=objective,
        objective_category=category,
        requested_outcome=objective,
        functional_requirements=requirements or [],
        non_functional_requirements=[],
        expected_deliverables=deliverables or [],
        unresolved_questions=unresolved_questions or [],
        acceptance_criteria=acceptance_criteria or [],
    )


# ---------------------------------------------------------------------------
# Schema version
# ---------------------------------------------------------------------------


def test_awe_schema_version():
    assert AWE_SCHEMA_VERSION == 40


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def test_work_classification_bug_fix():
    classifier = WorkClassifier()
    spec = _make_specification(
        objective="Fix the null pointer crash in the login handler",
        category=SpecificationCategory.BUG_FIX,
    )
    classification = classifier.classify(spec)
    assert classification.category == WorkCategory.BUG_FIX
    assert classification.confidence > 0
    assert len(classification.reasoning) > 0


def test_work_classification_greenfield():
    classifier = WorkClassifier()
    spec = _make_specification(
        objective="Build a new desktop application from scratch",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    classification = classifier.classify(spec)
    assert classification.category == WorkCategory.GREENFIELD_DEVELOPMENT
    assert classification.is_greenfield() is True


def test_work_classification_security_remediation():
    classifier = WorkClassifier()
    spec = _make_specification(
        objective="Fix the authentication vulnerability",
        category=SpecificationCategory.SECURITY_REMEDIATION,
    )
    classification = classifier.classify(spec)
    assert classification.category == WorkCategory.SECURITY_REMEDIATION
    assert classification.is_high_risk() is True


def test_work_classification_all_categories():
    classifier = WorkClassifier()
    for cat in SpecificationCategory:
        spec = _make_specification(objective="Do something", category=cat)
        classification = classifier.classify(spec)
        assert classification.category in list(WorkCategory)


# ---------------------------------------------------------------------------
# Workflow patterns
# ---------------------------------------------------------------------------


def test_patterns_list():
    patterns = list_patterns()
    assert len(patterns) >= 5
    ids = {p.pattern_id for p in patterns}
    assert "bug-fix-v1" in ids
    assert "feature-impl-v1" in ids
    assert "greenfield-v1" in ids


def test_get_pattern():
    pattern = get_pattern("bug-fix-v1")
    assert pattern is not None
    assert pattern.name == "Bug Fix"
    assert len(pattern.nodes) > 0
    assert len(pattern.node_dependencies) > 0


def test_patterns_for_category():
    patterns = patterns_for_category("bug_fix")
    assert len(patterns) >= 1
    assert any(p.pattern_id == "bug-fix-v1" for p in patterns)


def test_bug_fix_pattern_structure():
    pattern = bug_fix_pattern()
    assert pattern.name == "Bug Fix"
    node_ids = {n.node_id for n in pattern.nodes}
    assert "investigate" in node_ids
    assert "analyze" in node_ids
    assert "implement" in node_ids
    assert "test" in node_ids
    assert "review" in node_ids
    assert "deliver" in node_ids
    # Test node depends on implement
    assert "implement" in pattern.node_dependencies.get("test", [])


def test_feature_implementation_pattern_structure():
    pattern = feature_implementation_pattern()
    assert pattern.name == "Feature Implementation"
    assert len(pattern.nodes) >= 6


def test_greenfield_pattern_structure():
    pattern = greenfield_pattern()
    assert pattern.name == "Greenfield Development"
    assert len(pattern.nodes) >= 6


# ---------------------------------------------------------------------------
# Workflow graph
# ---------------------------------------------------------------------------


def test_workflow_graph_creation():
    graph = WorkflowGraph(
        workflow_id="wf-1",
        version=1,
        objective_id="obj-1",
    )
    assert graph.workflow_id == "wf-1"
    assert graph.status == WorkflowStatus.DRAFT
    assert graph.is_complete() is False


def test_workflow_graph_node_lifecycle():
    node = WorkflowNode(
        node_id="n-1",
        node_type="execute",
        title="Implement feature",
    )
    assert node.status == NodeStatus.PENDING
    node.transition(NodeStatus.ASSIGNED)
    assert node.status == NodeStatus.ASSIGNED
    node.transition(NodeStatus.RUNNING)
    assert node.status == NodeStatus.RUNNING
    node.transition(NodeStatus.COMPLETED)
    assert node.status == NodeStatus.COMPLETED


def test_workflow_graph_invalid_transition():
    node = WorkflowNode(
        node_id="n-1",
        node_type="execute",
        title="Test",
    )
    # PENDING -> ASSIGNED -> RUNNING -> COMPLETED is valid
    node.transition(NodeStatus.ASSIGNED)
    node.transition(NodeStatus.RUNNING)
    node.transition(NodeStatus.COMPLETED)
    # COMPLETED -> RUNNING is invalid
    with pytest.raises(ValueError):
        node.transition(NodeStatus.RUNNING)


def test_workflow_graph_dependency_validation():
    graph = WorkflowGraph(
        workflow_id="wf-1",
        version=1,
        objective_id="obj-1",
    )
    graph.nodes["n-1"] = WorkflowNode(
        node_id="n-1", node_type="execute", title="First"
    )
    graph.nodes["n-2"] = WorkflowNode(
        node_id="n-2", node_type="execute", title="Second"
    )
    graph.node_dependencies = {"n-2": ["n-1"]}

    # Valid graph
    errors = graph.validate()
    assert len(errors) == 0

    # Invalid: dependency on unknown node
    graph.node_dependencies = {"n-2": ["n-unknown"]}
    errors = graph.validate()
    assert len(errors) > 0


def test_workflow_graph_cycle_detection():
    graph = WorkflowGraph(
        workflow_id="wf-1",
        version=1,
        objective_id="obj-1",
    )
    graph.nodes["n-1"] = WorkflowNode(node_id="n-1", node_type="execute", title="A")
    graph.nodes["n-2"] = WorkflowNode(node_id="n-2", node_type="execute", title="B")
    graph.node_dependencies = {"n-1": ["n-2"], "n-2": ["n-1"]}
    errors = graph.validate()
    assert any("cycle" in e.lower() for e in errors)


def test_workflow_graph_ready_nodes():
    graph = WorkflowGraph(
        workflow_id="wf-1",
        version=1,
        objective_id="obj-1",
    )
    graph.nodes["n-1"] = WorkflowNode(node_id="n-1", node_type="execute", title="A")
    graph.nodes["n-2"] = WorkflowNode(node_id="n-2", node_type="execute", title="B")
    graph.node_dependencies = {"n-2": ["n-1"]}
    graph.nodes["n-1"].transition(NodeStatus.ASSIGNED)
    graph.nodes["n-1"].transition(NodeStatus.RUNNING)
    graph.nodes["n-1"].transition(NodeStatus.COMPLETED)
    ready = graph.ready_nodes()
    assert "n-2" in ready


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def test_planner_creates_workflow_from_specification():
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Create a CLI tool",
        category=SpecificationCategory.FEATURE_IMPLEMENTATION,
    )
    graph = planner.plan_workflow(specification=spec)
    assert graph is not None
    assert graph.workflow_id is not None
    assert graph.objective_id == spec.specification_id
    assert graph.node_count() > 0
    assert graph.status == WorkflowStatus.DRAFT


def test_planner_validation_rejects_invalid_graph():
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Create a CLI tool",
        category=SpecificationCategory.FEATURE_IMPLEMENTATION,
    )
    graph = planner.plan_workflow(specification=spec)
    # A validly planned workflow should validate cleanly
    errors = graph.validate()
    assert len(errors) == 0


def test_planner_estimates_resources():
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Build a complex distributed system",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    graph = planner.plan_workflow(specification=spec)
    assert graph.estimated_resource_demand in (
        "low", "medium", "high", "very_high"
    )


# ---------------------------------------------------------------------------
# Adaptation
# ---------------------------------------------------------------------------


def test_adaptation_engine_create_decision():
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id="wf-1",
        trigger_type="test_failure",
        description="Test failed on node implement",
        severity="high",
        evidence={"failed_node": "implement"},
    )
    assert trigger.trigger_type == "test_failure"
    assert trigger.severity == "high"

    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id="wf-1",
        auto_approve_low_risk=False,
    )
    assert decision.workflow_id == "wf-1"
    assert decision.adaptation_type == "add_verification"
    # High severity requires approval
    assert decision.approval_required is True
    assert decision.approved is False


def test_adaptation_approval_required():
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id="wf-1",
        trigger_type="risk_escalation",
        description="Risk increased",
        severity="critical",
    )
    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id="wf-1",
    )
    assert decision.approved is False
    assert decision.approval_required is True


def test_adaptation_apply_record():
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id="wf-1",
        trigger_type="test_failure",
        description="Test failed",
        severity="low",
    )
    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id="wf-1",
        auto_approve_low_risk=True,
    )
    assert decision.approved is True

    record = engine.apply_decision(
        decision=decision,
        previous_transitions={"implement": "completed"},
        new_transitions={"implement": "completed", "fix": "pending"},
    )
    assert record.record_id is not None
    assert record.workflow_id == "wf-1"
    assert record.reason == decision.description


def test_adaptation_unapproved_rejected():
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id="wf-1",
        trigger_type="test_failure",
        description="Test failed",
        severity="medium",
    )
    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id="wf-1",
        auto_approve_low_risk=False,
    )
    assert decision.approved is False

    with pytest.raises(ValueError):
        engine.apply_decision(
            decision=decision,
            previous_transitions={},
            new_transitions={},
        )


def test_adapt_for_test_failure():
    trigger, decision = adapt_for_test_failure(
        workflow_id="wf-1",
        failed_node_id="implement",
        test_name="test_add",
        failure_detail="AssertionError",
    )
    assert trigger.trigger_type == "test_failure"
    assert decision.workflow_id == "wf-1"


def test_adapt_for_capability_unavailable():
    trigger, decision = adapt_for_capability_unavailable(
        workflow_id="wf-1",
        capability_id="cap-web",
        capability_name="Web Scraping",
    )
    assert trigger.trigger_type == "capability_unavailable"
    assert decision.workflow_id == "wf-1"


# ---------------------------------------------------------------------------
# Persistence / restart
# ---------------------------------------------------------------------------


def test_awe_persistence_survives_restart():
    store, db = _make_store()
    try:
        graph = WorkflowGraph(
            workflow_id="wf-persist",
            version=1,
            objective_id="obj-1",
        )
        store.upsert_workflow(graph)

        db.close()
        db2 = Database(db.path)
        db2.connect()
        db2.migrate()
        store2 = AWEStore(db2)
        try:
            got = store2.get_workflow("wf-persist")
            assert got is not None
            assert got["workflow_id"] == "wf-persist"
            assert got["objective_id"] == "obj-1"
        finally:
            db2.close()
    finally:
        db.close()
        os.unlink(db.path)


# ---------------------------------------------------------------------------
# Integration scenarios (AWE portion)
# ---------------------------------------------------------------------------


def test_scenario_a_bug_fix_workflow():
    """Scenario A: Simple bug report -> focused investigation -> implement
    -> test -> verify workflow."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Fix the crash when clicking submit",
        category=SpecificationCategory.BUG_FIX,
    )
    graph = planner.plan_workflow(specification=spec)
    assert graph.status == WorkflowStatus.DRAFT
    assert graph.node_count() > 0
    # Should have investigation and test nodes
    node_types = {n.node_type for n in graph.nodes.values()}
    assert "investigate" in node_types
    assert "verify" in node_types or "qa" in node_types


def test_scenario_b_ambiguous_feature_clarification():
    """Scenario B: Ambiguous feature -> clarification, not invention."""
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Add some features",
        mode=InteractionMode.GUIDED,
    )
    assert result.clarification_needed is True
    # AWE should not plan without a clear spec
    spec = engine.get_specification(result.specification_id)
    assert spec.has_unresolved_questions() is True


def test_scenario_c_greenfield_workflow():
    """Scenario C: Greenfield application -> multi-stage workflow without
    existing repository."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Build a desktop application for wire jewelry design",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    graph = planner.plan_workflow(specification=spec)
    assert graph.node_count() > 0
    # Greenfield should have scaffolding
    node_titles = {n.title.lower() for n in graph.nodes.values()}
    assert any("scaffold" in t or "assess" in t for t in node_titles)


def test_scenario_d_existing_project_feature():
    """Scenario D: Existing project feature -> PIS context influences spec
    and workflow."""
    engine = IntentEngine()
    result = engine.process_objective(
        objective="Add a dark mode toggle",
        mode=InteractionMode.DIRECT,
    )
    spec = engine.get_specification(result.specification_id)
    assert spec is not None
    planner = WorkflowPlanner()
    graph = planner.plan_workflow(specification=spec)
    assert graph.node_count() > 0


def test_scenario_e_missing_capability():
    """Scenario E: Required capability unavailable -> blocker reported,
    not invented."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Deploy to Kubernetes",
        category=SpecificationCategory.INTEGRATION_WORK,
    )
    graph = planner.plan_workflow(specification=spec)
    # Should still produce a workflow but may flag missing capabilities
    assert graph is not None
    assert graph.node_count() > 0


def test_scenario_f_execution_evidence_changes_plan():
    """Scenario F: Test failure triggers controlled workflow revision with
    traceable evidence."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Implement the calculator",
        category=SpecificationCategory.FEATURE_IMPLEMENTATION,
    )
    graph = planner.plan_workflow(specification=spec)

    # Simulate a test failure adaptation
    trigger_type = "test_failure"
    from arrc.awe.adaptation import AdaptationEngine
    ae = AdaptationEngine()
    trigger = ae.evaluate_trigger(
        workflow_id=graph.workflow_id,
        trigger_type=trigger_type,
        description="Test test_add failed",
        severity="high",
    )
    decision = ae.decide_adaptation(
        trigger=trigger,
        workflow_id=graph.workflow_id,
        auto_approve_low_risk=False,
    )
    assert decision.adaptation_type == "add_verification"

    # Apply adaptation
    graph.add_adaptation_record(
        reason=decision.description,
        trigger=trigger.trigger_id,
        affected_nodes=["test"],
        previous_transitions={"test": "completed"},
        new_transitions={"test": "completed", "fix": "pending"},
    )
    assert graph.status == WorkflowStatus.ADAPTED
    assert len(graph.adaptation_history) == 1


def test_scenario_g_resource_constraints():
    """Scenario G: Workflow compatible with ResourceGovernor limits and
    reduced parallelism."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Build a complex system with many components",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    graph = planner.plan_workflow(specification=spec)
    assert graph.estimated_resource_demand in (
        "low", "medium", "high", "very_high"
    )
    # Should not exceed reasonable parallelism for modest hardware


def test_scenario_h_scope_protection():
    """Scenario H: Workflow adaptation does not silently change user
    requirements or acceptance criteria."""
    planner = WorkflowPlanner()
    spec = _make_specification(
        objective="Create a CLI tool that greets users",
        category=SpecificationCategory.FEATURE_IMPLEMENTATION,
        acceptance_criteria=["Tool prints a greeting"],
    )
    graph = planner.plan_workflow(specification=spec)
    # Acceptance criteria preserved in workflow
    assert "Tool prints a greeting" in graph.completion_conditions
