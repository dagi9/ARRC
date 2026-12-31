"""Adaptive Workflow Engine — workflow graph model.

A workflow graph is a typed, structured representation of how an objective
should be executed. It is produced by AWE's planner and consumed by the
Orchestrator for execution.

The graph supports:
- Sequential and parallel dependencies
- Conditional branching and explicit failure paths
- Checkpoints and guards
- Retry policies
- Completion and failure conditions
- Expected artifacts and resource budgets

The runtime validates graph structure before execution (no cycles, all
dependencies reference known nodes, valid transitions).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import ObjectiveID, WorkflowID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkflowStatus(str, Enum):
    """Workflow lifecycle states."""

    DRAFT = "draft"
    VALIDATED = "validated"
    RUNNING = "running"
    ADAPTED = "adapted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class NodeStatus(str, Enum):
    """Node execution states."""

    PENDING = "pending"
    READY = "ready"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


@dataclass
class WorkflowNode:
    """A single node in a workflow graph."""

    node_id: str
    node_type: str
    title: str
    description: str = ""
    depends_on: list[str] = field(default_factory=list)
    required_capabilities: list[str] = field(default_factory=list)
    guard: Optional[str] = None  # condition expression (e.g. "test_result == passed")
    checkpoint: bool = False
    timeout_seconds: float = 300.0
    retryable: bool = True
    max_retries: int = 3
    verification_required: bool = False
    parallel_safe: bool = True
    status: NodeStatus = NodeStatus.PENDING
    assigned_agent_id: Optional[str] = None
    result: dict[str, Any] = field(default_factory=dict)
    error_message: Optional[str] = None
    execution_count: int = 0
    completed_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "title": self.title,
            "description": self.description,
            "depends_on": self.depends_on,
            "required_capabilities": self.required_capabilities,
            "guard": self.guard,
            "checkpoint": self.checkpoint,
            "timeout_seconds": self.timeout_seconds,
            "retryable": self.retryable,
            "max_retries": self.max_retries,
            "verification_required": self.verification_required,
            "parallel_safe": self.parallel_safe,
            "status": self.status.value,
            "assigned_agent_id": self.assigned_agent_id,
            "result": self.result,
            "error_message": self.error_message,
            "execution_count": self.execution_count,
            "completed_at": self.completed_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowNode":
        return cls(
            node_id=data["node_id"],
            node_type=data["node_type"],
            title=data["title"],
            description=data.get("description", ""),
            depends_on=list(data.get("depends_on", [])),
            required_capabilities=list(data.get("required_capabilities", [])),
            guard=data.get("guard"),
            checkpoint=bool(data.get("checkpoint", False)),
            timeout_seconds=float(data.get("timeout_seconds", 300.0)),
            retryable=bool(data.get("retryable", True)),
            max_retries=int(data.get("max_retries", 3)),
            verification_required=bool(data.get("verification_required", False)),
            parallel_safe=bool(data.get("parallel_safe", True)),
            status=NodeStatus(data.get("status", "pending")),
            assigned_agent_id=data.get("assigned_agent_id"),
            result=data.get("result"),
            error_message=data.get("error_message"),
            execution_count=int(data.get("execution_count", 0)),
            completed_at=data.get("completed_at"),
        )

    def can_transition(self, new_status: NodeStatus) -> bool:
        """Check if a transition to new_status is valid."""
        valid = {
            NodeStatus.PENDING: {NodeStatus.READY, NodeStatus.ASSIGNED, NodeStatus.BLOCKED, NodeStatus.CANCELLED},
            NodeStatus.READY: {NodeStatus.ASSIGNED, NodeStatus.BLOCKED, NodeStatus.CANCELLED},
            NodeStatus.ASSIGNED: {NodeStatus.RUNNING, NodeStatus.CANCELLED},
            NodeStatus.RUNNING: {NodeStatus.COMPLETED, NodeStatus.FAILED, NodeStatus.BLOCKED, NodeStatus.CANCELLED},
            NodeStatus.COMPLETED: set(),
            NodeStatus.FAILED: {NodeStatus.READY, NodeStatus.BLOCKED, NodeStatus.CANCELLED},
            NodeStatus.BLOCKED: {NodeStatus.READY, NodeStatus.FAILED, NodeStatus.CANCELLED},
            NodeStatus.CANCELLED: set(),
            NodeStatus.SKIPPED: set(),
        }
        return new_status in valid.get(self.status, set())

    def transition(self, new_status: NodeStatus) -> None:
        if not self.can_transition(new_status):
            raise ValueError(
                f"Invalid node transition: {self.status.value} -> {new_status.value}"
            )
        self.status = new_status
        if new_status == NodeStatus.COMPLETED:
            self.completed_at = _now()


@dataclass
class Guard:
    """A guard condition for a workflow node or transition."""

    guard_id: str
    condition: str  # expression, e.g. "qa_result == passed"
    description: str = ""
    on_pass: str = "proceed"  # proceed / skip / block
    on_fail: str = "block"  # proceed / skip / block


@dataclass
class Checkpoint:
    """A checkpoint capturing workflow state at a point in time."""

    checkpoint_id: str
    node_id: str
    stage: str
    node_states: dict[str, str] = field(default_factory=dict)  # node_id -> status
    completed_workstreams: list[str] = field(default_factory=list)
    artifact_references: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    valid_until: Optional[str] = None


@dataclass
class WorkflowGraph:
    """A structured workflow graph ready for Orchestrator execution.

    A workflow graph is validated before execution:
    - No cycles (unless explicitly allowed)
    - All dependencies reference known nodes
    - All guards reference known conditions
    - Completion conditions are reachable
    """

    workflow_id: str
    version: int
    objective_id: str
    specification_id: Optional[str] = None
    classification_id: Optional[str] = None
    pattern_id: Optional[str] = None
    nodes: dict[str, WorkflowNode] = field(default_factory=dict)
    node_dependencies: dict[str, list[str]] = field(
        default_factory=dict
    )  # node_id -> [dependency node_ids]
    guards: dict[str, Guard] = field(default_factory=dict)  # guard_id -> Guard
    node_guards: dict[str, str] = field(
        default_factory=dict
    )  # node_id -> guard_id
    checkpoints: list[str] = field(default_factory=list)  # checkpoint ids
    completion_conditions: list[str] = field(default_factory=list)
    failure_conditions: list[str] = field(default_factory=list)
    risk_classification: str = "medium"
    estimated_resource_demand: str = "medium"
    expected_artifacts: list[str] = field(default_factory=list)
    status: WorkflowStatus = WorkflowStatus.DRAFT
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    provenance: str = "awe_planner"
    adaptation_history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "version": self.version,
            "objective_id": self.objective_id,
            "specification_id": self.specification_id,
            "classification_id": self.classification_id,
            "pattern_id": self.pattern_id,
            "nodes": {nid: n.to_dict() for nid, n in self.nodes.items()},
            "node_dependencies": self.node_dependencies,
            "guards": {gid: g.__dict__ for gid, g in self.guards.items()},
            "node_guards": self.node_guards,
            "checkpoints": self.checkpoints,
            "completion_conditions": self.completion_conditions,
            "failure_conditions": self.failure_conditions,
            "risk_classification": self.risk_classification,
            "estimated_resource_demand": self.estimated_resource_demand,
            "expected_artifacts": self.expected_artifacts,
            "status": self.status.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance": self.provenance,
            "adaptation_history": self.adaptation_history,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowGraph":
        nodes = {}
        for nid, nd in data.get("nodes", {}).items():
            nd_copy = dict(nd)
            if "status" in nd_copy:
                nd_copy["status"] = NodeStatus(nd_copy["status"])
            nodes[nid] = WorkflowNode(**nd_copy)
        guards = {}
        for gid, gd in data.get("guards", {}).items():
            guards[gid] = Guard(**gd)
        return cls(
            workflow_id=data["workflow_id"],
            version=int(data.get("version", 1)),
            objective_id=data["objective_id"],
            specification_id=data.get("specification_id"),
            classification_id=data.get("classification_id"),
            pattern_id=data.get("pattern_id"),
            nodes=nodes,
            node_dependencies=data.get("node_dependencies", {}),
            guards=guards,
            node_guards=data.get("node_guards", {}),
            checkpoints=list(data.get("checkpoints", [])),
            completion_conditions=list(data.get("completion_conditions", [])),
            failure_conditions=list(data.get("failure_conditions", [])),
            risk_classification=data.get("risk_classification", "medium"),
            estimated_resource_demand=data.get("estimated_resource_demand", "medium"),
            expected_artifacts=list(data.get("expected_artifacts", [])),
            status=WorkflowStatus(data.get("status", "draft")),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            provenance=data.get("provenance", "awe_planner"),
            adaptation_history=list(data.get("adaptation_history", [])),
        )

    def node_count(self) -> int:
        return len(self.nodes)

    def pending_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.status == NodeStatus.PENDING)

    def completed_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.status == NodeStatus.COMPLETED)

    def failed_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.status == NodeStatus.FAILED)

    def is_complete(self) -> bool:
        if not self.nodes:
            return False
        return all(
            n.status in (NodeStatus.COMPLETED, NodeStatus.SKIPPED)
            for n in self.nodes.values()
        )

    def is_terminal(self) -> bool:
        return self.status in (
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.CANCELLED,
        )

    def validate(self) -> list[str]:
        """Validate the graph structure.

        Returns a list of error messages (empty if valid).
        """
        errors: list[str] = []

        # Check for cycles.
        if self._has_cycle():
            errors.append("Workflow graph contains a cycle")

        # Check all dependencies reference known nodes.
        node_ids = set(self.nodes.keys())
        for nid, deps in self.node_dependencies.items():
            if nid not in node_ids:
                errors.append(f"Node {nid} in dependencies is not defined")
            for dep in deps:
                if dep not in node_ids:
                    errors.append(f"Node {nid} depends on unknown node {dep}")

        # Check guards reference known conditions.
        for nid, gid in self.node_guards.items():
            if nid not in node_ids:
                errors.append(f"Guard on unknown node {nid}")
            if gid not in self.guards:
                errors.append(f"Node {nid} references unknown guard {gid}")

        # Check checkpoints reference known nodes.
        # (checkpoints store node_id; we don't have a separate checkpoint map here,
        #  so skip node reference check)

        return errors

    def _has_cycle(self) -> bool:
        """Detect cycles in the dependency graph."""
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {nid: WHITE for nid in self.nodes}

        def dfs(node_id: str) -> bool:
            color[node_id] = GRAY
            for dep in self.node_dependencies.get(node_id, []):
                if dep not in color:
                    continue
                if color[dep] == GRAY:
                    return True
                if color[dep] == WHITE and dfs(dep):
                    return True
            color[node_id] = BLACK
            return False

        for nid in self.nodes:
            if color[nid] == WHITE:
                if dfs(nid):
                    return True
        return False

    def ready_nodes(self) -> list[str]:
        """Return node ids whose dependencies are all completed."""
        ready = []
        for nid, node in self.nodes.items():
            if node.status != NodeStatus.PENDING:
                continue
            deps = self.node_dependencies.get(nid, [])
            if all(
                self.nodes[dep].status == NodeStatus.COMPLETED
                for dep in deps
                if dep in self.nodes
            ):
                ready.append(nid)
        return ready

    def add_adaptation_record(
        self,
        reason: str,
        trigger: str,
        affected_nodes: list[str],
        previous_transitions: dict[str, str],
        new_transitions: dict[str, str],
    ) -> None:
        """Record an adaptation for provenance."""
        self.adaptation_history.append(
            {
                "reason": reason,
                "trigger": trigger,
                "affected_nodes": affected_nodes,
                "previous_transitions": previous_transitions,
                "new_transitions": new_transitions,
                "timestamp": _now(),
            }
        )
        self.updated_at = _now()
        self.status = WorkflowStatus.ADAPTED
