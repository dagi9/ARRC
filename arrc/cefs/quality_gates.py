"""CEFS — Quality Gate system.

Configurable quality gate framework with required gate categories:
- Static Quality: syntax validation, linting, type checking, static analysis
- Functional Quality: unit tests, integration tests, E2E tests, API contracts
- Build Quality: build execution, dependency resolution, packaging, artifact integrity
- Regression Quality: existing functionality preservation, targeted regression tests
- Security Quality: secret exposure, unsafe filesystem access, permission violations
- Artifact Quality: deliverables exist, readable, valid formats, provenance
- Integration Quality: change-set integration, conflict resolution, post-integration tests

Quality gates are configurable per verification plan. Mandatory gates cannot
be bypassed. Risk adaptation may increase depth but never silently removes
mandatory gates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class QualityGateCategory(str, Enum):
    """Categories of quality gates."""

    STATIC = "static"            # syntax, lint, type, static analysis
    FUNCTIONAL = "functional"    # unit, integration, E2E, API contracts
    BUILD = "build"              # build execution, dependency, packaging
    REGRESSION = "regression"    # existing functionality preservation
    SECURITY = "security"        # secrets, filesystem access, permissions
    ARTIFACT = "artifact"        # deliverables exist, valid, provenance
    INTEGRATION = "integration"  # change-set integration, conflict resolution


class QualityGateStatus(str, Enum):
    """Status of a quality gate execution."""

    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    NOT_APPLICABLE = "not_applicable"


@dataclass
class QualityGateResult:
    """Result of executing a single quality gate."""

    gate_id: str
    gate_category: QualityGateCategory
    gate_name: str
    status: QualityGateStatus = QualityGateStatus.PENDING
    score: float = 0.0  # 0.0 to 1.0
    details: dict[str, Any] = field(default_factory=dict)
    evidence_refs: list[str] = field(default_factory=list)
    error_message: Optional[str] = None
    execution_time_ms: Optional[float] = None
    completed_at: Optional[str] = None
    mandatory: bool = True

    def is_passed(self) -> bool:
        return self.status == QualityGateStatus.PASSED

    def is_failed(self) -> bool:
        return self.status == QualityGateStatus.FAILED

    def is_blocked(self) -> bool:
        return self.status == QualityGateStatus.BLOCKED

    def is_mandatory(self) -> bool:
        return self.mandatory

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "gate_category": self.gate_category.value,
            "gate_name": self.gate_name,
            "status": self.status.value,
            "score": self.score,
            "details": self.details,
            "evidence_refs": self.evidence_refs,
            "error_message": self.error_message,
            "execution_time_ms": self.execution_time_ms,
            "completed_at": self.completed_at,
            "mandatory": self.mandatory,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QualityGateResult":
        return cls(
            gate_id=data["gate_id"],
            gate_category=QualityGateCategory(data.get("gate_category", "static")),
            gate_name=data["gate_name"],
            status=QualityGateStatus(data.get("status", "pending")),
            score=float(data.get("score", 0.0)),
            details=data.get("details", {}),
            evidence_refs=list(data.get("evidence_refs", [])),
            error_message=data.get("error_message"),
            execution_time_ms=data.get("execution_time_ms"),
            completed_at=data.get("completed_at"),
            mandatory=bool(data.get("mandatory", True)),
        )


@dataclass
class QualityGate:
    """A quality gate definition."""

    gate_id: str
    gate_category: QualityGateCategory
    gate_name: str
    description: str
    mandatory: bool = True
    tool_id: Optional[str] = None  # ACTIS tool ID for execution
    default_parameters: dict[str, Any] = field(default_factory=dict)
    default_timeout_seconds: float = 60.0
    retry_count: int = 0
    depends_on: list[str] = field(default_factory=list)  # gate_ids
    applicable_scopes: list[str] = field(default_factory=list)  # VerificationScope values

    def is_applicable_to_scope(self, scope: str) -> bool:
        if not self.applicable_scopes:
            return True  # applicable to all scopes if none specified
        return scope in self.applicable_scopes

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "gate_category": self.gate_category.value,
            "gate_name": self.gate_name,
            "description": self.description,
            "mandatory": self.mandatory,
            "tool_id": self.tool_id,
            "default_parameters": self.default_parameters,
            "default_timeout_seconds": self.default_timeout_seconds,
            "retry_count": self.retry_count,
            "depends_on": self.depends_on,
            "applicable_scopes": self.applicable_scopes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QualityGate":
        return cls(
            gate_id=data["gate_id"],
            gate_category=QualityGateCategory(data.get("gate_category", "static")),
            gate_name=data["gate_name"],
            description=data.get("description", ""),
            mandatory=bool(data.get("mandatory", True)),
            tool_id=data.get("tool_id"),
            default_parameters=data.get("default_parameters", {}),
            default_timeout_seconds=float(data.get("default_timeout_seconds", 60.0)),
            retry_count=int(data.get("retry_count", 0)),
            depends_on=list(data.get("depends_on", [])),
            applicable_scopes=list(data.get("applicable_scopes", [])),
        )


# Built-in quality gate definitions
BUILTIN_QUALITY_GATES: dict[str, QualityGate] = {
    "syntax_validation": QualityGate(
        gate_id="syntax_validation",
        gate_category=QualityGateCategory.STATIC,
        gate_name="Syntax Validation",
        description="Validates Python syntax of changed files",
        mandatory=True,
        applicable_scopes=[
            "agent_contribution", "individual_task", "change_set",
            "integrated_workspace", "full_project", "final_deliverable",
        ],
    ),
    "linting": QualityGate(
        gate_id="linting",
        gate_category=QualityGateCategory.STATIC,
        gate_name="Linting",
        description="Runs project-configured linter on changed files",
        mandatory=False,
        applicable_scopes=[
            "agent_contribution", "individual_task", "change_set",
            "integrated_workspace", "full_project", "final_deliverable",
        ],
    ),
    "type_checking": QualityGate(
        gate_id="type_checking",
        gate_category=QualityGateCategory.STATIC,
        gate_name="Type Checking",
        description="Runs project-configured type checker on changed files",
        mandatory=False,
        applicable_scopes=[
            "individual_task", "change_set", "integrated_workspace",
            "full_project", "final_deliverable",
        ],
    ),
    "unit_tests": QualityGate(
        gate_id="unit_tests",
        gate_category=QualityGateCategory.FUNCTIONAL,
        gate_name="Unit Tests",
        description="Executes relevant unit tests for changed files",
        mandatory=True,
        applicable_scopes=[
            "individual_task", "change_set", "integrated_workspace",
            "full_project", "final_deliverable",
        ],
    ),
    "integration_tests": QualityGate(
        gate_id="integration_tests",
        gate_category=QualityGateCategory.FUNCTIONAL,
        gate_name="Integration Tests",
        description="Executes relevant integration tests",
        mandatory=False,
        applicable_scopes=[
            "change_set", "integrated_workspace", "full_project",
            "final_deliverable",
        ],
    ),
    "build_validation": QualityGate(
        gate_id="build_validation",
        gate_category=QualityGateCategory.BUILD,
        gate_name="Build Validation",
        description="Validates build execution and artifact integrity",
        mandatory=False,
        applicable_scopes=[
            "change_set", "integrated_workspace", "full_project",
            "final_deliverable",
        ],
    ),
    "regression_check": QualityGate(
        gate_id="regression_check",
        gate_category=QualityGateCategory.REGRESSION,
        gate_name="Regression Check",
        description="Verifies existing functionality is preserved",
        mandatory=False,
        applicable_scopes=[
            "change_set", "integrated_workspace", "full_project",
            "final_deliverable",
        ],
    ),
    "security_scan": QualityGate(
        gate_id="security_scan",
        gate_category=QualityGateCategory.SECURITY,
        gate_name="Security Scan",
        description="Detects secret exposure, unsafe filesystem access, permission violations",
        mandatory=True,
        applicable_scopes=[
            "change_set", "integrated_workspace", "full_project",
            "final_deliverable",
        ],
    ),
    "artifact_verification": QualityGate(
        gate_id="artifact_verification",
        gate_category=QualityGateCategory.ARTIFACT,
        gate_name="Artifact Verification",
        description="Verifies expected deliverables exist and are valid",
        mandatory=True,
        applicable_scopes=[
            "agent_contribution", "individual_task", "change_set",
            "integrated_workspace", "full_project", "final_deliverable",
        ],
    ),
    "integration_check": QualityGate(
        gate_id="integration_check",
        gate_category=QualityGateCategory.INTEGRATION,
        gate_name="Integration Check",
        description="Verifies change-set integration succeeded and conflicts resolved",
        mandatory=True,
        applicable_scopes=[
            "integrated_workspace", "full_project", "final_deliverable",
        ],
    ),
}


class QualityGateManager:
    """Manages quality gate definitions and plan-specific gate selection."""

    def __init__(self) -> None:
        self._gates: dict[str, QualityGate] = {}
        # Register built-in gates
        for gate in BUILTIN_QUALITY_GATES.values():
            self._gates[gate.gate_id] = gate

    def register_gate(self, gate: QualityGate) -> None:
        self._gates[gate.gate_id] = gate

    def get_gate(self, gate_id: str) -> Optional[QualityGate]:
        return self._gates.get(gate_id)

    def list_gates(self) -> list[QualityGate]:
        return list(self._gates.values())

    def get_gates_for_profile(
        self,
        profile: VerificationProfile,
        scope: str,
    ) -> list[QualityGate]:
        """Return applicable gates for a verification profile and scope.

        Risk adaptation may add gates but never removes mandatory ones.
        """
        from arrc.cefs.verification_plan import VerificationProfile

        gates = []
        for gate in self._gates.values():
            if not gate.is_applicable_to_scope(scope):
                continue
            # Always include mandatory gates
            if gate.mandatory:
                gates.append(gate)
                continue
            # For optional gates, apply profile-based filtering
            if profile == VerificationProfile.LIGHTWEIGHT:
                # Only static + artifact gates
                if gate.gate_category in (
                    QualityGateCategory.STATIC,
                    QualityGateCategory.ARTIFACT,
                ):
                    gates.append(gate)
            elif profile == VerificationProfile.STANDARD:
                # Static + functional + artifact + security
                if gate.gate_category in (
                    QualityGateCategory.STATIC,
                    QualityGateCategory.FUNCTIONAL,
                    QualityGateCategory.ARTIFACT,
                    QualityGateCategory.SECURITY,
                ):
                    gates.append(gate)
            elif profile == VerificationProfile.COMPREHENSIVE:
                # All except possibly some optional
                if gate.gate_category != QualityGateCategory.INTEGRATION or scope in (
                    "integrated_workspace", "full_project", "final_deliverable"
                ):
                    gates.append(gate)
            elif profile == VerificationProfile.HIGH_ASSURANCE:
                # All gates mandatory
                gates.append(gate)
        return gates

    def create_plan_gate_results(
        self,
        gates: list[QualityGate],
    ) -> dict[str, QualityGateResult]:
        """Create pending gate results for a set of gates."""
        results: dict[str, QualityGateResult] = {}
        for gate in gates:
            results[gate.gate_id] = QualityGateResult(
                gate_id=gate.gate_id,
                gate_category=gate.gate_category,
                gate_name=gate.gate_name,
                status=QualityGateStatus.PENDING,
                mandatory=gate.mandatory,
            )
        return results

    def evaluate_plan_completion(
        self,
        gate_results: dict[str, QualityGateResult],
    ) -> tuple[bool, list[str]]:
        """Evaluate whether all mandatory gates have passed.

        Returns (all_mandatory_passed, list_of_failed_mandatory_gate_ids).
        """
        failed_mandatory: list[str] = []
        for gate_id, result in gate_results.items():
            if result.is_mandatory():
                if result.is_failed() or result.is_blocked():
                    failed_mandatory.append(gate_id)
                elif result.status != QualityGateStatus.PASSED:
                    # Not yet completed
                    return False, []
        return len(failed_mandatory) == 0, failed_mandatory


# Import VerificationProfile for type hints in get_gates_for_profile
from arrc.cefs.verification_plan import VerificationProfile  # noqa: E402
