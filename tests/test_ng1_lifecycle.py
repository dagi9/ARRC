"""Tests for arrc.engineering.lifecycle — lifecycle and ownership."""

import pytest

from arrc.engineering.lifecycle import (
    OWNERSHIP_MATRIX,
    COMPONENT_RESPONSIBILITIES,
    validate_assignment,
    audit_assignments,
    unauthorized_assignments,
    MAX_AGENTS_INCLUDING_ORCHESTRATOR,
    MAX_WORKER_AGENTS,
    ObjectiveLifecycle,
    AgentLifecycle,
)


def test_agent_cap():
    assert MAX_AGENTS_INCLUDING_ORCHESTRATOR == 7
    assert MAX_WORKER_AGENTS == 6


def test_objective_lifecycle_stages():
    assert ObjectiveLifecycle.SUBMITTED == "submitted"
    assert ObjectiveLifecycle.COMPLETED == "completed"
    assert ObjectiveLifecycle.FAILED == "failed"


def test_agent_lifecycle_stages():
    assert AgentLifecycle.SPAWNED == "spawned"
    assert AgentLifecycle.STOPPED == "stopped"


def test_ownership_matrix_has_orchestrator_central():
    assert OWNERSHIP_MATRIX["coordinate_engineering_objective"] == "orchestrator"
    assert OWNERSHIP_MATRIX["delegate_task"] == "orchestrator"
    assert OWNERSHIP_MATRIX["enforce_workflow"] == "orchestrator"


def test_ownership_matrix_no_competing_owners():
    # No two responsibilities map to different owners ambiguously; each
    # responsibility has exactly one owner.
    owners = set(OWNERSHIP_MATRIX.values())
    assert "orchestrator" in owners
    assert "kilo" in owners
    assert "arrc_mcp" in owners
    assert "runtime_supervisor" in owners
    assert "acs" in owners
    assert "elrs" in owners


def test_validate_assignment_authorized():
    result = validate_assignment("coordinate_engineering_objective", "orchestrator")
    assert result.authorized is True
    assert result.declared_owner == "orchestrator"


def test_validate_assignment_unauthorized():
    result = validate_assignment("coordinate_engineering_objective", "awe")
    assert result.authorized is False
    assert result.declared_owner == "orchestrator"
    assert "competing owner" in result.reason


def test_validate_assignment_unknown():
    result = validate_assignment("does_not_exist", "orchestrator")
    assert result.authorized is False
    assert result.declared_owner == "unassigned"


def test_audit_assignments():
    assignments = {
        "coordinate_engineering_objective": "orchestrator",
        "plan_workflow": "awe",
        "serve_mcp_interface": "arrc_mcp",
    }
    audited = audit_assignments(assignments)
    assert all(a.authorized for a in audited)
    assert unauthorized_assignments(assignments) == []


def test_audit_catches_competing_owner():
    assignments = {
        "coordinate_engineering_objective": "awe",  # wrong: orchestrator owns
    }
    bad = unauthorized_assignments(assignments)
    assert len(bad) == 1
    assert bad[0].authorized is False


def test_component_responsibilities_non_empty():
    assert "orchestrator" in COMPONENT_RESPONSIBILITIES
    assert len(COMPONENT_RESPONSIBILITIES["orchestrator"]) > 0
