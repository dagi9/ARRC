"""Tests for arrc.engineering.governance — security and resource governance."""

import pytest

from arrc.engineering.governance import (
    SecurityPolicy,
    ResourcePolicy,
    SecurityContext,
    EnforcementPoint,
    PolicyDecision,
    EnforcementResult,
    GovernanceEngine,
)
from arrc.engineering.identifiers import AgentID, ToolID, WorkspaceID


def test_tool_allowed_secure_by_default():
    policy = SecurityPolicy()
    # No role registered => deny all (secure by default)
    assert policy.tool_allowed("builder", ToolID.generate()) is False


def test_tool_allowed_explicit_allow():
    tool = ToolID.generate()
    policy = SecurityPolicy(
        role_tool_permissions={"builder": {tool}},
    )
    assert policy.tool_allowed("builder", tool) is True


def test_denied_takes_precedence():
    tool = ToolID.generate()
    policy = SecurityPolicy(
        role_tool_permissions={"builder": {tool}},
        role_denied_tools={"builder": {tool}},
    )
    assert policy.tool_allowed("builder", tool) is False


def test_workspace_access_allowed():
    ws = WorkspaceID.generate()
    agent = AgentID.generate()
    policy = SecurityPolicy(workspace_agent_access={ws: {agent}})
    assert policy.workspace_access_allowed(ws, agent) is True
    assert policy.workspace_access_allowed(ws, AgentID.generate()) is False


def test_shell_access_default_denied():
    policy = SecurityPolicy()
    assert policy.shell_access_allowed("builder") is False
    policy2 = SecurityPolicy(shell_access_by_role={"builder": True})
    assert policy2.shell_access_allowed("builder") is True


def test_inference_policy_zero_cost():
    policy = SecurityPolicy()
    assert policy.inference_policy.value == "zero_cost"
    assert policy.prohibit_direct_provider_calls is True
    assert policy.prohibit_paid_fallback is True


def test_resource_policy_agent_cap():
    policy = ResourcePolicy()
    assert policy.max_agents_including_orchestrator == 7
    assert policy.max_worker_agents == 6
    assert policy.agent_capacity_available(6) is True
    assert policy.agent_capacity_available(7) is False


def test_governance_engine_enforce_tool_permission():
    engine = GovernanceEngine()
    ctx = SecurityContext(role="builder", tool_id=ToolID.generate())
    result = engine.enforce(EnforcementPoint.TOOL_PERMISSION, ctx)
    assert result.decision == PolicyDecision.DENIED  # secure by default

    engine2 = GovernanceEngine(
        security_policy=SecurityPolicy(
            role_tool_permissions={"builder": {ctx.tool_id}}
        )
    )
    result2 = engine2.enforce(EnforcementPoint.TOOL_PERMISSION, ctx)
    assert result2.decision == PolicyDecision.ALLOWED


def test_governance_engine_replay_conditional():
    engine = GovernanceEngine()
    result = engine.enforce(EnforcementPoint.REPLAY_OPERATION, SecurityContext())
    assert result.decision == PolicyDecision.CONDITIONAL
    assert "side effects not blindly repeated" in result.reason


def test_governance_engine_model_generated_workflow_denied():
    engine = GovernanceEngine()
    ctx = SecurityContext(is_model_generated=True)
    result = engine.enforce(EnforcementPoint.WORKFLOW_EXECUTION, ctx)
    assert result.decision == PolicyDecision.DENIED


def test_resource_capacity_check():
    engine = GovernanceEngine()
    result = engine.check_resource_capacity(6)
    assert result.decision == PolicyDecision.ALLOWED
    result2 = engine.check_resource_capacity(7)
    assert result2.decision == PolicyDecision.DENIED
