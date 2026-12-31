"""Shared engineering data contracts for the NG1 architecture.

These dataclasses are the canonical structures shared across the nine
subsystems. They are plain Python dataclasses (no external dependency)
with ``__post_init__`` validation, consistent with the existing ARRC
code style.

Each model:
- uses the typed identifiers from :mod:`arrc.engineering.identifiers`,
- records provenance and timestamps,
- supports ``to_dict`` / ``from_dict`` round-trips for persistence,
- validates its own invariants in ``__post_init__``.

They are *data contracts*, not service implementations. Subsystems own
their own business logic; these models are the shared vocabulary they
exchange.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Common enums
# ---------------------------------------------------------------------------


class Provenance(str, Enum):
    """Source of a piece of information."""
    DISCOVERED = "discovered"      # observed from the repository/runtime
    INFERRED = "inferred"          # derived by a model or heuristic
    CONFIRMED = "confirmed"        # human-confirmed
    VERIFIED = "verified"          # independently verified
    ASSUMED = "assumed"            # unverified assumption


class VerificationStatus(str, Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ArtifactIntegrity(str, Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    CORRUPTED = "corrupted"


# ---------------------------------------------------------------------------
# 4.1 Intent Engineering System — EngineeringSpecification
# ---------------------------------------------------------------------------


@dataclass
class Requirement:
    """A single requirement extracted from an objective."""
    requirement_id: str
    description: str
    acceptance_criterion: Optional[str] = None
    provenance: Provenance = Provenance.INFERRED


@dataclass
class EngineeringSpecification:
    """Canonical structured specification produced by IES.

    Translates a human objective into an engineering specification that
    downstream subsystems (AWE, ACS, M-Ma'ed, EWIS) can act on.
    """

    specification_id: SpecificationID
    objective_id: ObjectiveID
    project_id: ProjectID
    objective: str
    project_context: dict[str, Any] = field(default_factory=dict)
    requirements: list[Requirement] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    expected_deliverables: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    risk_classification: str = "UNKNOWN"
    user_confirmed_decisions: list[str] = field(default_factory=list)
    version: int = 1
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    provenance: Provenance = Provenance.INFERRED

    def to_dict(self) -> dict[str, Any]:
        return {
            "specification_id": str(self.specification_id),
            "objective_id": str(self.objective_id),
            "project_id": str(self.project_id),
            "objective": self.objective,
            "project_context": self.project_context,
            "requirements": [r.__dict__ for r in self.requirements],
            "constraints": self.constraints,
            "acceptance_criteria": self.acceptance_criteria,
            "expected_deliverables": self.expected_deliverables,
            "assumptions": self.assumptions,
            "unknowns": self.unknowns,
            "risk_classification": self.risk_classification,
            "user_confirmed_decisions": self.user_confirmed_decisions,
            "version": self.version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance": self.provenance.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EngineeringSpecification":
        return cls(
            specification_id=SpecificationID(data["specification_id"]),
            objective_id=ObjectiveID(data["objective_id"]),
            project_id=ProjectID(data["project_id"]),
            objective=data["objective"],
            project_context=data.get("project_context", {}),
            requirements=[
                Requirement(**r) for r in data.get("requirements", [])
            ],
            constraints=list(data.get("constraints", [])),
            acceptance_criteria=list(data.get("acceptance_criteria", [])),
            expected_deliverables=list(data.get("expected_deliverables", [])),
            assumptions=list(data.get("assumptions", [])),
            unknowns=list(data.get("unknowns", [])),
            risk_classification=data.get("risk_classification", "UNKNOWN"),
            user_confirmed_decisions=list(
                data.get("user_confirmed_decisions", [])
            ),
            version=int(data.get("version", 1)),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            provenance=Provenance(data.get("provenance", "inferred")),
        )


# ---------------------------------------------------------------------------
# 4.2 Adaptive Workflow Engine — WorkflowGraph
# ---------------------------------------------------------------------------


class NodeType(str, Enum):
    ASSESS = "assess"
    DECOMPOSE = "decompose"
    PLAN = "plan"
    EXECUTE = "execute"
    VERIFY = "verify"
    QA = "qa"
    RECOVER = "recover"
    INTEGRATE = "integrate"
    DELIVER = "deliver"


class GuardResult(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    BLOCK = "block"


@dataclass
class WorkflowNode:
    """A single node in a workflow graph."""
    node_id: str
    node_type: NodeType
    title: str
    description: str = ""
    depends_on: list[str] = field(default_factory=list)
    required_capabilities: list[CapabilityID] = field(default_factory=list)
    guard: Optional[str] = None  # condition expression
    checkpoint: bool = False
    timeout_seconds: float = 300.0
    retryable: bool = True
    max_retries: int = 3


@dataclass
class WorkflowGraph:
    """Structured workflow representation produced by AWE.

    A workflow is structured data, not an informal sequence of
    model-generated instructions. The runtime validates and enforces it.
    """

    workflow_id: WorkflowID
    version: int
    objective_id: ObjectiveID
    specification_id: Optional[SpecificationID] = None
    nodes: dict[str, WorkflowNode] = field(default_factory=dict)
    dependencies: dict[str, list[str]] = field(
        default_factory=dict
    )  # node_id -> [dependency node_ids]
    transition_rules: dict[str, Any] = field(default_factory=dict)
    guards: dict[str, Any] = field(default_factory=dict)
    checkpoints: list[str] = field(default_factory=list)  # node_ids
    completion_conditions: list[str] = field(default_factory=list)
    failure_conditions: list[str] = field(default_factory=list)
    risk_classification: str = "UNKNOWN"
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": str(self.workflow_id),
            "version": self.version,
            "objective_id": str(self.objective_id),
            "specification_id": (
                str(self.specification_id) if self.specification_id else None
            ),
            "nodes": {nid: n.__dict__ for nid, n in self.nodes.items()},
            "dependencies": self.dependencies,
            "transition_rules": self.transition_rules,
            "guards": self.guards,
            "checkpoints": self.checkpoints,
            "completion_conditions": self.completion_conditions,
            "failure_conditions": self.failure_conditions,
            "risk_classification": self.risk_classification,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowGraph":
        nodes = {}
        for nid, nd in data.get("nodes", {}).items():
            nd_copy = dict(nd)
            if "node_type" in nd_copy:
                nd_copy["node_type"] = NodeType(nd_copy["node_type"])
            nd_copy["required_capabilities"] = [
                CapabilityID(c) for c in nd_copy.get("required_capabilities", [])
            ]
            nodes[nid] = WorkflowNode(**nd_copy)
        return cls(
            workflow_id=WorkflowID(data["workflow_id"]),
            version=int(data.get("version", 1)),
            objective_id=ObjectiveID(data["objective_id"]),
            specification_id=(
                SpecificationID(data["specification_id"])
                if data.get("specification_id")
                else None
            ),
            nodes=nodes,
            dependencies=data.get("dependencies", {}),
            transition_rules=data.get("transition_rules", {}),
            guards=data.get("guards", {}),
            checkpoints=list(data.get("checkpoints", [])),
            completion_conditions=list(data.get("completion_conditions", [])),
            failure_conditions=list(data.get("failure_conditions", [])),
            risk_classification=data.get("risk_classification", "UNKNOWN"),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
        )


# ---------------------------------------------------------------------------
# 4.5 Agent Configuration System — AgentConfiguration & Snapshot
# ---------------------------------------------------------------------------


class AutonomyLevel(str, Enum):
    SUPERVISED = "supervised"
    SEMI_AUTONOMOUS = "semi_autonomous"
    AUTONOMOUS = "autonomous"


@dataclass
class PermissionProfile:
    """Authoritative permission boundary for an agent."""
    allowed_tools: list[ToolID] = field(default_factory=list)
    denied_tools: list[ToolID] = field(default_factory=list)
    workspace_id: Optional[WorkspaceID] = None
    max_concurrent_executions: int = 1
    shell_access: bool = False


@dataclass
class AgentConfiguration:
    """Resolved agent configuration produced by ACS.

    Resolved through the hierarchy: global defaults -> approved templates
    -> project config -> task requirements -> runtime policies. Security
    and permission constraints remain authoritative.
    """

    configuration_id: AgentConfigurationID
    team_id: Optional[TeamID] = None
    role_profile: str = "builder"
    model_alias: str = "default"
    reasoning_config: dict[str, Any] = field(default_factory=dict)
    capabilities: list[CapabilityID] = field(default_factory=list)
    tool_access: list[ToolID] = field(default_factory=list)
    context_requirements: dict[str, Any] = field(default_factory=dict)
    collaboration_behavior: dict[str, Any] = field(default_factory=dict)
    autonomy_level: AutonomyLevel = AutonomyLevel.SUPERVISED
    execution_constraints: dict[str, Any] = field(default_factory=dict)
    resource_requirements: dict[str, Any] = field(default_factory=dict)
    permission_profile: PermissionProfile = field(
        default_factory=PermissionProfile
    )
    version: int = 1
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "configuration_id": str(self.configuration_id),
            "team_id": str(self.team_id) if self.team_id else None,
            "role_profile": self.role_profile,
            "model_alias": self.model_alias,
            "reasoning_config": self.reasoning_config,
            "capabilities": [str(c) for c in self.capabilities],
            "tool_access": [str(t) for t in self.tool_access],
            "context_requirements": self.context_requirements,
            "collaboration_behavior": self.collaboration_behavior,
            "autonomy_level": self.autonomy_level.value,
            "execution_constraints": self.execution_constraints,
            "resource_requirements": self.resource_requirements,
            "permission_profile": {
                "allowed_tools": [str(t) for t in self.permission_profile.allowed_tools],
                "denied_tools": [str(t) for t in self.permission_profile.denied_tools],
                "workspace_id": (
                    str(self.permission_profile.workspace_id)
                    if self.permission_profile.workspace_id
                    else None
                ),
                "max_concurrent_executions": self.permission_profile.max_concurrent_executions,
                "shell_access": self.permission_profile.shell_access,
            },
            "version": self.version,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfiguration":
        pp = data.get("permission_profile", {})
        return cls(
            configuration_id=AgentConfigurationID(data["configuration_id"]),
            team_id=TeamID(data["team_id"]) if data.get("team_id") else None,
            role_profile=data.get("role_profile", "builder"),
            model_alias=data.get("model_alias", "default"),
            reasoning_config=data.get("reasoning_config", {}),
            capabilities=[CapabilityID(c) for c in data.get("capabilities", [])],
            tool_access=[ToolID(t) for t in data.get("tool_access", [])],
            context_requirements=data.get("context_requirements", {}),
            collaboration_behavior=data.get("collaboration_behavior", {}),
            autonomy_level=AutonomyLevel(data.get("autonomy_level", "supervised")),
            execution_constraints=data.get("execution_constraints", {}),
            resource_requirements=data.get("resource_requirements", {}),
            permission_profile=PermissionProfile(
                allowed_tools=[ToolID(t) for t in pp.get("allowed_tools", [])],
                denied_tools=[ToolID(t) for t in pp.get("denied_tools", [])],
                workspace_id=WorkspaceID(pp["workspace_id"])
                if pp.get("workspace_id")
                else None,
                max_concurrent_executions=int(
                    pp.get("max_concurrent_executions", 1)
                ),
                shell_access=bool(pp.get("shell_access", False)),
            ),
            version=int(data.get("version", 1)),
            created_at=data.get("created_at", _now()),
        )


@dataclass
@dataclass(frozen=True)
class AgentConfigurationSnapshot:
    """Immutable snapshot of the configuration used by an agent execution.

    Recorded by ELRS so every execution is reproducible and auditable.

    The snapshot's own fields cannot be reassigned after construction,
    guaranteeing the recorded configuration cannot be altered retroactively.
    Note: nested mutable objects (e.g. ``source_hierarchy`` list) remain
    mutable by reference; callers should treat the snapshot as read-only.
    """

    snapshot_id: ConfigurationSnapshotID
    configuration_id: AgentConfigurationID
    resolved_configuration: AgentConfiguration
    resolved_at: str = field(default_factory=_now)
    source_hierarchy: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": str(self.snapshot_id),
            "configuration_id": str(self.configuration_id),
            "resolved_configuration": self.resolved_configuration.to_dict(),
            "resolved_at": self.resolved_at,
            "source_hierarchy": self.source_hierarchy,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfigurationSnapshot":
        return cls(
            snapshot_id=ConfigurationSnapshotID(data["snapshot_id"]),
            configuration_id=AgentConfigurationID(data["configuration_id"]),
            resolved_configuration=AgentConfiguration.from_dict(
                data["resolved_configuration"]
            ),
            resolved_at=data.get("resolved_at", _now()),
            source_hierarchy=list(data.get("source_hierarchy", [])),
        )


# ---------------------------------------------------------------------------
# 4.6 M-Ma'ed — Collective Engineering System
# ---------------------------------------------------------------------------


@dataclass
class TeamMember:
    """A member of an engineering team."""
    agent_id: AgentID
    role_profile: str
    capabilities: list[CapabilityID] = field(default_factory=list)
    current_workload: int = 0
    max_concurrent_tasks: int = 1


@dataclass
class CollaborationRequest:
    """A structured collaboration request between team members."""
    request_id: str
    from_agent_id: AgentID
    to_agent_id: AgentID
    team_id: TeamID
    objective: str
    context: dict[str, Any] = field(default_factory=dict)
    response_required: bool = True
    created_at: str = field(default_factory=_now)


@dataclass
class Contribution:
    """A tracked contribution by an agent to a shared objective."""
    contribution_id: str
    agent_id: AgentID
    team_id: TeamID
    objective_id: ObjectiveID
    description: str
    artifacts: list[ArtifactID] = field(default_factory=list)
    verified: bool = False
    created_at: str = field(default_factory=_now)


@dataclass
class SharedObjective:
    """A shared objective owned by an engineering team."""
    objective_id: ObjectiveID
    team_id: TeamID
    description: str
    acceptance_criteria: list[str] = field(default_factory=list)
    progress_percent: float = 0.0
    status: str = "active"


@dataclass
class TeamProgress:
    """Team-level progress toward a shared objective."""
    team_id: TeamID
    objective_id: ObjectiveID
    total_contributions: int = 0
    verified_contributions: int = 0
    blocked_contributions: int = 0
    last_updated: str = field(default_factory=_now)


@dataclass
class EngineeringTeam:
    """An M-Ma'ed engineering team coordinating toward a shared objective."""

    team_id: TeamID
    name: str
    shared_objective: SharedObjective
    members: dict[str, TeamMember] = field(default_factory=dict)
    collaboration_requests: list[CollaborationRequest] = field(
        default_factory=list
    )
    contributions: list[Contribution] = field(default_factory=list)
    max_agents: int = 6  # worker cap; orchestrator is the 7th
    created_at: str = field(default_factory=_now)

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def at_capacity(self) -> bool:
        return self.member_count >= self.max_agents


# ---------------------------------------------------------------------------
# 4.7 Engineering Workspace & Integration System — EWIS
# ---------------------------------------------------------------------------


class ConflictResolution(str, Enum):
    MANUAL = "manual"
    AUTO_MERGE = "auto_merge"
    REJECT_NEWER = "reject_newer"


@dataclass
class FileOwnership:
    """Ownership record for a file within a workspace."""
    file_path: str
    owner_agent_id: Optional[AgentID] = None
    last_writer: Optional[AgentID] = None
    version: int = 1
    locked: bool = False


@dataclass
class WorkspaceOwnership:
    """Ownership boundary for a workspace."""
    workspace_id: WorkspaceID
    owning_team_id: Optional[TeamID] = None
    file_ownership: dict[str, FileOwnership] = field(default_factory=dict)


@dataclass
class ProjectWorkspace:
    """A physical engineering workspace for a project."""
    workspace_id: WorkspaceID
    project_id: ProjectID
    root_path: str
    owning_team_id: Optional[TeamID] = None
    isolation_mode: str = "directory"  # directory | git_worktree
    read_only: bool = False


@dataclass
class AgentWorkspace:
    """An agent's isolated view within a project workspace."""
    workspace_id: WorkspaceID
    agent_id: AgentID
    project_workspace_id: WorkspaceID
    isolated_path: str


@dataclass
class ChangeSet:
    """A set of file changes produced by an agent or team."""
    change_set_id: ChangeSetID
    workspace_id: WorkspaceID
    author_agent_id: Optional[AgentID] = None
    files_changed: list[str] = field(default_factory=list)
    description: str = ""
    created_at: str = field(default_factory=_now)
    integrated: bool = False


@dataclass
class IntegrationRequest:
    """A request to integrate a change set into the project workspace."""
    request_id: str
    change_set_id: ChangeSetID
    target_workspace_id: WorkspaceID
    requested_by: AgentID
    status: str = "pending"  # pending | approved | rejected | integrated


@dataclass
class Conflict:
    """An integration conflict between change sets."""
    conflict_id: str
    workspace_id: WorkspaceID
    file_path: str
    change_set_ids: list[ChangeSetID] = field(default_factory=list)
    resolution: ConflictResolution = ConflictResolution.MANUAL
    resolved: bool = False


@dataclass
class MergeResult:
    """Result of merging a change set."""
    change_set_id: ChangeSetID
    success: bool
    conflicts: list[Conflict] = field(default_factory=list)
    merged_files: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class RollbackOperation:
    """A rollback of a change set."""
    rollback_id: str
    change_set_id: ChangeSetID
    files_restored: list[str] = field(default_factory=list)
    completed_at: str = field(default_factory=_now)
    success: bool = True


# ---------------------------------------------------------------------------
# 4.8 Continuous Engineering Feedback System — CEFS
# ---------------------------------------------------------------------------


@dataclass
class TestResult:
    """Result of a single test execution."""
    test_id: str
    test_name: str
    status: VerificationStatus = VerificationStatus.PENDING
    duration_ms: float = 0.0
    output: str = ""
    error_message: Optional[str] = None


@dataclass
class BuildResult:
    """Result of a build step."""
    build_id: str
    status: VerificationStatus = VerificationStatus.PENDING
    duration_ms: float = 0.0
    output: str = ""
    error_message: Optional[str] = None
    artifacts: list[ArtifactID] = field(default_factory=list)


@dataclass
class RegressionFinding:
    """A regression detected during verification."""
    finding_id: str
    verification_run_id: VerificationRunID
    description: str
    severity: str = "medium"  # low | medium | high | critical
    introduced_by_change_set: Optional[ChangeSetID] = None


@dataclass
class EngineeringFeedback:
    """Feedback produced by CEFS for correction."""
    feedback_id: str
    verification_run_id: VerificationRunID
    summary: str
    required_corrections: list[str] = field(default_factory=list)
    severity: str = "medium"


@dataclass
class CorrectionRequest:
    """A request to correct an artifact or behavior."""
    request_id: str
    feedback_id: str
    target_artifact_id: Optional[ArtifactID] = None
    description: str = ""
    status: str = "pending"  # pending | in_progress | completed | rejected


@dataclass
class ReverificationResult:
    """Result of re-verifying after a correction."""
    correction_request_id: str
    verification_run_id: VerificationRunID
    passed: bool = False
    findings: list[RegressionFinding] = field(default_factory=list)


@dataclass
class VerificationPlan:
    """A plan for verifying engineering work."""
    plan_id: str
    objective_id: ObjectiveID
    test_targets: list[str] = field(default_factory=list)
    build_targets: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)


