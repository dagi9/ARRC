"""EWIS — Integration engine.

Takes validated change sets and integrates them into an authorized
integration target. The Orchestrator remains the authority coordinating
this process; EWIS provides integration services only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    SessionID,
    TaskID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IntegrationStatus(str, Enum):
    """Integration operation status."""

    PENDING = "pending"
    AUTHORIZED = "authorized"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"
    BLOCKED = "blocked"


class IntegrationStrategy(str, Enum):
    """Integration strategy options."""

    SEQUENTIAL = "sequential"           # one change set at a time
    DEPENDENCY_ORDERED = "dependency_ordered"  # respect task dependencies
    PARALLEL_PREP = "parallel_prep"     # prepare non-conflicting in parallel
    CONFLICT_ASSISTED = "conflict_assisted"  # integrate with conflict resolution
    GROUPED = "grouped"                 # group related change sets


@dataclass
class IntegrationStep:
    """A single step in the integration pipeline."""

    step_id: str
    step_name: str
    status: str = "pending"  # pending/in_progress/completed/failed/skipped
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class IntegrationPlan:
    """A plan for integrating change sets."""

    plan_id: str
    session_id: SessionID
    change_set_ids: list[ChangeSetID]
    target_revision: Optional[str] = None
    strategy: IntegrationStrategy = IntegrationStrategy.SEQUENTIAL
    steps: list[IntegrationStep] = field(default_factory=list)
    status: IntegrationStatus = IntegrationStatus.PENDING
    authorized_by: Optional[AgentID] = None
    authorized_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    result_summary: dict[str, Any] = field(default_factory=dict)
    error_details: Optional[str] = None
    created_at: str = field(default_factory=_now)

    def add_step(self, step_name: str) -> IntegrationStep:
        step = IntegrationStep(
            step_id=f"step-{len(self.steps) + 1:03d}",
            step_name=step_name,
        )
        self.steps.append(step)
        return step

    def is_terminal(self) -> bool:
        return self.status in (
            IntegrationStatus.COMPLETED,
            IntegrationStatus.FAILED,
            IntegrationStatus.ROLLED_BACK,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "session_id": str(self.session_id),
            "change_set_ids": [str(cs) for cs in self.change_set_ids],
            "target_revision": self.target_revision,
            "strategy": self.strategy.value,
            "steps": [
                {
                    "step_id": s.step_id,
                    "step_name": s.step_name,
                    "status": s.status,
                    "started_at": s.started_at,
                    "completed_at": s.completed_at,
                    "error": s.error,
                    "metadata": s.metadata,
                }
                for s in self.steps
            ],
            "status": self.status.value,
            "authorized_by": str(self.authorized_by) if self.authorized_by else None,
            "authorized_at": self.authorized_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "result_summary": self.result_summary,
            "error_details": self.error_details,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IntegrationPlan":
        plan = cls(
            plan_id=data["plan_id"],
            session_id=SessionID(data["session_id"]),
            change_set_ids=[ChangeSetID(cs) for cs in data.get("change_set_ids", [])],
            target_revision=data.get("target_revision"),
            strategy=IntegrationStrategy(data.get("strategy", "sequential")),
            status=IntegrationStatus(data.get("status", "pending")),
            authorized_by=AgentID(data["authorized_by"]) if data.get("authorized_by") else None,
            authorized_at=data.get("authorized_at"),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            result_summary=data.get("result_summary", {}),
            error_details=data.get("error_details"),
            created_at=data.get("created_at", _now()),
        )
        for s in data.get("steps", []):
            plan.steps.append(IntegrationStep(
                step_id=s["step_id"],
                step_name=s["step_name"],
                status=s.get("status", "pending"),
                started_at=s.get("started_at"),
                completed_at=s.get("completed_at"),
                error=s.get("error"),
                metadata=s.get("metadata", {}),
            ))
        return plan


class IntegrationEngine:
    """Controls integration of validated change sets.

    EWIS provides integration services; it does not independently schedule
    engineering tasks. The Orchestrator authorizes integration.
    """

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._plans: dict[str, IntegrationPlan] = {}

    def create_plan(
        self,
        change_set_ids: list[ChangeSetID],
        strategy: IntegrationStrategy = IntegrationStrategy.SEQUENTIAL,
        target_revision: Optional[str] = None,
        authorized_by: Optional[AgentID] = None,
    ) -> IntegrationPlan:
        """Create an integration plan. Requires Orchestrator authorization."""
        import uuid

        plan_id = f"plan-{uuid.uuid4().hex[:12]}"
        plan = IntegrationPlan(
            plan_id=plan_id,
            session_id=self.session_id,
            change_set_ids=change_set_ids,
            strategy=strategy,
            target_revision=target_revision,
            authorized_by=authorized_by,
        )
        # Add pipeline steps
        plan.add_step("change_set_submission")
        plan.add_step("workspace_validation")
        plan.add_step("diff_extraction")
        plan.add_step("change_set_validation")
        plan.add_step("conflict_detection")
        plan.add_step("dependency_readiness")
        plan.add_step("integration_planning")
        plan.add_step("integration_authorization")
        plan.add_step("controlled_application")
        plan.add_step("post_integration_verification")
        plan.add_step("integration_result_recording")

        self._plans[plan_id] = plan
        return plan

    def get_plan(self, plan_id: str) -> Optional[IntegrationPlan]:
        return self._plans.get(plan_id)

    def list_plans(self) -> list[IntegrationPlan]:
        return list(self._plans.values())

    def authorize_plan(
        self,
        plan_id: str,
        authorized_by: AgentID,
    ) -> bool:
        """Authorize an integration plan (Orchestrator action)."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        if plan.status != IntegrationStatus.PENDING:
            return False
        plan.status = IntegrationStatus.AUTHORIZED
        plan.authorized_by = authorized_by
        plan.authorized_at = _now()
        return True

    def start_plan(self, plan_id: str) -> bool:
        """Start executing an authorized integration plan."""
        plan = self._plans.get(plan_id)
        if plan is None or plan.status != IntegrationStatus.AUTHORIZED:
            return False
        plan.status = IntegrationStatus.IN_PROGRESS
        plan.started_at = _now()
        # Mark first step as in progress
        if plan.steps:
            plan.steps[0].status = "in_progress"
            plan.steps[0].started_at = _now()
        return True

    def complete_plan(
        self,
        plan_id: str,
        result_summary: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Mark an integration plan as completed."""
        plan = self._plans.get(plan_id)
        if plan is None or plan.status != IntegrationStatus.IN_PROGRESS:
            return False
        plan.status = IntegrationStatus.COMPLETED
        plan.completed_at = _now()
        if result_summary:
            plan.result_summary = result_summary
        # Mark all steps complete
        for step in plan.steps:
            if step.status != "completed":
                step.status = "completed"
                step.completed_at = _now()
        return True

    def fail_plan(
        self,
        plan_id: str,
        error: str,
        result_summary: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Mark an integration plan as failed."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        plan.status = IntegrationStatus.FAILED
        plan.completed_at = _now()
        plan.error_details = error
        if result_summary:
            plan.result_summary = result_summary
        return True

    def block_plan(
        self,
        plan_id: str,
        reason: str,
    ) -> bool:
        """Block an integration plan (e.g., due to conflicts)."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        plan.status = IntegrationStatus.BLOCKED
        plan.error_details = reason
        return True

    def rollback_plan(self, plan_id: str) -> bool:
        """Mark an integration plan as rolled back."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        if plan.status not in (IntegrationStatus.COMPLETED, IntegrationStatus.FAILED):
            return False
        plan.status = IntegrationStatus.ROLLED_BACK
        plan.completed_at = _now()
        return True

    def execute_step(
        self,
        plan_id: str,
        step_index: int,
    ) -> bool:
        """Mark a specific pipeline step as in progress."""
        plan = self._plans.get(plan_id)
        if plan is None or plan.status != IntegrationStatus.IN_PROGRESS:
            return False
        if step_index < 0 or step_index >= len(plan.steps):
            return False
        step = plan.steps[step_index]
        if step.status != "pending":
            return False
        step.status = "in_progress"
        step.started_at = _now()
        return True

    def complete_step(
        self,
        plan_id: str,
        step_index: int,
        metadata: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Mark a pipeline step as completed."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        if step_index < 0 or step_index >= len(plan.steps):
            return False
        step = plan.steps[step_index]
        step.status = "completed"
        step.completed_at = _now()
        if metadata:
            step.metadata = metadata
        return True

    def fail_step(
        self,
        plan_id: str,
        step_index: int,
        error: str,
    ) -> bool:
        """Mark a pipeline step as failed."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False
        if step_index < 0 or step_index >= len(plan.steps):
            return False
        step = plan.steps[step_index]
        step.status = "failed"
        step.completed_at = _now()
        step.error = error
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "plans": {pid: p.to_dict() for pid, p in self._plans.items()},
            "plan_count": len(self._plans),
        }
