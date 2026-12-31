"""Tests for arrc.engineering.identifiers — strongly-typed engineering IDs."""

import pytest

from arrc.engineering.identifiers import (
    AgentConfigurationID,
    AgentID,
    ArtifactID,
    CapabilityID,
    ChangeSetID,
    CheckpointID,
    ConfigurationSnapshotID,
    EngineeringID,
    ExecutionEventID,
    ExecutionSessionID,
    ObjectiveID,
    ProjectID,
    SpecificationID,
    TaskID,
    TeamID,
    ToolID,
    VerificationRunID,
    WorkflowID,
    WorkspaceID,
    new_id,
)


def test_generated_ids_have_prefix():
    assert ProjectID.generate().prefix == "proj"
    assert ObjectiveID.generate().prefix == "obj"
    assert SpecificationID.generate().prefix == "spec"
    assert WorkflowID.generate().prefix == "wf"
    assert TaskID.generate().prefix == "task"
    assert TeamID.generate().prefix == "team"
    assert AgentID.generate().prefix == "agent"


def test_ids_are_type_distinct():
    p = ProjectID.generate()
    t = TaskID.generate()
    assert type(p) is ProjectID
    assert type(t) is TaskID
    assert p != t


def test_ids_are_string_serializable():
    pid = ProjectID.generate()
    assert isinstance(str(pid), str)
    assert pid.startswith("proj-")


def test_empty_id_rejected():
    for cls in (ProjectID, TaskID, AgentID):
        with pytest.raises(ValueError):
            cls("")
        with pytest.raises(ValueError):
            cls("   ")
        with pytest.raises(ValueError):
            cls(None)  # type: ignore[arg-type]


def test_round_trip():
    pid = ProjectID.generate()
    assert ProjectID(str(pid)) == pid


def test_new_id_legacy():
    nid = new_id("evt")
    assert nid.startswith("evt-")
    assert len(nid) == len("evt-") + 12
