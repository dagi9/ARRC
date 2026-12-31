"""Lifecycle and ownership boundaries for the NG1 architecture.

Defines:
1. Canonical lifecycle stages for objectives, workflows, tasks, agents,
   workspaces, and verification runs.
2. An explicit ownership matrix mapping every architectural responsibility
   to its sole owner, so no component silently assumes another's
   responsibilities.
3. A validation helper that checks a proposed assignment against the matrix.

The existing ARRC Core Orchestrator remains the central execution and
coordination authority. None of these definitions introduce a competing
lifecycle owner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Lifecycle stages
# ---------------------------------------------------------------------------


class ObjectiveLifecycle(str, Enum):
    SUBMITTED = "submitted"
    SPECIFIED = "specified"
    PLANNED = "planned"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowLifecycle(str, Enum):
    PLANNED = "planned"
    VALIDATED = "validated"
    RUNNING = "running"
    ADAPTED = "adapted"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentLifecycle(str, Enum):
    CONFIGURED = "configured"
    SPAWNED = "spawned"
    ASSIGNED = "assigned"
    RUNNING = "running"
    IDLE = "idle"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"


class WorkspaceLifecycle(str, Enum):
    CREATED = "created"
    ACTIVE = "active"
    LOCKED = "locked"
    ARCHIVED = "archived"


class VerificationLifecycle(str, Enum):
    PLANNED = "planned"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    CORRECTING = "correcting"


# ---------------------------------------------------------------------------
# Ownership matrix
# ---------------------------------------------------------------------------

# Each entry: responsibility -> owning component.
# The owner is the sole authority for that responsibility; other components
# must request or observe, not assume.
OWNERSHIP_MATRIX: dict[str, str] = {
    # Central authority
    "coordinate_engineering_objective": "orchestrator",
    "delegate_task": "orchestrator",
    "execute_task": "agent_runtime",
    "enforce_workflow": "orchestrator",
    # Infrastructure (owned by Desktop / Runtime Supervisor)
    "manage_redis_lifecycle": "runtime_supervisor",
    "manage_litellm_lifecycle": "runtime_supervisor",
    "manage_orchestrator_process": "backend_client",
    "manage_kilo_mcp_client": "kilo",
    # External interface
    "serve_mcp_interface": "arrc_mcp",
    # Agent concerns
    "resolve_agent_configuration": "acs",
    "spawn_agent": "agent_registry",
    "configure_agent_permissions": "permission_service",
    "admit_agent_resource": "resource_governor",
    # Workflow
    "plan_workflow": "awe",
    "validate_workflow": "awe",
    "adapt_workflow": "awe",
    # Project intelligence
    "index_repository": "pis",
    "maintain_project_model": "pis",
    "record_architectural_decision": "pis",
    # Capabilities / tools
    "register_capability": "actis",
    "register_tool": "actis",
    "validate_tool_call": "actis",
    # Collaboration
    "form_engineering_team": "mmaed",
    "route_collaboration_request": "mmaed",
    "track_contribution": "mmaed",
    # Workspace
    "create_project_workspace": "ewis",
    "create_agent_workspace": "ewis",
    "manage_file_ownership": "ewis",
    "integrate_change_set": "ewis",
    # Verification
    "plan_verification": "cefs",
    "run_verification": "cefs",
    "report_regression": "cefs",
    # Execution evidence
    "record_execution_event": "elrs",
    "create_execution_checkpoint": "elrs",
    "replay_execution": "elrs",
}


@dataclass
class OwnershipAssignment:
    """A proposed or actual assignment of a responsibility to a component."""

    responsibility: str
    assigned_to: str
    declared_owner: str
    authorized: bool
    reason: str = ""


def validate_assignment(responsibility: str, assigned_to: str) -> OwnershipAssignment:
    """Validate that ``assigned_to`` is the declared owner of ``responsibility``.

    Returns an :class:`OwnershipAssignment` with ``authorized=True`` only when
    the assignee matches the ownership matrix. Any mismatch is flagged as
    unauthorized to prevent competing lifecycle owners.
    """
    declared_owner = OWNERSHIP_MATRIX.get(responsibility)
    if declared_owner is None:
        return OwnershipAssignment(
            responsibility=responsibility,
            assigned_to=assigned_to,
            declared_owner="unassigned",
            authorized=False,
            reason="responsibility not in ownership matrix",
        )
    authorized = assigned_to == declared_owner
    reason = (
        "authorized owner"
        if authorized
        else f"competing owner: {declared_owner} is the sole authority"
    )
    return OwnershipAssignment(
        responsibility=responsibility,
        assigned_to=assigned_to,
        declared_owner=declared_owner,
        authorized=authorized,
        reason=reason,
    )


def audit_assignments(
    assignments: dict[str, str],
) -> list[OwnershipAssignment]:
    """Audit a dict of responsibility -> component assignments.

    Returns a list of :class:`OwnershipAssignment` for each, flagging any
    unauthorized (competing) assignments.
    """
    return [
        validate_assignment(resp, owner) for resp, owner in assignments.items()
    ]


def unauthorized_assignments(
    assignments: dict[str, str],
) -> list[OwnershipAssignment]:
    """Return only the unauthorized assignments from an audit."""
    return [a for a in audit_assignments(assignments) if not a.authorized]


# ---------------------------------------------------------------------------
# Component responsibilities summary
# ---------------------------------------------------------------------------

COMPONENT_RESPONSIBILITIES: dict[str, list[str]] = {
    "orchestrator": [
        "coordinate_engineering_objective",
        "delegate_task",
        "execute_task",
        "enforce_workflow",
    ],
    "runtime_supervisor": [
        "manage_redis_lifecycle",
        "manage_litellm_lifecycle",
    ],
    "backend_client": ["manage_orchestrator_process"],
    "kilo": ["manage_kilo_mcp_client"],
    "arrc_mcp": ["serve_mcp_interface"],
    "acs": [
        "resolve_agent_configuration",
        "configure_agent_permissions",
    ],
    "agent_registry": ["spawn_agent"],
    "permission_service": [],
    "resource_governor": ["admit_agent_resource"],
    "awe": ["plan_workflow", "validate_workflow", "adapt_workflow"],
    "pis": [
        "index_repository",
        "maintain_project_model",
        "record_architectural_decision",
    ],
    "actis": ["register_capability", "register_tool", "validate_tool_call"],
    "mmaed": [
        "form_engineering_team",
        "route_collaboration_request",
        "track_contribution",
    ],
    "ewis": [
        "create_project_workspace",
        "create_agent_workspace",
        "manage_file_ownership",
        "integrate_change_set",
    ],
    "cefs": [
        "plan_verification",
        "run_verification",
        "report_regression",
    ],
    "elrs": [
        "record_execution_event",
        "create_execution_checkpoint",
        "replay_execution",
    ],
    "agent_runtime": ["execute_task"],
}

# Lifecycle stage registries by domain.
OBJECTIVE_STAGES = [s.value for s in ObjectiveLifecycle]
WORKFLOW_STAGES = [s.value for s in WorkflowLifecycle]
AGENT_STAGES = [s.value for s in AgentLifecycle]
WORKSPACE_STAGES = [s.value for s in WorkspaceLifecycle]
VERIFICATION_STAGES = [s.value for s in VerificationLifecycle]

# The hard agent cap preserved from ARRC 2.x and carried into NG1.
MAX_AGENTS_INCLUDING_ORCHESTRATOR = 7
MAX_WORKER_AGENTS = 6
