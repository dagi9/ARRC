"""ARRC Core Plan Model (M5).

Structured plan representation for the Advanced Planning & Coordination
milestone. Plans define executable work with explicit objectives,
acceptance criteria, dependencies, and verification requirements.

Plan lifecycle: DRAFTING -> VALIDATING -> REVIEWING -> APPROVED ->
REJECTED / EXECUTING -> COMPLETED / FAILED / CANCELLED / REPLANNING

Plan steps track individual units of work within a plan, with their own
lifecycle and dependency relationships.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Plan statuses
# ------------------------------------------------------------------

class PlanStatus(str, Enum):
    """Plan lifecycle status."""

    DRAFTING = "drafting"        # Plan being drafted
    VALIDATING = "validating"    # Deterministic validation in progress
    REVIEWING = "reviewing"      # Independent critique in progress
    APPROVED = "approved"        # Approved for execution
    REJECTED = "rejected"        # Rejected, cannot execute
    EXECUTING = "executing"      # Plan steps being executed
    COMPLETED = "completed"      # All steps completed successfully
    FAILED = "failed"            # Plan failed permanently
    CANCELLED = "cancelled"      # Cancelled before completion
    REPLANNING = "replanning"    # Plan being revised
    BLOCKED = "blocked"          # Plan blocked (e.g., no resources available)


# ------------------------------------------------------------------
# Plan step statuses
# ------------------------------------------------------------------

class PlanStepStatus(str, Enum):
    """Plan step lifecycle status."""

    PENDING = "pending"          # Not yet started
    ASSIGNED = "assigned"        # Assigned to an agent/task
    RUNNING = "running"          # Task is executing
    COMPLETED = "completed"      # Step completed successfully
    FAILED = "failed"            # Step failed
    BLOCKED = "blocked"          # Blocked by dependency
    CANCELLED = "cancelled"      # Step cancelled


# ------------------------------------------------------------------
# Plan review decisions
# ------------------------------------------------------------------

class PlanReviewDecision(str, Enum):
    """Plan review outcomes."""

    APPROVED = "approved"
    REVISION_REQUIRED = "revision_required"
    REJECTED = "rejected"


# ------------------------------------------------------------------
# Plan models
# ------------------------------------------------------------------

@dataclass
class PlanStep:
    """A single step within a plan.

    Each step represents a unit of work that maps to an ARRC task
    when the plan is executed.
    """

    step_id: str
    title: str
    description: str
    assigned_role: str
    task_category: str = "general_reasoning"
    complexity: str = "MEDIUM"
    acceptance_criteria: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    required_capabilities: list[str] = field(default_factory=list)
    expected_deliverables: list[str] = field(default_factory=list)
    relevant_risks: list[str] = field(default_factory=list)
    estimated_effort: str | None = None  # e.g., "2h", "1d" — estimate, not measurement
    verification_requirements: list[str] = field(default_factory=list)

    # Execution metadata (populated when plan is executed)
    linked_task_id: str | None = None
    execution_status: PlanStepStatus = PlanStepStatus.PENDING
    assigned_agent_id: str | None = None
    actual_result: dict[str, Any] | None = None
    deliverable_refs: list[str] = field(default_factory=list)
    completion_evidence: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "title": self.title,
            "description": self.description,
            "assigned_role": self.assigned_role,
            "task_category": self.task_category,
            "complexity": self.complexity,
            "acceptance_criteria": self.acceptance_criteria,
            "dependencies": self.dependencies,
            "required_capabilities": self.required_capabilities,
            "expected_deliverables": self.expected_deliverables,
            "relevant_risks": self.relevant_risks,
            "estimated_effort": self.estimated_effort,
            "verification_requirements": self.verification_requirements,
            "linked_task_id": self.linked_task_id,
            "execution_status": self.execution_status.value,
            "assigned_agent_id": self.assigned_agent_id,
            "actual_result": self.actual_result,
            "deliverable_refs": self.deliverable_refs,
            "completion_evidence": self.completion_evidence,
        }


@dataclass
class PlanReview:
    """Independent review of a plan."""

    review_id: str
    plan_id: str
    reviewer_id: str
    reviewer_role: str
    decision: PlanReviewDecision
    score: float  # 0.0 to 1.0
    findings: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    failed_criteria: list[str] = field(default_factory=list)
    required_corrections: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": self.review_id,
            "plan_id": self.plan_id,
            "reviewer_id": self.reviewer_id,
            "reviewer_role": self.reviewer_role,
            "decision": self.decision.value,
            "score": self.score,
            "findings": self.findings,
            "evidence": self.evidence,
            "failed_criteria": self.failed_criteria,
            "required_corrections": self.required_corrections,
            "created_at": self.created_at,
        }


@dataclass
class PlanVersion:
    """A version of a plan, capturing revision history."""

    version: int
    plan_id: str
    objective: str
    steps: list[PlanStep]
    created_at: str = field(default_factory=_now)
    revision_reason: str | None = None
    triggering_event: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "plan_id": self.plan_id,
            "objective": self.objective,
            "steps": [s.to_dict() for s in self.steps],
            "created_at": self.created_at,
            "revision_reason": self.revision_reason,
            "triggering_event": self.triggering_event,
        }


@dataclass
class Plan:
    """A structured plan for achieving an objective.

    Plans are the central planning artifact in ARRC M5. They define
    what work needs to be done, by whom, in what order, and with what
    acceptance criteria. Plans are validated, reviewed, and approved
    before being converted into executable task DAGs.
    """

    plan_id: str
    objective: str
    status: PlanStatus = PlanStatus.DRAFTING
    version: int = 1
    created_by: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    parent_plan_id: str | None = None
    revision_reason: str | None = None

    # Approval metadata (bound to exact plan version)
    approved_version: int | None = None
    approved_by: str | None = None
    approved_at: str | None = None

    # Plan requirements
    explicit_objectives: list[str] = field(default_factory=list)
    required_outcomes: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    known_uncertainties: list[str] = field(default_factory=list)
    relevant_context_refs: list[str] = field(default_factory=list)

    # Plan steps
    steps: list[PlanStep] = field(default_factory=list)

    # Execution metadata
    linked_task_ids: list[str] = field(default_factory=list)

    # Review history
    reviews: list[PlanReview] = field(default_factory=list)

    # Version history
    versions: list[PlanVersion] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "objective": self.objective,
            "status": self.status.value,
            "version": self.version,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "parent_plan_id": self.parent_plan_id,
            "revision_reason": self.revision_reason,
            "approved_version": self.approved_version,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "explicit_objectives": self.explicit_objectives,
            "required_outcomes": self.required_outcomes,
            "acceptance_criteria": self.acceptance_criteria,
            "constraints": self.constraints,
            "assumptions": self.assumptions,
            "known_uncertainties": self.known_uncertainties,
            "relevant_context_refs": self.relevant_context_refs,
            "steps": [s.to_dict() for s in self.steps],
            "linked_task_ids": self.linked_task_ids,
            "reviews": [r.to_dict() for r in self.reviews],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Plan":
        steps = [
            PlanStep(
                step_id=s["step_id"],
                title=s["title"],
                description=s.get("description", ""),
                assigned_role=s.get("assigned_role", ""),
                task_category=s.get("task_category", "general_reasoning"),
                complexity=s.get("complexity", "MEDIUM"),
                acceptance_criteria=s.get("acceptance_criteria", []),
                dependencies=s.get("dependencies", []),
                required_capabilities=s.get("required_capabilities", []),
                expected_deliverables=s.get("expected_deliverables", []),
                relevant_risks=s.get("relevant_risks", []),
                estimated_effort=s.get("estimated_effort"),
                verification_requirements=s.get("verification_requirements", []),
                linked_task_id=s.get("linked_task_id"),
                execution_status=PlanStepStatus(s.get("execution_status", "pending")),
                assigned_agent_id=s.get("assigned_agent_id"),
                actual_result=s.get("actual_result"),
                deliverable_refs=s.get("deliverable_refs", []),
                completion_evidence=s.get("completion_evidence"),
            )
            for s in data.get("steps", [])
        ]
        return cls(
            plan_id=data["plan_id"],
            objective=data["objective"],
            status=PlanStatus(data.get("status", "drafting")),
            version=int(data.get("version", 1)),
            created_by=data.get("created_by", ""),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            parent_plan_id=data.get("parent_plan_id"),
            revision_reason=data.get("revision_reason"),
            approved_version=data.get("approved_version"),
            approved_by=data.get("approved_by"),
            approved_at=data.get("approved_at"),
            explicit_objectives=data.get("explicit_objectives", []),
            required_outcomes=data.get("required_outcomes", []),
            acceptance_criteria=data.get("acceptance_criteria", []),
            constraints=data.get("constraints", []),
            assumptions=data.get("assumptions", []),
            known_uncertainties=data.get("known_uncertainties", []),
            relevant_context_refs=data.get("relevant_context_refs", []),
            steps=steps,
            linked_task_ids=data.get("linked_task_ids", []),
        )

    def get_step(self, step_id: str) -> PlanStep | None:
        """Get a step by ID."""
        for step in self.steps:
            if step.step_id == step_id:
                return step
        return None

    def get_pending_steps(self) -> list[PlanStep]:
        """Get steps that are pending (not yet started)."""
        return [s for s in self.steps if s.execution_status == PlanStepStatus.PENDING]

    def get_ready_steps(self) -> list[PlanStep]:
        """Get steps whose dependencies are all completed."""
        completed_ids = {
            s.step_id for s in self.steps
            if s.execution_status == PlanStepStatus.COMPLETED
        }
        ready = []
        for step in self.steps:
            if step.execution_status != PlanStepStatus.PENDING:
                continue
            if all(dep in completed_ids for dep in step.dependencies):
                ready.append(step)
        return ready

    def get_completion_ratio(self) -> float:
        """Get completion ratio (0.0 to 1.0)."""
        if not self.steps:
            return 0.0
        completed = sum(
            1 for s in self.steps
            if s.execution_status == PlanStepStatus.COMPLETED
        )
        return completed / len(self.steps)

    def is_fully_completed(self) -> bool:
        """Check if all steps are completed."""
        if not self.steps:
            return False
        return all(
            s.execution_status == PlanStepStatus.COMPLETED
            for s in self.steps
        )

    def has_failed_steps(self) -> bool:
        """Check if any steps have failed."""
        return any(
            s.execution_status == PlanStepStatus.FAILED
            for s in self.steps
        )

    def has_blocked_steps(self) -> bool:
        """Check if any steps are blocked."""
        return any(
            s.execution_status == PlanStepStatus.BLOCKED
            for s in self.steps
        )
