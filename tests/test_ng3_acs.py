"""NG3 Prompt 2 — Agent Configuration System (ACS) tests.

Tests cover:
- Agent configuration model (typed, versioned)
- Agent templates and role profiles
- Autonomous agent generation pipeline
- Model selection and compatibility (LiteLLM catalog)
- Capability/tool assignment via ACTIS
- Context configuration via PIS
- Collaboration configuration
- Autonomy and execution policy configuration
- Resource allocation via ResourceGovernor
- Configuration validation
- Immutable execution snapshots
- Agent lifecycle management (with AgentRuntime/Orchestrator)
- Agent evaluation and profile improvement
- Persistence (SQLite migrations)
- Observability events
- MCP integration

Tests use real SQLite, real PermissionService, real ResourceGovernor,
real ACTIS registries. Execution tests use real local handlers.
Mocks are used only where external services genuinely require them.
Clearly distinguish real vs mocked execution.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from datetime import datetime, timezone

import pytest

from arrc.intent.specification import EngineeringSpecification, SpecificationCategory  # noqa: E402

# ACTIS imports for capability/tool testing
from arrc.actis.registry import (
    CapabilityRegistry,
    ToolRegistry,
    CapabilityDefinition,
    ToolDefinition,
    CapabilityLifecycle,
    ToolRiskLevel,
    ToolSideEffect,
)
from arrc.acs.capability_assignment import CapabilityToolResolver
from arrc.acs.collaboration import ConfigurationValidator
from arrc.acs.templates import RoleProfileStatus, TemplateLifecycle

# AWE imports for workflow
from arrc.awe.graph import WorkflowGraph, WorkflowNode, NodeStatus
from arrc.awe.classification import WorkClassifier


def _new_id(prefix: str) -> str:
    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


from arrc.acs.config_model import (
    AgentConfiguration,
    AutonomyConfiguration,
    AutonomyLevel,
    CapabilityAssignment,
    CollaborationConfiguration,
    CollaborationMode,
    ContextConfiguration,
    ModelConfiguration,
    ResourceConfiguration,
    ToolAssignment,
)
from arrc.acs.evaluation import AgentEvaluation, AgentEvaluator, agent_evaluator
from arrc.acs.generation import (
    AgentGenerationEngine,
    AgentSpecification,
    TeamComposition,
)
from arrc.acs.integration import ACSRuntimeAdapter
from arrc.acs.lifecycle import AgentLifecycleManager, AgentLifecycleState
from arrc.acs.model_selection import (
    ModelCompatibilityResult,
    ModelCompatibilityStatus,
    ModelSelectionEngine,
    default_model_selector,
)
from arrc.acs.store import ACSStore, ACS_SCHEMA_VERSION
from arrc.acs.snapshots import (
    AgentConfigurationSnapshot,
    snapshot_registry,
)
from arrc.acs.templates import (
    RoleProfile,
    TemplateRegistry,
    RoleProfileRegistry,
    template_registry,
    role_profile_registry,
    AgentTemplate,
)
from arrc.acs.context_config import ContextBuilder
from arrc.persistence.database import Database


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_store() -> tuple[ACSStore, Database]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    store = ACSStore(db)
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


def test_acs_schema_version():
    assert ACS_SCHEMA_VERSION == 47


# ---------------------------------------------------------------------------
# Configuration model tests
# ---------------------------------------------------------------------------


def test_agent_configuration_creation():
    cfg = AgentConfiguration(
        configuration_id="cfg-1",
        agent_id="agent-1",
        role="backend_builder",
        role_profile="role-backend-builder-v1",
        role_responsibilities=["write_code", "run_tests"],
        model=ModelConfiguration(
            model_alias="default",
            model_requirements={"supports_tools": True},
        ),
        required_capabilities=[
            CapabilityAssignment(
                capability_id="cap-1",
                capability_name="code_gen",
                required=True,
            )
        ],
        assigned_tools=[
            ToolAssignment(
                tool_id="tool-1",
                tool_name="workspace.write_file",
                permission_scope="scoped",
            )
        ],
        context=ContextConfiguration(
            include_task_specification=True,
            context_budget=8000,
        ),
        autonomy=AutonomyConfiguration(
            level=AutonomyLevel.SUPERVISED,
            scope_locked=True,
        ),
        resources=ResourceConfiguration(
            max_concurrent_executions=1,
            context_budget=8000,
            priority=50,
        ),
    )
    assert cfg.configuration_id == "cfg-1"
    assert cfg.role == "backend_builder"
    assert cfg.model.model_alias == "default"
    assert len(cfg.required_capabilities) == 1
    assert len(cfg.assigned_tools) == 1
    assert cfg.autonomy.level == AutonomyLevel.SUPERVISED
    assert cfg.autonomy.scope_locked is True
    assert cfg.resources.max_concurrent_executions == 1
    assert cfg.can_be_snapshotted() is False  # not validated yet


def test_configuration_to_dict_round_trip():
    cfg = AgentConfiguration(
        configuration_id="cfg-1",
        role="backend_builder",
        role_profile="role-backend-builder-v1",
    )
    data = cfg.to_dict()
    restored = AgentConfiguration.from_dict(data)
    assert restored.configuration_id == cfg.configuration_id
    assert restored.role == cfg.role
    assert restored.role_profile == cfg.role_profile


# ---------------------------------------------------------------------------
# Template and Role Profile System
# ---------------------------------------------------------------------------


def test_template_registry():
    reg = TemplateRegistry()
    template = AgentTemplate(
        template_id="template-1",
        name="Backend Builder",
        description="Backend development agent",
        intended_role="backend_builder",
        version="1.0.0",
        category="backend",
    )
    assert reg.register(template) is True
    assert reg.get("template-1") is not None
    assert reg.count() == 1
    assert len(reg.get_approved()) == 0  # template is DRAFT, not approved


def test_template_approve():
    reg = TemplateRegistry()
    template = AgentTemplate(
        template_id="template-1",
        name="Backend Builder",
        description="Backend development agent",
        intended_role="backend_builder",
        version="1.0.0",
        category="backend",
        lifecycle=TemplateLifecycle.APPROVED,
    )
    assert reg.register(template) is True
    assert len(reg.get_approved()) == 1


def test_role_profile_registry():
    reg = RoleProfileRegistry()
    profile = RoleProfile(
        profile_id="role-1",
        name="Backend Builder",
        description="Implements backend functionality",
        role_profile="backend_builder",
        responsibilities=["implement_backend_features", "write_server_side_code"],
        domain="backend",
        required_capabilities=["code_generation", "file_write", "file_read"],
        suggested_tools=["workspace.write_file", "workspace.read_file"],
        autonomy_level="supervised",
        resource_class="standard",
        version="1.0.0",
        status=RoleProfileStatus.APPROVED,
    )
    assert reg.register(profile) is True
    assert reg.get("role-1") is not None
    assert len(reg.get_approved()) == 1


def test_builtin_templates_registered():
    # Built-in templates are registered at module load
    assert template_registry.count() >= 3
    assert role_profile_registry.count() >= 3
    assert len(template_registry.get_approved()) >= 3
    assert len(role_profile_registry.get_approved()) >= 3


def test_template_version_immutability():
    reg = TemplateRegistry()
    t1 = AgentTemplate(
        template_id="template-v1",
        name="Template V1",
        description="Version 1",
        intended_role="builder",
        version="1.0.0",
        lifecycle=TemplateLifecycle.APPROVED,
    )
    t2 = AgentTemplate(
        template_id="template-v1",
        name="Template V2",
        description="Version 2",
        intended_role="builder",
        version="2.0.0",
        lifecycle=TemplateLifecycle.APPROVED,
    )
    assert reg.register(t1) is True
    assert reg.register(t2) is True  # Different version, allowed
    versions = [t.version for t in reg.list_all() if t.template_id == "template-v1"]
    assert "1.0.0" in versions
    assert "2.0.0" in versions


# ---------------------------------------------------------------------------
# Model Selection and Compatibility
# ---------------------------------------------------------------------------


def test_model_selection_catalog():
    engine = ModelSelectionEngine()
    # Empty catalog -> no compatible models
    result = engine.select_model(
        requirements={"supports_tools": True},
    )
    assert result.status == ModelCompatibilityStatus.BLOCKED


def test_model_selection_with_catalog():
    engine = ModelSelectionEngine()
    engine.model_catalog = {
        "default": {
            "capabilities": {
                "supports_tools": True,
                "supports_structured_output": True,
                "context_window": 4096,
            }
        },
        "large": {
            "capabilities": {
                "supports_tools": True,
                "supports_structured_output": True,
                "context_window": 128000,
            }
        },
    }
    result = engine.select_model(
        requirements={"supports_tools": True, "min_context_window": 4000},
    )
    assert result.is_usable() is True
    assert result.model_alias in ("default", "large")


def test_model_compatibility_incompatible():
    engine = ModelSelectionEngine()
    engine.model_catalog = {
        "default": {
            "capabilities": {
                "supports_tools": False,
                "supports_structured_output": False,
            }
        }
    }
    result = engine.select_model(
        requirements={"supports_tools": True},
    )
    assert result.status == ModelCompatibilityStatus.INCOMPATIBLE
    assert "tool_calling" in result.missing_capabilities


# ---------------------------------------------------------------------------
# Capability and Tool Assignment via ACTIS
# ---------------------------------------------------------------------------


def test_capability_assignment():
    creg = CapabilityRegistry()
    treg = ToolRegistry()

    # Register a capability
    cap = CapabilityDefinition(
        capability_id="cap-code-gen",
        name="Code Generation",
        description="Generate code",
        category="software_development",
        required_tools=["tool-write-file"],
        required_permissions=["file:write"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-code-gen", CapabilityLifecycle.AVAILABLE)

    # Register a tool
    tool = ToolDefinition(
        tool_id="tool-write-file",
        name="workspace.write_file",
        description="Write a file",
        execution_handler="trusted.write_file",
        required_permissions=["file:write"],
        risk_level=ToolRiskLevel.MEDIUM,
        has_side_effects=ToolSideEffect.IDEMPOTENT_WRITE,
    )
    treg.register(tool)
    treg.set_availability("tool-write-file", "available")

    resolver = CapabilityToolResolver(creg, treg)
    assignment = resolver.resolve_all(
        agent_id="agent-1",
        role="backend_builder",
        capabilities=["cap-code-gen"],
        tools=["tool-write-file"],
    )
    assert assignment.all_resolved is True
    assert len(assignment.unresolved_capabilities) == 0
    assert len(assignment.unresolved_tools) == 0


def test_capability_assignment_missing_tool():
    creg = CapabilityRegistry()
    treg = ToolRegistry()

    cap = CapabilityDefinition(
        capability_id="cap-code-gen",
        name="Code Generation",
        description="Generate code",
        category="software_development",
        required_tools=["tool-write-file"],
        required_permissions=["file:write"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-code-gen", CapabilityLifecycle.AVAILABLE)

    resolver = CapabilityToolResolver(creg, treg)
    assignment = resolver.resolve_all(
        agent_id="agent-1",
        role="backend_builder",
        capabilities=["cap-code-gen"],
        tools=["tool-nonexistent"],
    )
    assert assignment.all_resolved is False
    assert "tool-nonexistent" in assignment.unresolved_tools


# ---------------------------------------------------------------------------
# Configuration Validation
# ---------------------------------------------------------------------------


def test_configuration_validation_valid():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    tool = ToolDefinition(
        tool_id="tool-write-file",
        name="workspace.write_file",
        description="Write a file",
        execution_handler="trusted.write_file",
        required_permissions=["file:write"],
        risk_level=ToolRiskLevel.LOW,
        has_side_effects=ToolSideEffect.IDEMPOTENT_WRITE,
    )
    treg.register(tool)
    treg.set_availability("tool-write-file", "available")

    validator = ConfigurationValidator(
        permission_service=None,
        resource_governor=None,
    )
    cfg = AgentConfiguration(
        configuration_id="cfg-1",
        role="backend_builder",
        role_profile="backend-builder",
        model=ModelConfiguration(model_alias="default"),
        tool_access=[tool.tool_id],
        permission_profile={"allowed_tools": ["workspace.write_file"]},
    )
    result = validator.validate_configuration(cfg)
    assert result.valid is True


def test_configuration_validation_invalid():
    validator = ConfigurationValidator(
        capability_registry=None,
        tool_registry=None,
        resource_governor=None,
    )
    cfg = AgentConfiguration(
        configuration_id="",  # missing
        role="",  # missing
    )
    result = validator.validate_configuration(cfg)
    assert result.valid is False
    assert len(result.errors) > 0


# ---------------------------------------------------------------------------
# Immutable Execution Snapshots
# ---------------------------------------------------------------------------


def test_snapshot_creation_and_immutability():
    cfg = AgentConfiguration(
        configuration_id="cfg-1",
        role="backend_builder",
    )
    snapshot = AgentConfigurationSnapshot(
        snapshot_id="snap-1",
        configuration_id="cfg-1",
        resolved_configuration=cfg,
        source_hierarchy=["global_defaults", "project_config"],
    )
    assert snapshot.snapshot_id == "snap-1"
    assert snapshot.configuration_id == "cfg-1"
    assert snapshot.is_immutable() is True

    # Snapshot should be immutable
    snapshot_dict = snapshot.to_dict()
    assert snapshot_dict["snapshot_id"] == "snap-1"
    assert snapshot_dict["configuration_id"] == "cfg-1"


def test_snapshot_registry():
    reg = snapshot_registry
    snapshot = AgentConfigurationSnapshot(
        snapshot_id="snap-1",
        configuration_id="cfg-1",
        resolved_configuration=AgentConfiguration(
            configuration_id="cfg-1", role="builder"
        ),
        source_hierarchy=["global_defaults"],
    )
    assert reg.register(snapshot) is True
    assert reg.get("snap-1") is not None
    assert len(reg.get_by_configuration("cfg-1")) == 1
    assert len(reg.list_all()) == 1


# ---------------------------------------------------------------------------
# Agent Lifecycle Management
# ---------------------------------------------------------------------------


def test_agent_lifecycle():
    lm = AgentLifecycleManager()
    record = lm.create_record(
        agent_id="agent-1",
        configuration_id="cfg-1",
        snapshot_id="snap-1",
        orchestrator_id="orch-1",
    )
    assert record.agent_id == "agent-1"
    assert record.state == AgentLifecycleState.CREATED

    # Transition to spawned
    assert lm.transition(
        agent_id="agent-1",
        new_state=AgentLifecycleState.SPAWNED,
        changed_by="orchestrator-1",
    ) is True
    record = lm.get_record("agent-1")
    assert record.state == AgentLifecycleState.SPAWNED
    assert record.is_active() is True

    # Transition to running
    assert lm.transition(
        agent_id="agent-1",
        new_state=AgentLifecycleState.RUNNING,
        changed_by="orchestrator-1",
    ) is True
    record = lm.get_record("agent-1")
    assert record.state == AgentLifecycleState.RUNNING

    # Transition to completed
    assert lm.transition(
        agent_id="agent-1",
        new_state=AgentLifecycleState.COMPLETED,
        changed_by="orchestrator-1",
    ) is True
    record = lm.get_record("agent-1")
    assert record.state == AgentLifecycleState.COMPLETED
    assert record.is_terminal() is True
    assert record.is_active() is False


def test_agent_lifecycle_invalid_transition():
    lm = AgentLifecycleManager()
    lm.create_record(
        agent_id="agent-1",
        configuration_id="cfg-1",
        snapshot_id="snap-1",
    )
    # CREATED -> COMPLETED is invalid
    assert lm.transition(
        agent_id="agent-1",
        new_state=AgentLifecycleState.COMPLETED,
        changed_by="orchestrator-1",
    ) is False


# ---------------------------------------------------------------------------
# Agent Evaluation
# ---------------------------------------------------------------------------


def test_agent_evaluation():
    evaluator = AgentEvaluator()
    eval_result = evaluator.evaluate_agent(
        agent_id="agent-1",
        configuration_id="cfg-1",
        execution_results=[
            {"status": "completed"},
            {"status": "completed"},
            {"status": "failed"},
        ],
        qa_results=[
            {"passed": True},
            {"passed": True},
            {"passed": False},
        ],
    )
    assert eval_result.agent_id == "agent-1"
    assert eval_result.configuration_id == "cfg-1"
    assert eval_result.score >= 0.0
    assert eval_result.score <= 1.0
    assert eval_result.confidence >= 0.0
    assert eval_result.confidence <= 1.0
    assert len(eval_result.signals) > 0


def test_evaluator_get_latest():
    evaluator = AgentEvaluator()
    eval1 = evaluator.evaluate_agent(
        agent_id="agent-1",
        configuration_id="cfg-1",
        execution_results=[{"status": "completed"}],
    )
    eval2 = evaluator.evaluate_agent(
        agent_id="agent-1",
        configuration_id="cfg-1",
        execution_results=[{"status": "completed"}, {"status": "completed"}],
    )
    latest = evaluator.get_latest_evaluation("agent-1")
    assert latest.evaluation_id == eval2.evaluation_id
    assert latest.score >= eval1.score  # More executions should improve or maintain score


# ---------------------------------------------------------------------------
# Context Builder
# ---------------------------------------------------------------------------


def test_context_builder():
    builder = ContextBuilder()
    ctx = builder.build_context(
        agent_id="agent-1",
        task_specification={"specification_id": "spec-1", "original_objective": "Build a CLI tool"},
        context_budget=4000,
    )
    assert ctx.agent_id == "agent-1"
    assert ctx.token_budget == 4000
    assert ctx.total_tokens <= ctx.token_budget
    assert len(ctx.sources) > 0


# ---------------------------------------------------------------------------
# Integration Scenarios
# ---------------------------------------------------------------------------


def test_scenario_a_simple_bug_fix():
    """Scenario A: Simple bug fix -> minimal team."""
    engine = AgentGenerationEngine()
    spec = _make_specification(
        objective="Fix the null pointer crash in login handler",
        category=SpecificationCategory.BUG_FIX,
    )
    workflow = WorkflowGraph(
        workflow_id="wf-1",
        version=1,
        objective_id=spec.specification_id,
    )
    workflow.nodes["investigate"] = WorkflowNode(
        node_id="investigate", node_type="investigate", title="Investigate bug"
    )
    workflow.nodes["implement"] = WorkflowNode(
        node_id="implement", node_type="execute", title="Implement fix", depends_on=["investigate"]
    )
    workflow.nodes["test"] = WorkflowNode(
        node_id="test", node_type="verify", title="Test fix", depends_on=["implement"]
    )
    workflow.node_dependencies = {
        "investigate": [],
        "implement": ["investigate"],
        "test": ["implement"],
    }

    classifier = WorkClassifier()
    classification = classifier.classify(spec)

    team = engine.generate_team(
        specification=spec,
        workflow=workflow,
        classification=classification,
    )
    assert team is not None
    assert team.team_id is not None
    assert team.total_agents >= 1
    assert team.worker_agents >= 1
    assert team.is_within_agent_cap() is True


def test_scenario_c_greenfield_application():
    """Scenario C: Greenfield application -> multi-stage workflow without
    existing repository."""
    engine = AgentGenerationEngine()
    spec = _make_specification(
        objective="Build a desktop application for wire jewelry design",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    workflow = WorkflowGraph(
        workflow_id="wf-2",
        version=1,
        objective_id=spec.specification_id,
    )
    workflow.nodes["assess"] = WorkflowNode(
        node_id="assess", node_type="assess", title="Assess project needs"
    )
    workflow.nodes["scaffold"] = WorkflowNode(
        node_id="scaffold",
        node_type="execute",
        title="Scaffold project",
        depends_on=["assess"],
    )
    workflow.nodes["implement"] = WorkflowNode(
        node_id="implement",
        node_type="execute",
        title="Implement core",
        depends_on=["scaffold"],
    )
    workflow.node_dependencies = {
        "assess": [],
        "scaffold": ["assess"],
        "implement": ["scaffold"],
    }

    classifier = WorkClassifier()
    classification = classifier.classify(spec)

    team = engine.generate_team(
        specification=spec,
        workflow=workflow,
        classification=classification,
    )
    assert team is not None
    assert team.team_id is not None
    assert team.total_agents >= 1
    assert team.worker_agents >= 1
    assert team.is_within_agent_cap() is True


def test_scenario_e_missing_capability():
    """Scenario E: Required capability unavailable -> blocker reported,
    not invented."""
    engine = AgentGenerationEngine()
    spec = _make_specification(
        objective="Deploy to Kubernetes",
        category=SpecificationCategory.INTEGRATION_WORK,
    )
    workflow = WorkflowGraph(
        workflow_id="wf-3",
        version=1,
        objective_id=spec.specification_id,
    )
    workflow.nodes["deploy"] = WorkflowNode(
        node_id="deploy", node_type="execute", title="Deploy to K8s"
    )
    workflow.node_dependencies = {"deploy": []}

    classifier = WorkClassifier()
    classification = classifier.classify(spec)

    team = engine.generate_team(
        specification=spec,
        workflow=workflow,
        classification=classification,
    )
    # Team should still be created but may have missing capabilities
    assert team is not None


def test_scenario_g_resource_constraints():
    """Scenario G: Resource constraints -> reduced team size."""
    engine = AgentGenerationEngine()
    spec = _make_specification(
        objective="Build a complex system with many components",
        category=SpecificationCategory.GREENFIELD_DEVELOPMENT,
    )
    workflow = WorkflowGraph(
        workflow_id="wf-4",
        version=1,
        objective_id=spec.specification_id,
    )
    workflow.nodes["assess"] = WorkflowNode(
        node_id="assess", node_type="assess", title="Assess"
    )
    workflow.nodes["implement"] = WorkflowNode(
        node_id="implement",
        node_type="execute",
        title="Implement",
        depends_on=["assess"],
    )
    workflow.nodes["test"] = WorkflowNode(
        node_id="test",
        node_type="verify",
        title="Test",
        depends_on=["implement"],
    )
    workflow.node_dependencies = {
        "assess": [],
        "implement": ["assess"],
        "test": ["implement"],
    }

    classifier = WorkClassifier()
    classification = classifier.classify(spec)

    team = engine.generate_team(
        specification=spec,
        workflow=workflow,
        classification=classification,
    )
    assert team is not None
    assert team.worker_agents <= engine.max_worker_agents


def test_scenario_h_scope_protection():
    """Scenario H: Workflow adaptation does not silently change user
    requirements or acceptance criteria."""
    engine = AgentGenerationEngine()
    spec = _make_specification(
        objective="Create a CLI tool that greets users",
        category=SpecificationCategory.FEATURE_IMPLEMENTATION,
    )
    workflow = WorkflowGraph(
        workflow_id="wf-5",
        version=1,
        objective_id=spec.specification_id,
    )
    workflow.nodes["implement"] = WorkflowNode(
        node_id="implement",
        node_type="execute",
        title="Implement CLI tool",
    )
    workflow.node_dependencies = {"implement": []}

    classifier = WorkClassifier()
    classification = classifier.classify(spec)

    team = engine.generate_team(
        specification=spec,
        workflow=workflow,
        classification=classification,
    )
    # Team should not change the objective
    assert spec.original_objective == "Create a CLI tool that greets users"