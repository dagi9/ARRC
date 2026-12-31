"""CEFS — Failure Classification.

Structured VerificationFailure model that classifies failures into
categories such as syntax, test, build, dependency, interface contract
mismatch, regression, security violation, integration conflict,
acceptance-criteria failure, environment failure, infrastructure failure,
and unknown failure.

Deterministic classification wherever possible. Models may assist with
diagnosis, but their conclusions remain distinguishable from verified facts.

Does not confuse an unavailable test dependency with a failing product
implementation. Does not classify infrastructure failures as code defects
without evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FailureCategory(str, Enum):
    """Categories of verification failures."""

    SYNTAX = "syntax"                    # syntax failure
    TEST = "test"                        # test failure
    BUILD = "build"                      # build failure
    DEPENDENCY = "dependency"            # dependency failure
    INTERFACE = "interface"              # interface or contract mismatch
    REGRESSION = "regression"            # regression
    SECURITY = "security"                # security violation
    INTEGRATION = "integration"          # integration conflict
    ACCEPTANCE_CRITERIA = "acceptance_criteria"  # acceptance-criteria failure
    ENVIRONMENT = "environment"          # environment failure
    INFRASTRUCTURE = "infrastructure"    # infrastructure failure
    UNKNOWN = "unknown"                  # unknown failure


class FailureSeverity(str, Enum):
    """Severity of a verification failure."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class VerificationFailure:
    """A classified verification failure."""

    failure_id: str
    check_id: str
    gate_id: str
    category: FailureCategory
    severity: FailureSeverity
    affected_components: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    likely_cause: Optional[str] = None
    confidence: float = 0.0  # 0.0 to 1.0
    recommended_next_action: Optional[str] = None
    remediation_safe: bool = True  # whether automated remediation is safe
    human_escalation_required: bool = False
    description: str = ""
    created_at: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_critical(self) -> bool:
        return self.severity == FailureSeverity.CRITICAL

    def requires_escalation(self) -> bool:
        return self.human_escalation_required or self.is_critical()

    def can_auto_remediate(self) -> bool:
        return self.remediation_safe and not self.requires_escalation()

    def to_dict(self) -> dict[str, Any]:
        return {
            "failure_id": self.failure_id,
            "check_id": self.check_id,
            "gate_id": self.gate_id,
            "category": self.category.value,
            "severity": self.severity.value,
            "affected_components": self.affected_components,
            "evidence_refs": self.evidence_refs,
            "likely_cause": self.likely_cause,
            "confidence": self.confidence,
            "recommended_next_action": self.recommended_next_action,
            "remediation_safe": self.remediation_safe,
            "human_escalation_required": self.human_escalation_required,
            "description": self.description,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VerificationFailure":
        return cls(
            failure_id=data["failure_id"],
            check_id=data["check_id"],
            gate_id=data["gate_id"],
            category=FailureCategory(data.get("category", "unknown")),
            severity=FailureSeverity(data.get("severity", "medium")),
            affected_components=list(data.get("affected_components", [])),
            evidence_refs=list(data.get("evidence_refs", [])),
            likely_cause=data.get("likely_cause"),
            confidence=float(data.get("confidence", 0.0)),
            recommended_next_action=data.get("recommended_next_action"),
            remediation_safe=bool(data.get("remediation_safe", True)),
            human_escalation_required=bool(data.get("human_escalation_required", False)),
            description=data.get("description", ""),
            created_at=data.get("created_at", _now()),
            metadata=data.get("metadata", {}),
        )


class FailureClassifier:
    """Classifies verification failures into structured categories.

    Uses deterministic rules wherever possible. Model-assisted diagnosis
    remains distinguishable from verified facts.
    """

    @staticmethod
    def classify(
        *,
        check_type: str,
        gate_category: str,
        error_message: Optional[str] = None,
        exit_status: Optional[int] = None,
        stderr: Optional[str] = None,
        stdout: Optional[str] = None,
    ) -> tuple[FailureCategory, FailureSeverity, str, bool]:
        """Classify a failure.

        Returns (category, severity, likely_cause, remediation_safe).
        """
        error_text = (error_message or "" + " " + (stderr or "" + " " + (stdout or ""))).lower()

        # Infrastructure failures
        if any(k in error_text for k in (
            "connection refused", "timeout", "network", "unreachable",
            "gateway", "provider", "service unavailable",
        )):
            return FailureCategory.INFRASTRUCTURE, FailureSeverity.HIGH, \
                "Infrastructure or service unavailable", False

        # Environment failures
        if any(k in error_text for k in (
            "module not found", "import error", "dependency", "package not found",
            "command not found", "runner not available",
        )):
            return FailureCategory.ENVIRONMENT, FailureSeverity.MEDIUM, \
                "Missing dependency or environment issue", True

        # Syntax failures
        if check_type == "syntax" or "syntax error" in error_text or "indentationerror" in error_text:
            return FailureCategory.SYNTAX, FailureSeverity.HIGH, \
                "Syntax error in source code", True

        # Build failures
        if check_type == "build" or "build failed" in error_text or "compilation" in error_text:
            return FailureCategory.BUILD, FailureSeverity.HIGH, \
                "Build execution failed", True

        # Test failures
        if check_type == "test_execution" or "test" in error_text and ("failed" in error_text or "error" in error_text):
            return FailureCategory.TEST, FailureSeverity.HIGH, \
                "Test execution failed", True

        # Security violations
        if gate_category == "security" or any(k in error_text for k in (
            "secret", "credential", "permission denied", "unauthorized",
            "path traversal", "unsafe",
        )):
            return FailureCategory.SECURITY, FailureSeverity.CRITICAL, \
                "Security policy violation", False

        # Integration conflicts
        if gate_category == "integration" or "conflict" in error_text or "merge" in error_text:
            return FailureCategory.INTEGRATION, FailureSeverity.HIGH, \
                "Integration conflict detected", True

        # Acceptance criteria failures
        if gate_category == "acceptance_criteria" or "criterion" in error_text:
            return FailureCategory.ACCEPTANCE_CRITERIA, FailureSeverity.HIGH, \
                "Acceptance criterion not met", True

        # Interface/contract mismatches
        if any(k in error_text for k in (
            "interface", "contract", "signature", "mismatch", "type error",
        )):
            return FailureCategory.INTERFACE, FailureSeverity.HIGH, \
                "Interface or contract mismatch", True

        # Dependency failures
        if any(k in error_text for k in (
            "dependency", "import", "package", "module",
        )):
            return FailureCategory.DEPENDENCY, FailureSeverity.MEDIUM, \
                "Dependency resolution failure", True

        # Default: unknown
        return FailureCategory.UNKNOWN, FailureSeverity.MEDIUM, \
            "Unclassified failure", True
