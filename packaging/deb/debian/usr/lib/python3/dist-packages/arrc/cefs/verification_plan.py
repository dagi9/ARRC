"""CEFS — Verification Plan model.

A verification plan describes what needs to be verified, why, how, and what
constitutes success. Plans are derived from IES acceptance criteria, AWE
workflow requirements, PIS project intelligence, EWIS change sets, ACTIS
capabilities, ACS agent configurations, existing QA policies, and project
specific verification requirements.

Supports multiple verification scopes:
1. Agent contribution
2. Individual task
3. Change set
4. Integrated workspace
5. Full project
6. Final deliverable

Uses impact-aware verification: avoids unnecessary full-project testing
after every small change. A documentation-only change should not
automatically trigger an expensive full test suite unless project policies
or dependency analysis justify it. A security-sensitive modification must
not bypass relevant security verification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ObjectiveID,
    ProjectID,
    TaskID,
    VerificationPlanID,
    WorkflowID,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class VerificationScope(str, Enum):
    """Scope of a verification plan."""

    AGENT_CONTRIBUTION = "agent_contribution"   # single agent's work
    INDIVIDUAL_TASK = "individual_task"         # one task
    CHANGE_SET = "change_set"                   # one change set
    INTEGRATED_WORKSPACE = "integrated_workspace"  # workspace after integration
    FULL_PROJECT = "full_project"               # entire project
    FINAL_DELIVERABLE = "final_deliverable"     # final deliverable


class VerificationProfile(str, Enum):
    """Verification depth profiles based on engineering risk."""

    LIGHTWEIGHT = "lightweight"        # simple changes, minimal checks
    STANDARD = "standard"              # normal features, standard checks
    COMPREHENSIVE = "comprehensive"    # major refactors, extensive checks
    HIGH_ASSURANCE = "high_assurance"  # security-sensitive, maximum checks


class RiskClassification(str, Enum):
    """Risk classification for verification planning."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class GateRequirement:
    """A required quality gate within a verification plan."""

    gate_id: str
    gate_category: str  # static, functional, build, regression, security, artifact, integration
    gate_name: str
    mandatory: bool = True  # if True, gate failure blocks plan completion
    tool_id: Optional[str] = None  # ACTIS tool ID for execution
    parameters: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 60.0
    retry_count: int = 0
    depends_on: list[str] = field(default_factory=list)  # gate_ids that must pass first


@dataclass
class VerificationPlan:
    """A verification plan describing what to verify, why, how, and success criteria."""

    plan_id: VerificationPlanID
    objective_id: ObjectiveID
    project_id: ProjectID
    workflow_id: Optional[WorkflowID] = None
    task_id: Optional[TaskID] = None
    change_set_id: Optional[ChangeSetID] = None
    scope: VerificationScope = VerificationScope.INDIVIDUAL_TASK
    profile: VerificationProfile = VerificationProfile.STANDARD
    risk_classification: RiskClassification = RiskClassification.MEDIUM
    acceptance_criteria: list[str] = field(default_factory=list)
    required_quality_gates: list[GateRequirement] = field(default_factory=list)
    verification_tools: list[str] = field(default_factory=list)  # ACTIS tool IDs
    verification_dependencies: list[str] = field(default_factory=list)  # plan_ids
    execution_budget_seconds: float = 300.0
    timeout_policy: dict[str, Any] = field(default_factory=dict)
    retry_policy: dict[str, Any] = field(default_factory=dict)
    required_evidence: list[str] = field(default_factory=list)  # evidence types needed
    completion_conditions: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    revision: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_terminal(self) -> bool:
        """A plan is terminal when all mandatory gates have results."""
        return bool(self.completion_conditions and all(
            c in self.metadata.get("satisfied_conditions", [])
            for c in self.completion_conditions
        ))

    def add_gate(self, gate: GateRequirement) -> None:
        self.required_quality_gates.append(gate)

    def get_mandatory_gates(self) -> list[GateRequirement]:
        return [g for g in self.required_quality_gates if g.mandatory]

    def get_optional_gates(self) -> list[GateRequirement]:
        return [g for g in self.required_quality_gates if not g.mandatory]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": str(self.plan_id),
            "objective_id": str(self.objective_id),
            "project_id": str(self.project_id),
            "workflow_id": str(self.workflow_id) if self.workflow_id else None,
            "task_id": str(self.task_id) if self.task_id else None,
            "change_set_id": str(self.change_set_id) if self.change_set_id else None,
            "scope": self.scope.value,
            "profile": self.profile.value,
            "risk_classification": self.risk_classification.value,
            "acceptance_criteria": self.acceptance_criteria,
            "required_quality_gates": [
                {
                    "gate_id": g.gate_id,
                    "gate_category": g.gate_category,
                    "gate_name": g.gate_name,
                    "mandatory": g.mandatory,
                    "tool_id": g.tool_id,
                    "parameters": g.parameters,
                    "timeout_seconds": g.timeout_seconds,
                    "retry_count": g.retry_count,
                    "depends_on": g.depends_on,
                }
                for g in self.required_quality_gates
            ],
            "verification_tools": self.verification_tools,
            "verification_dependencies": self.verification_dependencies,
            "execution_budget_seconds": self.execution_budget_seconds,
            "timeout_policy": self.timeout_policy,
            "retry_policy": self.retry_policy,
            "required_evidence": self.required_evidence,
            "completion_conditions": self.completion_conditions,
            "created_at": self.created_at,
            "revision": self.revision,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VerificationPlan":
        plan = cls(
            plan_id=VerificationPlanID(data["plan_id"]),
            objective_id=ObjectiveID(data["objective_id"]),
            project_id=ProjectID(data["project_id"]),
            workflow_id=WorkflowID(data["workflow_id"]) if data.get("workflow_id") else None,
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            change_set_id=ChangeSetID(data["change_set_id"]) if data.get("change_set_id") else None,
            scope=VerificationScope(data.get("scope", "individual_task")),
            profile=VerificationProfile(data.get("profile", "standard")),
            risk_classification=RiskClassification(data.get("risk_classification", "medium")),
            acceptance_criteria=list(data.get("acceptance_criteria", [])),
            verification_tools=list(data.get("verification_tools", [])),
            verification_dependencies=list(data.get("verification_dependencies", [])),
            execution_budget_seconds=float(data.get("execution_budget_seconds", 300.0)),
            timeout_policy=data.get("timeout_policy", {}),
            retry_policy=data.get("retry_policy", {}),
            required_evidence=list(data.get("required_evidence", [])),
            completion_conditions=list(data.get("completion_conditions", [])),
            created_at=data.get("created_at", _now()),
            revision=int(data.get("revision", 1)),
            metadata=data.get("metadata", {}),
        )
        for g in data.get("required_quality_gates", []):
            plan.required_quality_gates.append(GateRequirement(
                gate_id=g["gate_id"],
                gate_category=g["gate_category"],
                gate_name=g["gate_name"],
                mandatory=g.get("mandatory", True),
                tool_id=g.get("tool_id"),
                parameters=g.get("parameters", {}),
                timeout_seconds=float(g.get("timeout_seconds", 60.0)),
                retry_count=int(g.get("retry_count", 0)),
                depends_on=list(g.get("depends_on", [])),
            ))
        return plan