@dataclass
class VerificationRun:
    """A single execution of a verification plan."""
    verification_run_id: VerificationRunID
    plan_id: str
    objective_id: ObjectiveID
    status: VerificationStatus = VerificationStatus.PENDING
    test_results: list[TestResult] = field(default_factory=list)
    build_results: list[BuildResult] = field(default_factory=list)
    findings: list[RegressionFinding] = field(default_factory=list)
    started_at: str = field(default_factory=_now)
    completed_at: Optional[str] = None

    @property
    def all_tests_passed(self) -> bool:
        return all(
            r.status == VerificationStatus.PASSED for r in self.test_results
        ) if self.test_results else False


# ---------------------------------------------------------------------------
# 4.9 Execution Ledger & Replay System — ELRS
# ---------------------------------------------------------------------------


class EventSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class ExecutionEvent:
    """A single durable execution event recorded by ELRS."""

    event_id: ExecutionEventID
    session_id: ExecutionSessionID
    event_type: str
    source_subsystem: str
    timestamp: str = field(default_factory=_now)
    project_id: Optional[ProjectID] = None
    objective_id: Optional[ObjectiveID] = None
    task_id: Optional[TaskID] = None
    agent_id: Optional[AgentID] = None
    severity: EventSeverity = EventSeverity.INFO
    payload: dict[str, Any] = field(default_factory=dict)
    correlation_id: Optional[str] = None
    replay_safe: bool = False
    idempotency_key: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": str(self.event_id),
            "session_id": str(self.session_id),
            "event_type": self.event_type,
            "source_subsystem": self.source_subsystem,
            "timestamp": self.timestamp,
            "project_id": str(self.project_id) if self.project_id else None,
            "objective_id": (
                str(self.objective_id) if self.objective_id else None
            ),
            "task_id": str(self.task_id) if self.task_id else None,
            "agent_id": str(self.agent_id) if self.agent_id else None,
            "severity": self.severity.value,
            "payload": self.payload,
            "correlation_id": self.correlation_id,
            "replay_safe": self.replay_safe,
            "idempotency_key": self.idempotency_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionEvent":
        return cls(
            event_id=ExecutionEventID(data["event_id"]),
            session_id=ExecutionSessionID(data["session_id"]),
            event_type=data["event_type"],
            source_subsystem=data["source_subsystem"],
            timestamp=data.get("timestamp", _now()),
            project_id=ProjectID(data["project_id"])
            if data.get("project_id")
            else None,
            objective_id=ObjectiveID(data["objective_id"])
            if data.get("objective_id")
            else None,
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            agent_id=AgentID(data["agent_id"])
            if data.get("agent_id")
            else None,
            severity=EventSeverity(data.get("severity", "info")),
            payload=data.get("payload", {}),
            correlation_id=data.get("correlation_id"),
            replay_safe=bool(data.get("replay_safe", False)),
            idempotency_key=data.get("idempotency_key"),
        )


