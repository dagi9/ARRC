"""Tests for arrc.engineering.data_models — shared data contracts."""

import pytest

from arrc.engineering.data_models import (
    EngineeringSpecification,
    Requirement,
    WorkflowGraph,
    WorkflowNode,
    NodeType,
    AgentConfiguration,
    AgentConfigurationSnapshot,
    PermissionProfile,
    AutonomyLevel,
    Provenance,
    VerificationStatus,
)
from arrc.engineering.identifiers import (
    AgentConfigurationID,
    AgentID,
    ArtifactID,
    CapabilityID,
    CheckpointID,
    ConfigurationSnapshotID,
    ObjectiveID,
    ProjectID,
    SpecificationID,
    TaskID,
    ToolID,
    VerificationRunID,
    WorkflowID,
)


def test_specification_round_trip():
    spec = EngineeringSpecification(
        specification_id=SpecificationID.generate(),
        objective_id=ObjectiveID.generate(),
        project_id=ProjectID.generate(),
        objective="Create a CLI tool",
        requirements=[
            Requirement(requirement_id="r1", description="parse args")
        ],
        risk_classification="LOW",
    )
    data = spec.to_dict()
    restored = EngineeringSpecification.from_dict(data)
    assert restored.specification_id == spec.specification_id
    assert restored.objective == "Create a CLI tool"
    assert restored.risk_classification == "LOW"
    assert len(restored.requirements) == 1


def test_workflow_graph_validation():
    wf = WorkflowGraph(
        workflow_id=WorkflowID.generate(),
        version=1,
        objective_id=ObjectiveID.generate(),
    )
    assert wf.workflow_id.prefix == "wf"
    assert wf.version == 1
    data = wf.to_dict()
    restored = WorkflowGraph.from_dict(data)
    assert restored.workflow_id == wf.workflow_id


def test_workflow_node_added():
    wf = WorkflowGraph(
        workflow_id=WorkflowID.generate(),
        version=1,
        objective_id=ObjectiveID.generate(),
    )
    node = WorkflowNode(
        node_id="n1",
        node_type=NodeType.EXECUTE,
        title="Execute task",
        depends_on=["n0"],
        required_capabilities=[CapabilityID.generate()],
    )
    wf.nodes["n1"] = node
    assert len(wf.nodes) == 1
    assert wf.nodes["n1"].node_type == NodeType.EXECUTE


def test_agent_configuration_round_trip():
    cfg = AgentConfiguration(
        configuration_id=AgentConfigurationID.generate(),
        role_profile="backend_builder",
        model_alias="default",
        capabilities=[CapabilityID.generate()],
        tool_access=[ToolID.generate()],
        autonomy_level=AutonomyLevel.SUPERVISED,
        permission_profile=PermissionProfile(shell_access=False),
    )
    data = cfg.to_dict()
    restored = AgentConfiguration.from_dict(data)
    assert restored.role_profile == "backend_builder"
    assert restored.autonomy_level == AutonomyLevel.SUPERVISED
    assert restored.permission_profile.shell_access is False


def test_configuration_snapshot_immutable_record():
    cfg = AgentConfiguration(
        configuration_id=AgentConfigurationID.generate(),
    )
    snap = AgentConfigurationSnapshot(
        snapshot_id=ConfigurationSnapshotID.generate(),
        configuration_id=cfg.configuration_id,
        resolved_configuration=cfg,
        source_hierarchy=["global_defaults", "project_config"],
    )
    data = snap.to_dict()
    restored = AgentConfigurationSnapshot.from_dict(data)
    assert restored.snapshot_id == snap.snapshot_id
    assert restored.source_hierarchy == ["global_defaults", "project_config"]


def test_enum_values():
    assert Provenance.DISCOVERED == "discovered"
    assert VerificationStatus.PASSED == "passed"
    assert AutonomyLevel.AUTONOMOUS == "autonomous"