class VerificationPlanManager:
    """Manages verification plans: creation, derivation, retrieval, revision."""

    def __init__(self) -> None:
        self._plans: dict[str, VerificationPlan] = {}

    def create_plan(
        self,
        objective_id: ObjectiveID,
        project_id: ProjectID,
        scope: VerificationScope = VerificationScope.INDIVIDUAL_TASK,
        profile: VerificationProfile = VerificationProfile.STANDARD,
        risk_classification: RiskClassification = RiskClassification.MEDIUM,
        workflow_id: Optional[WorkflowID] = None,
        task_id: Optional[TaskID] = None,
        change_set_id: Optional[ChangeSetID] = None,
        acceptance_criteria: Optional[list[str]] = None,
        execution_budget_seconds: float = 300.0,
    ) -> VerificationPlan:
        """Create a new verification plan."""
        plan_id = VerificationPlanID.generate()
        plan = VerificationPlan(
            plan_id=plan_id,
            objective_id=objective_id,
            project_id=project_id,
            workflow_id=workflow_id,
            task_id=task_id,
            change_set_id=change_set_id,
            scope=scope,
            profile=profile,
            risk_classification=risk_classification,
            acceptance_criteria=acceptance_criteria or [],
            execution_budget_seconds=execution_budget_seconds,
        )
        self._plans[str(plan_id)] = plan
        return plan

    def get_plan(self, plan_id: VerificationPlanID) -> Optional[VerificationPlan]:
        return self._plans.get(str(plan_id))

    def list_plans(
        self,
        objective_id: Optional[ObjectiveID] = None,
        project_id: Optional[ProjectID] = None,
        scope: Optional[VerificationScope] = None,
    ) -> list[VerificationPlan]:
        result = list(self._plans.values())
        if objective_id is not None:
            result = [p for p in result if p.objective_id == objective_id]
        if project_id is not None:
            result = [p for p in result if p.project_id == project_id]
        if scope is not None:
            result = [p for p in result if p.scope == scope]
        return result

    def add_gate_requirement(
        self,
        plan_id: VerificationPlanID,
        gate: GateRequirement,
    ) -> bool:
        plan = self.get_plan(plan_id)
        if plan is None:
            return False
        plan.add_gate(gate)
        return True

    def revise_plan(
        self,
        plan_id: VerificationPlanID,
        **updates: Any,
    ) -> Optional[VerificationPlan]:
        """Create a new revision of an existing plan."""
        plan = self.get_plan(plan_id)
        if plan is None:
            return None
        new_revision = plan.revision + 1
        for key, value in updates.items():
            if hasattr(plan, key):
                setattr(plan, key, value)
        plan.revision = new_revision
        plan.metadata["revised_at"] = _now()
        plan.metadata["previous_revision"] = plan.revision - 1
        return plan

    def mark_condition_satisfied(
        self,
        plan_id: VerificationPlanID,
        condition: str,
    ) -> bool:
        plan = self.get_plan(plan_id)
        if plan is None:
            return False
        satisfied = plan.metadata.setdefault("satisfied_conditions", [])
        if condition not in satisfied:
            satisfied.append(condition)
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            str(pid): p.to_dict() for pid, p in self._plans.items()
        }
