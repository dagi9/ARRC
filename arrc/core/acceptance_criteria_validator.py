"""AcceptanceCriteriaValidator for ARRC M9.5.3.

Validates tasks against their original acceptance criteria. Each criterion
produces PASS / FAIL / BLOCKED / NOT_VERIFIABLE with evidence and an
explanation.

Does not silently invent criteria. Preserves original task requirements.
Distinguishes objectively verifiable criteria from subjective criteria.
Does not mark an unverified criterion as passed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class CriterionStatus(str):
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    NOT_VERIFIABLE = "not_verifiable"


@dataclass
class CriterionResult:
    """Result of evaluating a single acceptance criterion."""

    criterion_id: str
    criterion_text: str
    criterion_type: str  # objective, subjective, structural, behavioral
    status: str
    evidence: str
    explanation: str
    verified_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "criterion_id": self.criterion_id,
            "criterion_text": self.criterion_text,
            "criterion_type": self.criterion_type,
            "status": self.status,
            "evidence": self.evidence,
            "explanation": self.explanation,
            "verified_at": self.verified_at,
        }


@dataclass
class AcceptanceCriteriaValidationResult:
    """Result of validating all acceptance criteria for a task."""

    task_id: str
    overall_status: str
    criteria: list[CriterionResult] = field(default_factory=list)
    passed_count: int = 0
    failed_count: int = 0
    blocked_count: int = 0
    not_verifiable_count: int = 0
    mandatory_unverified: bool = False
    validated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "overall_status": self.overall_status,
            "criteria": [c.to_dict() for c in self.criteria],
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "blocked_count": self.blocked_count,
            "not_verifiable_count": self.not_verifiable_count,
            "mandatory_unverified": self.mandatory_unverified,
            "validated_at": self.validated_at,
        }


class AcceptanceCriteriaValidator:
    """Evaluates acceptance criteria against available evidence.

    Criteria can be:
    - objective: verifiable from artifacts/tests (PASS/FAIL)
    - structural: verifiable from file presence/structure (PASS/FAIL)
    - behavioral: requires test execution or observation (PASS/FAIL/BLOCKED)
    - subjective: cannot be objectively verified (NOT_VERIFIABLE unless
      supported by independent evidence)
    """

    def __init__(self) -> None:
        pass

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def validate(
        self,
        *,
        task_id: str,
        acceptance_criteria: list[str] | None,
        artifact_verification: dict[str, Any] | None = None,
        test_results: dict[str, Any] | None = None,
        required_criteria: list[str] | None = None,
    ) -> AcceptanceCriteriaValidationResult:
        """Validate acceptance criteria against available evidence.

        artifact_verification: result from ArtifactVerifier.verify_deliverables.
        test_results: result from TestVerificationEngine.run_tests.
        required_criteria: criterion indices (0-based) that are mandatory.
        """
        acceptance_criteria = list(acceptance_criteria or [])
        required_criteria = set(required_criteria or [])
        artifact_verification = artifact_verification or {}
        test_results = test_results or {}

        criteria: list[CriterionResult] = []
        passed = failed = blocked = not_verifiable = 0
        mandatory_unverified = False

        # Aggregate evidence booleans
        artifacts_ok = artifact_verification.get("overall_status") == "pass"
        artifacts_blocked = artifact_verification.get("overall_status") == "blocked"
        tests_passed = test_results.get("overall_status") == "pass"
        tests_failed = test_results.get("overall_status") == "fail"
        tests_blocked = test_results.get("overall_status") == "blocked"
        tests_unavailable = test_results.get("overall_status") in (
            "not_verifiable",
            "blocked",
        ) and test_results.get("runner_available") is False

        for idx, text in enumerate(acceptance_criteria):
            ctext = (text or "").strip()
            if not ctext:
                continue
            cid = f"criterion-{idx}"
            ctype = self._classify_criterion(ctext)
            result = self._evaluate_single(
                criterion_id=cid,
                criterion_text=ctext,
                criterion_type=ctype,
                idx=idx,
                artifacts_ok=artifacts_ok,
                artifacts_blocked=artifacts_blocked,
                tests_passed=tests_passed,
                tests_failed=tests_failed,
                tests_blocked=tests_blocked,
                tests_unavailable=tests_unavailable,
                required_criteria=required_criteria,
            )
            criteria.append(result)
            if result.status == CriterionStatus.PASS:
                passed += 1
            elif result.status == CriterionStatus.FAIL:
                failed += 1
            elif result.status == CriterionStatus.BLOCKED:
                blocked += 1
            else:
                not_verifiable += 1
            if idx in required_criteria and result.status != CriterionStatus.PASS:
                mandatory_unverified = True

        # Overall: a task cannot receive unconditional approval while
        # mandatory criteria remain unverified.
        if mandatory_unverified:
            overall = CriterionStatus.FAIL
        elif not_verifiable > 0 and failed == 0 and blocked == 0:
            overall = CriterionStatus.NOT_VERIFIABLE
        elif failed > 0:
            overall = CriterionStatus.FAIL
        elif blocked > 0:
            overall = CriterionStatus.BLOCKED
        elif len(criteria) == 0:
            overall = CriterionStatus.NOT_VERIFIABLE
        else:
            overall = CriterionStatus.PASS

        return AcceptanceCriteriaValidationResult(
            task_id=task_id,
            overall_status=overall,
            criteria=criteria,
            passed_count=passed,
            failed_count=failed,
            blocked_count=blocked,
            not_verifiable_count=not_verifiable,
            mandatory_unverified=mandatory_unverified,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _classify_criterion(self, text: str) -> str:
        """Classify a criterion into objective/structural/behavioral/subjective."""
        low = text.lower()
        structural = [
            "file", "exists", "present", "directory", "path", "artifact",
            "deliverable", "documentation", "readme", "config",
        ]
        behavioral = [
            "test", "pass", "fail", "behavior", "demonstrat", "function",
            "work", "run", "execute", "output", "return",
        ]
        subjective = [
            "quality", "maintainable", "readable", "well-structured",
            "efficient", "elegant", "best practice", "appropriate",
        ]
        if any(k in low for k in structural):
            return "structural"
        if any(k in low for k in behavioral):
            return "behavioral"
        if any(k in low for k in subjective):
            return "subjective"
        return "objective"

    def _evaluate_single(
        self,
        *,
        criterion_id: str,
        criterion_text: str,
        criterion_type: str,
        idx: int,
        artifacts_ok: bool,
        artifacts_blocked: bool,
        tests_passed: bool,
        tests_failed: bool,
        tests_blocked: bool,
        tests_unavailable: bool,
        required_criteria: set[int],
    ) -> CriterionResult:
        low = criterion_text.lower()
        mandatory = idx in required_criteria

        # Structural criteria: verify against artifact existence.
        if any(k in low for k in ("file", "exists", "present", "artifact", "deliverable")):
            if artifacts_ok:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.PASS,
                    evidence="Required artifacts verified present and valid",
                    explanation=(
                        f"Criterion '{criterion_text}' satisfied: artifact "
                        "verification passed for required deliverables."
                    ),
                )
            if artifacts_blocked:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.BLOCKED,
                    evidence="Artifact verification blocked",
                    explanation=(
                        f"Criterion '{criterion_text}' cannot be confirmed: "
                        "artifact verification is blocked."
                    ),
                )
            return CriterionResult(
                criterion_id=criterion_id,
                criterion_text=criterion_text,
                criterion_type=criterion_type,
                status=CriterionStatus.FAIL if mandatory else CriterionStatus.NOT_VERIFIABLE,
                evidence="Required artifacts not verified",
                explanation=(
                    f"Criterion '{criterion_text}' not met: required artifact "
                    "verification did not pass."
                ),
            )

        # Documentation / config criteria.
        if any(k in low for k in ("readme", "documentation", "config")):
            if artifacts_ok:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.PASS,
                    evidence="Documentation/config artifacts verified present",
                    explanation=(
                        f"Criterion '{criterion_text}' satisfied: required "
                        "documentation artifacts verified."
                    ),
                )
            return CriterionResult(
                criterion_id=criterion_id,
                criterion_text=criterion_text,
                criterion_type=criterion_type,
                status=CriterionStatus.FAIL if mandatory else CriterionStatus.NOT_VERIFIABLE,
                evidence="Documentation artifacts not verified",
                explanation=(
                    f"Criterion '{criterion_text}' not met: documentation "
                    "artifacts not verified present."
                ),
            )

        # Behavioral / test criteria.
        if any(k in low for k in ("test", "pass", "fail", "behavior", "function", "run", "execute")):
            if tests_passed:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.PASS,
                    evidence="Relevant tests executed and passed",
                    explanation=(
                        f"Criterion '{criterion_text}' satisfied: test "
                        "execution passed."
                    ),
                )
            if tests_failed:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.FAIL,
                    evidence="Relevant tests executed and failed",
                    explanation=(
                        f"Criterion '{criterion_text}' not met: test "
                        "execution failed."
                    ),
                )
            if tests_blocked or tests_unavailable:
                return CriterionResult(
                    criterion_id=criterion_id,
                    criterion_text=criterion_text,
                    criterion_type=criterion_type,
                    status=CriterionStatus.BLOCKED,
                    evidence="Test execution unavailable or blocked",
                    explanation=(
                        f"Criterion '{criterion_text}' cannot be verified: "
                        "test execution is blocked or runner unavailable."
                    ),
                )
            return CriterionResult(
                criterion_id=criterion_id,
                criterion_text=criterion_text,
                criterion_type=criterion_type,
                status=CriterionStatus.NOT_VERIFIABLE,
                evidence="No test execution evidence",
                explanation=(
                    f"Criterion '{criterion_text}' not verifiable: no test "
                    "execution evidence available."
                ),
            )

        # Subjective criteria: not objectively verifiable without evidence.
        if criterion_type == "subjective":
            return CriterionResult(
                criterion_id=criterion_id,
                criterion_text=criterion_text,
                criterion_type=criterion_type,
                status=CriterionStatus.NOT_VERIFIABLE,
                evidence="No independent evidence for subjective criterion",
                explanation=(
                    f"Criterion '{criterion_text}' is subjective and cannot "
                    "be objectively verified from available evidence."
                ),
            )

        # Default objective: not verifiable without specific evidence.
        return CriterionResult(
            criterion_id=criterion_id,
            criterion_text=criterion_text,
            criterion_type=criterion_type,
            status=CriterionStatus.NOT_VERIFIABLE,
            evidence="No objective evidence available",
            explanation=(
                f"Criterion '{criterion_text}' cannot be objectively "
                "verified from available evidence."
            ),
        )
