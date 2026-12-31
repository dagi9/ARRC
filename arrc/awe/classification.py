"""Adaptive Workflow Engine — work classification model.

Classifies engineering objectives into structured categories using the
EngineeringSpecification and relevant PIS evidence. Classification uses
deterministic rules where appropriate and model-assisted classification
where useful, but never depends on an LLM call for every classification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkCategory(str, Enum):
    """High-level category of engineering work."""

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


class ComplexityLevel(str, Enum):
    """Estimated task complexity."""

    TRIVIAL = "trivial"
    SIMPLE = "simple"
    MODERATE = "moderate"
    COMPLEX = "complex"
    VERY_COMPLEX = "very_complex"


class ScopeSize(str, Enum):
    """Estimated scope size."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    VERY_LARGE = "very_large"


class UncertaintyLevel(str, Enum):
    """Estimated uncertainty / unknowns."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class VerificationRequirement(str, Enum):
    """Level of verification required."""

    NONE = "none"
    BASIC = "basic"
    STANDARD = "standard"
    RIGOROUS = "rigorous"


@dataclass
class WorkClassification:
    """Structured classification of an engineering objective.

    Produced by AWE's classification stage and used to select an
    appropriate workflow pattern.
    """

    classification_id: str
    objective_id: str
    specification_id: str
    project_id: Optional[str] = None
    category: WorkCategory = WorkCategory.OTHER
    complexity: ComplexityLevel = ComplexityLevel.MODERATE
    scope: ScopeSize = ScopeSize.MEDIUM
    uncertainty: UncertaintyLevel = UncertaintyLevel.MODERATE
    technical_risk: str = "medium"  # low / medium / high / critical
    security_sensitivity: str = "low"  # low / medium / high / critical
    dependency_density: str = "low"  # low / medium / high
    project_familiarity: str = "medium"  # low / medium / high
    expected_parallelism: str = "low"  # low / medium / high
    verification_requirement: VerificationRequirement = (
        VerificationRequirement.STANDARD
    )
    estimated_resource_demand: str = "medium"  # low / medium / high / very_high
    classification_method: str = "deterministic"  # deterministic / model_assisted / hybrid
    confidence: float = 0.5  # 0.0-1.0
    reasoning: list[str] = field(default_factory=list)
    evidences: list[str] = field(default_factory=list)  # PIS evidence references
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "classification_id": self.classification_id,
            "objective_id": self.objective_id,
            "specification_id": self.specification_id,
            "project_id": self.project_id,
            "category": self.category.value,
            "complexity": self.complexity.value,
            "scope": self.scope.value,
            "uncertainty": self.uncertainty.value,
            "technical_risk": self.technical_risk,
            "security_sensitivity": self.security_sensitivity,
            "dependency_density": self.dependency_density,
            "project_familiarity": self.project_familiarity,
            "expected_parallelism": self.expected_parallelism,
            "verification_requirement": self.verification_requirement.value,
            "estimated_resource_demand": self.estimated_resource_demand,
            "classification_method": self.classification_method,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "evidences": self.evidences,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkClassification":
        return cls(
            classification_id=data["classification_id"],
            objective_id=data["objective_id"],
            specification_id=data["specification_id"],
            project_id=data.get("project_id"),
            category=WorkCategory(data.get("category", "other")),
            complexity=ComplexityLevel(data.get("complexity", "moderate")),
            scope=ScopeSize(data.get("scope", "medium")),
            uncertainty=UncertaintyLevel(data.get("uncertainty", "moderate")),
            technical_risk=data.get("technical_risk", "medium"),
            security_sensitivity=data.get("security_sensitivity", "low"),
            dependency_density=data.get("dependency_density", "low"),
            project_familiarity=data.get("project_familiarity", "medium"),
            expected_parallelism=data.get("expected_parallelism", "low"),
            verification_requirement=VerificationRequirement(
                data.get("verification_requirement", "standard")
            ),
            estimated_resource_demand=data.get("estimated_resource_demand", "medium"),
            classification_method=data.get("classification_method", "deterministic"),
            confidence=float(data.get("confidence", 0.5)),
            reasoning=list(data.get("reasoning", [])),
            evidences=list(data.get("evidences", [])),
            created_at=data.get("created_at", _now()),
        )

    def is_high_risk(self) -> bool:
        return self.technical_risk in ("high", "critical") or (
            self.security_sensitivity in ("high", "critical")
        )

    def needs_parallelism(self) -> bool:
        return self.expected_parallelism in ("medium", "high")

    def is_greenfield(self) -> bool:
        return self.category == WorkCategory.GREENFIELD_DEVELOPMENT


# Mapping from IES objective categories to AWE work categories.
OBJECTIVE_TO_WORK_CATEGORY: dict[str, WorkCategory] = {
    "bug_fix": WorkCategory.BUG_FIX,
    "feature_implementation": WorkCategory.FEATURE_IMPLEMENTATION,
    "greenfield_development": WorkCategory.GREENFIELD_DEVELOPMENT,
    "refactoring": WorkCategory.REFACTORING,
    "architecture_change": WorkCategory.ARCHITECTURE_CHANGE,
    "code_review": WorkCategory.CODE_REVIEW,
    "testing": WorkCategory.TESTING,
    "documentation": WorkCategory.DOCUMENTATION,
    "security_remediation": WorkCategory.SECURITY_REMEDIATION,
    "performance_optimization": WorkCategory.PERFORMANCE_OPTIMIZATION,
    "integration_work": WorkCategory.INTEGRATION_WORK,
    "investigation_diagnosis": WorkCategory.INVESTIGATION_DIAGNOSIS,
    "other": WorkCategory.OTHER,
}


class WorkClassifier:
    """Classifies engineering work using deterministic rules.

    Uses the EngineeringSpecification and PIS evidence to produce a
    WorkClassification. Does not require an LLM call for every
    classification; model-assisted classification is optional.
    """

    def __init__(self) -> None:
        pass

    def classify(
        self,
        specification,
        project_context: Optional[dict] = None,
        pis_evidence: Optional[list[str]] = None,
    ) -> WorkClassification:
        """Classify a specification into a work category with attributes."""
        from arrc.engineering.identifiers import ObjectiveID

        classification_id = _new_id("cls")
        project_context = project_context or {}
        pis_evidence = pis_evidence or []

        # Category from specification.
        category = OBJECTIVE_TO_WORK_CATEGORY.get(
            specification.objective_category.value, WorkCategory.OTHER
        )

        # Complexity from scope, requirements, and uncertainty.
        complexity = self._infer_complexity(specification, project_context)

        # Scope size.
        scope = self._infer_scope(specification, project_context)

        # Uncertainty from unresolved questions and assumptions.
        uncertainty = self._infer_uncertainty(specification)

        # Technical risk.
        technical_risk = self._infer_technical_risk(specification, project_context)

        # Security sensitivity.
        security_sensitivity = self._infer_security_sensitivity(
            specification, project_context
        )

        # Dependency density.
        dependency_density = self._infer_dependency_density(
            specification, project_context
        )

        # Project familiarity.
        project_familiarity = self._infer_familiarity(project_context)

        # Expected parallelism.
        expected_parallelism = self._infer_parallelism(
            specification, project_context
        )

        # Verification requirement.
        verification_requirement = self._infer_verification(
            specification, technical_risk, security_sensitivity
        )

        # Estimated resource demand.
        estimated_resource_demand = self._infer_resource_demand(
            complexity, scope, verification_requirement
        )

        # Reasoning and evidence.
        reasoning = self._build_reasoning(
            category, complexity, scope, uncertainty, technical_risk
        )
        evidences = list(pis_evidence)
        if project_context:
            evidences.append("PIS project context retrieved")

        classification_method = "deterministic"
        confidence = self._compute_classification_confidence(
            category, complexity, scope, uncertainty
        )

        return WorkClassification(
            classification_id=classification_id,
            objective_id=str(getattr(specification, "specification_id", "")),
            specification_id=str(getattr(specification, "specification_id", "")),
            project_id=getattr(specification, "project_id", None),
            category=category,
            complexity=complexity,
            scope=scope,
            uncertainty=uncertainty,
            technical_risk=technical_risk,
            security_sensitivity=security_sensitivity,
            dependency_density=dependency_density,
            project_familiarity=project_familiarity,
            expected_parallelism=expected_parallelism,
            verification_requirement=verification_requirement,
            estimated_resource_demand=estimated_resource_demand,
            classification_method=classification_method,
            confidence=confidence,
            reasoning=reasoning,
            evidences=evidences,
        )

    # ------------------------------------------------------------------
    # Deterministic inference helpers
    # ------------------------------------------------------------------

    def _infer_complexity(
        self, specification, project_context: dict
    ) -> ComplexityLevel:
        req_count = specification.requirement_count()
        stated = specification.stated_requirement_count()
        unknowns = len(specification.unresolved_questions)
        assumptions = len(specification.assumptions)
        deliverables = len(specification.expected_deliverables)

        score = 0
        score += min(req_count, 5)  # up to 5 from requirements
        score += min(unknowns, 3)  # up to 3 from unknowns
        score += min(assumptions, 2)  # up to 2 from assumptions
        score += min(deliverables, 3)  # up to 3 from deliverables
        if project_context.get("project_type") == "greenfield":
            score += 2
        if project_context.get("relevant_tests"):
            score -= 1  # existing tests reduce complexity

        if score <= 2:
            return ComplexityLevel.TRIVIAL
        if score <= 5:
            return ComplexityLevel.SIMPLE
        if score <= 9:
            return ComplexityLevel.MODERATE
        if score <= 13:
            return ComplexityLevel.COMPLEX
        return ComplexityLevel.VERY_COMPLEX

    def _infer_scope(self, specification, project_context: dict) -> ScopeSize:
        req_count = specification.requirement_count()
        deliverables = len(specification.expected_deliverables)
        if req_count >= 5 or deliverables >= 3:
            return ScopeSize.LARGE
        if req_count >= 3 or deliverables >= 2:
            return ScopeSize.MEDIUM
        return ScopeSize.SMALL

    def _infer_uncertainty(self, specification) -> UncertaintyLevel:
        unknowns = len(specification.unresolved_questions)
        assumptions = len(specification.assumptions)
        if unknowns >= 3 or assumptions >= 4:
            return UncertaintyLevel.VERY_HIGH
        if unknowns >= 2 or assumptions >= 3:
            return UncertaintyLevel.HIGH
        if unknowns >= 1 or assumptions >= 2:
            return UncertaintyLevel.MODERATE
        return UncertaintyLevel.LOW

    def _infer_technical_risk(
        self, specification, project_context: dict
    ) -> str:
        risk = "low"
        lower_obj = specification.original_objective.lower()
        if any(k in lower_obj for k in ["security", "auth", "payment", "encrypt"]):
            risk = "high"
        if any(k in lower_obj for k in ["architecture", "refactor", "migrate"]):
            risk = "medium" if risk == "low" else risk
        if specification.confidence < 0.5:
            risk = "high" if risk == "low" else risk
        return risk

    def _infer_security_sensitivity(
        self, specification, project_context: dict
    ) -> str:
        lower_obj = specification.original_objective.lower()
        if any(k in lower_obj for k in ["auth", "login", "payment", "encrypt", "secret"]):
            return "high"
        if any(k in lower_obj for k in ["user", "data", "profile", "account"]):
            return "medium"
        return "low"

    def _infer_dependency_density(
        self, specification, project_context: dict
    ) -> str:
        deps = len(specification.dependencies)
        if deps >= 3:
            return "high"
        if deps >= 1:
            return "medium"
        return "low"

    def _infer_familiarity(self, project_context: dict) -> str:
        if project_context.get("project_type") == "greenfield":
            return "low"
        if project_context.get("relevant_tests"):
            return "high"
        return "medium"

    def _infer_parallelism(
        self, specification, project_context: dict
    ) -> str:
        deliverables = len(specification.expected_deliverables)
        if deliverables >= 3:
            return "high"
        if deliverables >= 2:
            return "medium"
        return "low"

    def _infer_verification(
        self, specification, technical_risk: str, security_sensitivity: str
    ) -> VerificationRequirement:
        if technical_risk in ("high", "critical") or security_sensitivity in ("high", "critical"):
            return VerificationRequirement.RIGOROUS
        if technical_risk == "medium" or security_sensitivity == "medium":
            return VerificationRequirement.STANDARD
        if specification.objective_category.value in ("testing", "code_review"):
            return VerificationRequirement.STANDARD
        return VerificationRequirement.BASIC

    def _infer_resource_demand(
        self,
        complexity: ComplexityLevel,
        scope: ScopeSize,
        verification: VerificationRequirement,
    ) -> str:
        score = 0
        score += {"trivial": 0, "simple": 1, "moderate": 2, "complex": 3, "very_complex": 4}[
            complexity.value
        ]
        score += {"small": 0, "medium": 1, "large": 2, "very_large": 3}[scope.value]
        score += {"none": 0, "basic": 1, "standard": 2, "rigorous": 3}[
            verification.value
        ]
        if score <= 2:
            return "low"
        if score <= 5:
            return "medium"
        if score <= 8:
            return "high"
        return "very_high"

    def _build_reasoning(
        self,
        category: WorkCategory,
        complexity: ComplexityLevel,
        scope: ScopeSize,
        uncertainty: UncertaintyLevel,
        technical_risk: str,
    ) -> list[str]:
        reasons = [
            f"Classified as {category.value} based on objective content",
            f"Complexity assessed as {complexity.value}",
            f"Scope assessed as {scope.value}",
            f"Uncertainty assessed as {uncertainty.value}",
            f"Technical risk assessed as {technical_risk}",
        ]
        return reasons

    def _compute_classification_confidence(
        self,
        category: WorkCategory,
        complexity: ComplexityLevel,
        scope: ScopeSize,
        uncertainty: UncertaintyLevel,
    ) -> float:
        score = 0.7  # base for deterministic classification
        if category != WorkCategory.OTHER:
            score += 0.1
        if complexity in (ComplexityLevel.TRIVIAL, ComplexityLevel.SIMPLE):
            score += 0.1
        if uncertainty == UncertaintyLevel.LOW:
            score += 0.1
        return min(1.0, score)


def _new_id(prefix: str) -> str:
    import hashlib
    from datetime import datetime, timezone

    return f"{prefix}-{hashlib.sha256(datetime.now(timezone.utc).isoformat().encode()).hexdigest()[:12]}"
