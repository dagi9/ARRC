"""Intent Engineering System — Engineering Specification model.

An EngineeringSpecification is a structured, validated, traceable
translation of a user's natural-language objective into a form that
downstream subsystems (AWE, ACTIS, Orchestrator) can act on.

The specification distinguishes explicitly stated requirements from
inferred requirements, assumptions, and unknowns, so that a model-generated
hypothesis never silently becomes a confirmed user requirement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import ObjectiveID, ProjectID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


class SpecificationCategory(str, Enum):
    """High-level category of an engineering objective."""

    BUG_FIX = "bug_fix"
    FEATURE_IMPLEMENTATION = "feature_implementation"
    GREENFIELD_DEVELOPMENT = "greenfield_development"
    REFACTORING = "refactoring"
    ARCHITECTURE_CHANGE = "architecture_change"
    CODE_REVIEW = "code_review"
    TESTING = "testing"
    DOCUMENTATION = "documentation"
    SECURITY_REMEDIATION = "security_remediation"
    PERFORMANCE_OPTIMIZATION = "performance_optimization"
    INTEGRATION_WORK = "integration_work"
    INVESTIGATION_DIAGNOSIS = "investigation_diagnosis"
    OTHER = "other"


class ApprovalStatus(str, Enum):
    """Lifecycle state of a specification."""

    DRAFT = "draft"
    PROCESSING = "processing"
    NEEDS_CLARIFICATION = "needs_clarification"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"
    COMPLETED = "completed"

    def is_terminal(self) -> bool:
        return self in (
            ApprovalStatus.APPROVED,
            ApprovalStatus.SUPERSEDED,
            ApprovalStatus.REJECTED,
            ApprovalStatus.COMPLETED,
            ApprovalStatus.DRAFT,
        )


# Valid specification lifecycle transitions.
VALID_SPEC_TRANSITIONS: dict[ApprovalStatus, set[ApprovalStatus]] = {
    ApprovalStatus.DRAFT: {
        ApprovalStatus.PROCESSING,
        ApprovalStatus.NEEDS_CLARIFICATION,
        ApprovalStatus.REJECTED,
        ApprovalStatus.SUPERSEDED,
    },
    ApprovalStatus.PROCESSING: {
        ApprovalStatus.NEEDS_CLARIFICATION,
        ApprovalStatus.READY_FOR_REVIEW,
        ApprovalStatus.REJECTED,
        ApprovalStatus.SUPERSEDED,
    },
    ApprovalStatus.NEEDS_CLARIFICATION: {
        ApprovalStatus.PROCESSING,
        ApprovalStatus.READY_FOR_REVIEW,
        ApprovalStatus.REJECTED,
        ApprovalStatus.SUPERSEDED,
    },
    ApprovalStatus.READY_FOR_REVIEW: {
        ApprovalStatus.APPROVED,
        ApprovalStatus.REJECTED,
        ApprovalStatus.NEEDS_CLARIFICATION,
        ApprovalStatus.SUPERSEDED,
    },
    ApprovalStatus.APPROVED: {
        ApprovalStatus.COMPLETED,
        ApprovalStatus.SUPERSEDED,
    },
    ApprovalStatus.SUPERSEDED: set(),
    ApprovalStatus.REJECTED: set(),
    ApprovalStatus.COMPLETED: set(),
}


@dataclass
class Requirement:
    """A single extracted requirement."""

    requirement_id: str
    description: str
    category: str  # functional / non-functional / operational
    source: str  # stated / inferred / assumed / recommended
    acceptance_criterion: Optional[str] = None
    confidence: float = 0.5  # 0.0-1.0
    provenance: str = "inferred"


@dataclass
class Constraint:
    """A single constraint on the engineering work."""

    constraint_id: str
    description: str
    category: str  # technical / operational / resource / security
    source: str  # stated / inferred / assumed
    confidence: float = 0.5


@dataclass
class Assumption:
    """An assumption made during intent processing."""

    assumption_id: str
    description: str
    rationale: str
    confidence: float = 0.5
    requires_confirmation: bool = True


@dataclass
class Unknown:
    """An unresolved question / unknown identified during processing."""

    unknown_id: str
    question: str
    importance: str  # low / medium / high / critical
    affects: list[str] = field(default_factory=list)  # requirement/deliverable ids


@dataclass
class Risk:
    """An identified risk."""

    risk_id: str
    description: str
    severity: str  # low / medium / high / critical
    mitigation: Optional[str] = None


@dataclass
class EngineeringSpecification:
    """Canonical structured specification produced by IES.

    Translates a human objective into an engineering specification that
    downstream subsystems (AWE, ACTIS, Orchestrator) can act on.

    Every field carries provenance so that inferred / assumed information
    is never confused with user-stated fact.
    """

    specification_id: str
    original_objective: str
    normalized_objective: str
    project_id: Optional[ProjectID] = None
    objective_category: SpecificationCategory = SpecificationCategory.OTHER
    requested_outcome: str = ""
    functional_requirements: list[Requirement] = field(default_factory=list)
    non_functional_requirements: list[Requirement] = field(default_factory=list)
    technical_constraints: list[Constraint] = field(default_factory=list)
    operational_constraints: list[Constraint] = field(default_factory=list)
    user_preferences: dict[str, Any] = field(default_factory=dict)
    acceptance_criteria: list[str] = field(default_factory=list)
    expected_deliverables: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    assumptions: list[Assumption] = field(default_factory=list)
    unresolved_questions: list[Unknown] = field(default_factory=list)
    identified_risks: list[Risk] = field(default_factory=list)
    scope_boundaries: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.5  # 0.0-1.0 overall spec confidence
    provenance: str = "inferred"  # how the spec was established
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    version: int = 1
    approval_status: ApprovalStatus = ApprovalStatus.DRAFT
    clarification_questions: list[str] = field(default_factory=list)
    answers_received: dict[str, str] = field(default_factory=dict)
    superseded_by: Optional[str] = None  # specification_id of successor
    supersedes: Optional[str] = None  # specification_id of predecessor

    def to_dict(self) -> dict[str, Any]:
        return {
            "specification_id": self.specification_id,
            "original_objective": self.original_objective,
            "normalized_objective": self.normalized_objective,
            "project_id": str(self.project_id) if self.project_id else None,
            "objective_category": self.objective_category.value,
            "requested_outcome": self.requested_outcome,
            "functional_requirements": [r.__dict__ for r in self.functional_requirements],
            "non_functional_requirements": [
                r.__dict__ for r in self.non_functional_requirements
            ],
            "technical_constraints": [c.__dict__ for c in self.technical_constraints],
            "operational_constraints": [c.__dict__ for c in self.operational_constraints],
            "user_preferences": self.user_preferences,
            "acceptance_criteria": self.acceptance_criteria,
            "expected_deliverables": self.expected_deliverables,
            "dependencies": self.dependencies,
            "assumptions": [a.__dict__ for a in self.assumptions],
            "unresolved_questions": [u.__dict__ for u in self.unresolved_questions],
            "identified_risks": [r.__dict__ for r in self.identified_risks],
            "scope_boundaries": self.scope_boundaries,
            "confidence": self.confidence,
            "provenance": self.provenance,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "version": self.version,
            "approval_status": self.approval_status.value,
            "clarification_questions": self.clarification_questions,
            "answers_received": self.answers_received,
            "superseded_by": self.superseded_by,
            "supersedes": self.supersedes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EngineeringSpecification":
        return cls(
            specification_id=data["specification_id"],
            original_objective=data["original_objective"],
            normalized_objective=data.get("normalized_objective", data["original_objective"]),
            project_id=ProjectID(data["project_id"]) if data.get("project_id") else None,
            objective_category=SpecificationCategory(
                data.get("objective_category", "other")
            ),
            requested_outcome=data.get("requested_outcome", ""),
            functional_requirements=[
                Requirement(**r) for r in data.get("functional_requirements", [])
            ],
            non_functional_requirements=[
                Requirement(**r)
                for r in data.get("non_functional_requirements", [])
            ],
            technical_constraints=[
                Constraint(**c) for c in data.get("technical_constraints", [])
            ],
            operational_constraints=[
                Constraint(**c) for c in data.get("operational_constraints", [])
            ],
            user_preferences=data.get("user_preferences", {}),
            acceptance_criteria=list(data.get("acceptance_criteria", [])),
            expected_deliverables=list(data.get("expected_deliverables", [])),
            dependencies=list(data.get("dependencies", [])),
            assumptions=[Assumption(**a) for a in data.get("assumptions", [])],
            unresolved_questions=[
                Unknown(**u) for u in data.get("unresolved_questions", [])
            ],
            identified_risks=[Risk(**r) for r in data.get("identified_risks", [])],
            scope_boundaries=data.get("scope_boundaries", {}),
            confidence=float(data.get("confidence", 0.5)),
            provenance=data.get("provenance", "inferred"),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            version=int(data.get("version", 1)),
            approval_status=ApprovalStatus(
                data.get("approval_status", "draft")
            ),
            clarification_questions=list(
                data.get("clarification_questions", [])
            ),
            answers_received=data.get("answers_received", {}),
            superseded_by=data.get("superseded_by"),
            supersedes=data.get("supersedes"),
        )

    def is_terminal(self) -> bool:
        return self.approval_status.is_terminal()

    def can_transition(self, new_status: ApprovalStatus) -> bool:
        return new_status in VALID_SPEC_TRANSITIONS.get(self.approval_status, set())

    def transition(self, new_status: ApprovalStatus) -> None:
        if not self.can_transition(new_status):
            raise ValueError(
                f"Invalid specification transition: "
                f"{self.approval_status.value} -> {new_status.value}"
            )
        self.approval_status = new_status
        self.updated_at = _now()

    def requirement_count(self) -> int:
        return len(self.functional_requirements) + len(
            self.non_functional_requirements
        )

    def has_unresolved_questions(self) -> bool:
        return len(self.unresolved_questions) > 0

    def stated_requirement_count(self) -> int:
        """Count requirements explicitly stated by the user (not inferred)."""
        stated = 0
        for r in self.functional_requirements + self.non_functional_requirements:
            if r.source == "stated":
                stated += 1
        return stated
