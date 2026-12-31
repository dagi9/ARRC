"""Deterministic task decomposition engine for ARRC M6.7.

Transforms a user objective into a validated, executable set of subtasks
with explicit dependencies. Decomposition is rule-based and deterministic:
no model inference is used, preserving the strict $0 inference policy and
making results reproducible.

Each subtask spec is validated before being handed to the orchestrator:
- Required fields present and non-empty
- Dependencies reference existing subtasks
- No circular dependencies
- Dependencies form a DAG

The original user objective is preserved and attached to every subtask.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class DecomposeError(ValueError):
    """Raised when an objective cannot be decomposed into a valid plan."""


class SubtaskSpecStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


@dataclass
class RetryPolicy:
    """Retry policy for a subtask."""

    max_attempts: int = 3
    backoff_base_seconds: float = 1.0
    backoff_max_seconds: float = 30.0
    retryable_errors: list[str] = field(default_factory=list)


@dataclass
class SubtaskSpec:
    """A single validated subtask produced by decomposition."""

    subtask_id: str
    title: str
    description: str
    objective: str  # the original user objective, preserved
    required_capabilities: list[str] = field(default_factory=list)
    expected_output: str = ""
    expected_deliverables: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    priority: int = 50
    assigned_role: str | None = None
    assigned_agent: str | None = None
    execution_order: int | None = None
    conflict_risk: int = 0           # 0..100, higher = greater file/write conflict risk
    parent_task_id: str | None = None
    status: SubtaskSpecStatus = SubtaskSpecStatus.PENDING
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    execution_history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "subtask_id": self.subtask_id,
            "title": self.title,
            "description": self.description,
            "objective": self.objective,
            "required_capabilities": self.required_capabilities,
            "expected_output": self.expected_output,
            "expected_deliverables": self.expected_deliverables,
            "acceptance_criteria": self.acceptance_criteria,
            "dependencies": self.dependencies,
            "priority": self.priority,
            "assigned_role": self.assigned_role,
            "assigned_agent": self.assigned_agent,
            "execution_order": self.execution_order,
            "conflict_risk": self.conflict_risk,
            "parent_task_id": self.parent_task_id,
            "status": self.status.value,
            "retry_policy": {
                "max_attempts": self.retry_policy.max_attempts,
                "backoff_base_seconds": self.retry_policy.backoff_base_seconds,
                "backoff_max_seconds": self.retry_policy.backoff_max_seconds,
                "retryable_errors": self.retry_policy.retryable_errors,
            },
            "execution_history": self.execution_history,
        }


@dataclass
class DecompositionResult:
    """Result of decomposing an objective into subtasks."""

    objective: str
    subtasks: list[SubtaskSpec]
    dependency_graph: dict[str, list[str]]  # subtask_id -> dependency ids
    independent_task_ids: list[str]  # subtasks with no dependencies
    total_subtasks: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "subtasks": [s.to_dict() for s in self.subtasks],
            "dependency_graph": self.dependency_graph,
            "independent_task_ids": self.independent_task_ids,
            "total_subtasks": self.total_subtasks,
        }


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _next_id(prefix: str, counter: list[int]) -> str:
    counter[0] += 1
    return f"{prefix}-{counter[0]:03d}"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


# ------------------------------------------------------------------
# Capability / role hinting (deterministic, no model inference)
# ------------------------------------------------------------------

_ROLE_CAPABILITIES: dict[str, list[str]] = {
    "researcher": ["research", "information_gathering", "summarization"],
    "planner": ["planning", "task_decomposition"],
    "backend_builder": ["file_write", "file_read", "code_generation", "bash.execute"],
    "frontend_builder": ["file_write", "file_read", "code_generation"],
    "specialized_builder": ["file_write", "file_read", "code_generation"],
    "qa_reviewer": ["verification", "quality_assurance", "file_read"],
    "auditor": ["verification", "audit", "file_read"],
}

_KEYWORD_ROLE_HINTS: list[tuple[list[str], str]] = [
    # File-producing work goes to a builder (they are authorized to write).
    (["write", "create", "prepare", "deliverable", "report", "save",
      "generate", "build", "file"], "backend_builder"),
    (["research", "market", "survey", "gather", "information"], "researcher"),
    (["plan", "decompose", "strategy", "roadmap"], "planner"),
    (["verify", "check", "review", "qa", "validate", "test"], "qa_reviewer"),
    (["audit", "inspect", "compliance"], "auditor"),
]


def _infer_role(description: str) -> str:
    """Deterministically infer a suitable agent role from a description."""
    lower = description.lower()
    for keywords, role in _KEYWORD_ROLE_HINTS:
        if any(kw in lower for kw in keywords):
            return role
    return "backend_builder"


def _infer_capabilities(description: str, role: str) -> list[str]:
    caps = list(_ROLE_CAPABILITIES.get(role, []))
    lower = description.lower()
    if "file" in lower or "write" in lower or "deliverable" in lower or "report" in lower:
        caps.append("file_write")
    if "read" in lower:
        caps.append("file_read")
    if "bash" in lower or "command" in lower:
        caps.append("bash.execute")
    # De-duplicate preserving order
    seen = set()
    uniq = []
    for c in caps:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


# ------------------------------------------------------------------
# Deterministic decomposition templates
# ------------------------------------------------------------------

# Recognizable multi-deliverable pattern: "containing X, Y, and Z"
_DELIVERABLE_SPLIT = re.compile(
    r"containing\s+(?P<items>.+?)(?:\s*\.|\s*$)", re.IGNORECASE
)


def _extract_deliverables(objective: str) -> list[str] | None:
    """Extract named deliverables from an objective, if the pattern matches.

    Returns None when no multi-deliverable pattern is detected.
    """
    m = _DELIVERABLE_SPLIT.search(objective)
    if not m:
        return None
    items_raw = m.group("items")
    # Split on " and " / "," while trimming
    parts = re.split(r"\s*,\s*|\s+and\s+", items_raw)
    deliverables = [p.strip() for p in parts if p.strip()]
    if len(deliverables) < 2:
        return None
    return deliverables


def decompose_objective(
    objective: str,
    context: dict[str, Any] | None = None,
) -> DecompositionResult:
    """Decompose a user objective into a validated set of subtasks.

    The decomposition is deterministic and rule-based:

    1. If the objective names multiple deliverables ("containing A, B and C"),
       one subtask is created per deliverable plus an optional synthesis step.
    2. Otherwise a single subtask is created for the whole objective.
    3. Dependencies are assigned so that later deliverables can consume
       earlier ones when a synthesis step is implied.
    4. The spec list is validated: no cycles, all dependencies reference
       known subtasks, required fields present.

    Raises DecomposeError if the objective cannot be decomposed validly.
    """
    if not objective or not objective.strip():
        raise DecomposeError("Objective must be a non-empty string")

    objective = objective.strip()
    context = context or {}
    counter: list[int] = [0]

    deliverables = _extract_deliverables(objective)

    subtasks: list[SubtaskSpec] = []

    if deliverables:
        # One research/gather subtask per deliverable, then a synthesis step.
        for idx, delim in enumerate(deliverables):
            description = (
                f"Research and prepare the {delim} deliverable for the "
                f"objective: {objective}"
            )
            role = _infer_role(description)
            subtasks.append(
                SubtaskSpec(
                    subtask_id=_next_id("sub", counter),
                    title=f"Prepare {delim}",
                    description=description,
                    objective=objective,
                    required_capabilities=_infer_capabilities(description, role),
                    expected_output=f"A structured {delim} artifact",
                    expected_deliverables=[delim],
                    acceptance_criteria=[
                        f"{delim} artifact is produced",
                        f"{delim} content satisfies acceptance criteria",
                    ],
                    dependencies=[],
                    priority=50,
                    assigned_role=role,
                    execution_order=idx + 1,
                )
            )
        # Synthesis step depends on all deliverables (if more than one).
        if len(subtasks) > 1:
            dep_ids = [s.subtask_id for s in subtasks]
            subtasks.append(
                SubtaskSpec(
                    subtask_id=_next_id("sub", counter),
                    title="Synthesize consolidated recommendation",
                    description=(
                        "Combine the individual deliverables into a single "
                        f"consolidated recommendation report for: {objective}"
                    ),
                    objective=objective,
                    required_capabilities=_infer_capabilities(
                        "synthesis report", "backend_builder"
                    ),
                    expected_output="A consolidated recommendation report",
                    expected_deliverables=["consolidated recommendation report"],
                    acceptance_criteria=[
                        "Consolidated report references all deliverables",
                        "Report satisfies acceptance criteria",
                    ],
                    dependencies=dep_ids,
                    priority=60,
                    assigned_role="backend_builder",
                    execution_order=len(subtasks) + 1,
                )
            )
    else:
        # Single subtask for the whole objective.
        role = _infer_role(objective)
        subtasks.append(
            SubtaskSpec(
                subtask_id=_next_id("sub", counter),
                title="Execute objective",
                description=objective,
                objective=objective,
                required_capabilities=_infer_capabilities(objective, role),
                expected_output="Task deliverable",
                expected_deliverables=["task deliverable"],
                acceptance_criteria=["Objective is satisfied"],
                dependencies=[],
                priority=50,
                assigned_role=role,
                execution_order=1,
            )
        )

    # Build dependency graph and independent set.
    dependency_graph: dict[str, list[str]] = {}
    independent_task_ids: list[str] = []
    id_set = {s.subtask_id for s in subtasks}
    for s in subtasks:
        dependency_graph[s.subtask_id] = list(s.dependencies)
        # Validate all dependencies reference known subtasks.
        for dep in s.dependencies:
            if dep not in id_set:
                raise DecomposeError(
                    f"Subtask {s.subtask_id} depends on unknown subtask {dep}"
                )
        if not s.dependencies:
            independent_task_ids.append(s.subtask_id)

    # Reject circular dependencies.
    if _has_cycle(dependency_graph):
        raise DecomposeError("Circular dependency detected in decomposed subtasks")

    # Validate required fields on every spec.
    for s in subtasks:
        if not s.title or not s.title.strip():
            raise DecomposeError(f"Subtask {s.subtask_id} has empty title")
        if not s.description or not s.description.strip():
            raise DecomposeError(f"Subtask {s.subtask_id} has empty description")
        if not s.objective or not s.objective.strip():
            raise DecomposeError(f"Subtask {s.subtask_id} has empty objective")
        if not s.acceptance_criteria:
            raise DecomposeError(
                f"Subtask {s.subtask_id} has no acceptance criteria"
            )

    return DecompositionResult(
        objective=objective,
        subtasks=subtasks,
        dependency_graph=dependency_graph,
        independent_task_ids=independent_task_ids,
        total_subtasks=len(subtasks),
    )


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    """Detect a cycle in a dependency graph (node -> dependencies)."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {node: WHITE for node in graph}

    def dfs(node: str) -> bool:
        color[node] = GRAY
        for neighbor in graph.get(node, []):
            if neighbor not in color:
                continue
            if color[neighbor] == GRAY:
                return True
            if color[neighbor] == WHITE and dfs(neighbor):
                return True
        color[node] = BLACK
        return False

    for node in graph:
        if color[node] == WHITE:
            if dfs(node):
                return True
    return False


def topo_order(subtasks: list[SubtaskSpec]) -> list[SubtaskSpec]:
    """Return subtasks in dependency-respecting execution order.

    Raises DecomposeError if a cycle is present.
    """
    graph = {s.subtask_id: list(s.dependencies) for s in subtasks}
    if _has_cycle(graph):
        raise DecomposeError("Cannot topologically order: cyclic dependencies")
    id_to_spec = {s.subtask_id: s for s in subtasks}
    completed: set[str] = set()
    order: list[SubtaskSpec] = []
    remaining = list(subtasks)
    while remaining:
        progressed = False
        for s in list(remaining):
            if all(dep in completed for dep in s.dependencies):
                order.append(id_to_spec[s.subtask_id])
                completed.add(s.subtask_id)
                remaining.remove(s)
                progressed = True
        if not progressed:
            raise DecomposeError("Unable to resolve dependency order (cycle)")
    return order