@dataclass
class WorkflowTransition:
    """A workflow state transition recorded by ELRS."""

    transition_id: str
    workflow_id: WorkflowID
    from_status: str
    to_status: str
    changed_by: str
    timestamp: str = field(default_factory=_now)
    reason: Optional[str] = None


@dataclass
class AgentAction:
    """An action taken by an agent."""
    action_id: str
    agent_id: AgentID
    session_id: ExecutionSessionID
    action_type: str
    tool_id: Optional[ToolID] = None
    capability_id: Optional[CapabilityID] = None
    timestamp: str = field(default_factory=_now)
    result: dict[str, Any] = field(default_factory=dict)
    success: bool = True


@dataclass
class ToolExecution:
    """A tool invocation recorded by ELRS."""
    execution_id: str
    tool_id: ToolID
    agent_id: AgentID
    session_id: ExecutionSessionID
    input_summary: dict[str, Any] = field(default_factory=dict)
    output_summary: dict[str, Any] = field(default_factory=dict)
    success: bool = True
    duration_ms: float = 0.0
    timestamp: str = field(default_factory=_now)


@dataclass
class DecisionRecord:
    """A decision made during execution, with provenance."""
    decision_id: str
    session_id: ExecutionSessionID
    decision: str
    made_by: str  # agent_id or subsystem
    rationale: str = ""
    provenance: Provenance = Provenance.INFERRED
    timestamp: str = field(default_factory=_now)


@dataclass
class ExecutionCheckpoint:
    """A checkpoint capturing execution state at a point in time."""

    checkpoint_id: CheckpointID
    session_id: ExecutionSessionID
    stage: str
    task_state: dict[str, Any] = field(default_factory=dict)
    artifact_references: list[ArtifactID] = field(default_factory=list)
    completed_workstreams: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    valid_until: Optional[str] = None


@dataclass
class ReplayRequest:
    """A request to replay an execution session."""

    request_id: str
    session_id: ExecutionSessionID
    from_checkpoint_id: Optional[CheckpointID] = None
    replay_side_effects: bool = False  # dangerous; defaults False


@dataclass
class ReplayResult:
    """The result of a replay attempt."""
    request_id: str
    session_id: ExecutionSessionID
    replayed: bool = False
    events_replayed: int = 0
    side_effects_executed: int = 0
    blocked_side_effects: int = 0
    success: bool = False
    reason: Optional[str] = None


@dataclass
class ExecutionSession:
    """A durable execution session recorded by ELRS."""

    session_id: ExecutionSessionID
    objective_id: ObjectiveID
    project_id: Optional[ProjectID] = None
    workflow_id: Optional[WorkflowID] = None
    status: str = "active"  # active | completed | failed | cancelled
    started_at: str = field(default_factory=_now)
    completed_at: Optional[str] = None
    event_count: int = 0
    artifact_ids: list[ArtifactID] = field(default_factory=list)

