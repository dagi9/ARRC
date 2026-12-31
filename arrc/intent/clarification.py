"""Intent Engineering System — clarification and autonomy policy.

Clarification policy distinguishes information that IES may safely infer
from information that requires user clarification or authorization.

The policy follows the principle: never invent user approval, and never
ask the user to clarify information that PIS can establish from repository
evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class ClarificationCategory(str):
    """Categories of clarification need."""

    SAFE_TO_INFER = "safe_to_infer"
    INVESTIGATE_BEFORE_ASKING = "investigate_before_asking"
    REQUIRES_USER_CLARIFICATION = "requires_user_clarification"
    REQUIRES_USER_AUTHORIZATION = "requires_user_authorization"


@dataclass
class ClarificationNeed:
    """A single clarification item identified during intent processing."""

    need_id: str
    category: str  # ClarificationCategory value
    question: str
    why_it_matters: str
    related_requirement: Optional[str] = None  # requirement id
    related_deliverable: Optional[str] = None
    can_be_deferred: bool = True
    created_at: str = field(default_factory=_now)
    answered: bool = False
    answer: Optional[str] = None


@dataclass
class ClarificationPolicy:
    """Explicit clarification and autonomy policy.

    Governs what IES may safely infer versus what requires user
    clarification or authorization.
    """

    # Requirement categories considered safe to infer (low-risk defaults,
    # reversible implementation details, ordinary naming conventions).
    safe_to_infer_categories: list[str] = field(
        default_factory=lambda: [
            "implementation_detail",
            "naming_convention",
            "low_risk_default",
            "discoverable_repository_info",
        ]
    )

    # Requirement categories that should be investigated (via PIS / ACTIS)
    # before asking the user.
    investigate_before_asking_categories: list[str] = field(
        default_factory=lambda: [
            "existing_architecture",
            "available_dependencies",
            "project_conventions",
            "supported_runtime_capabilities",
            "existing_tests",
            "existing_configuration",
        ]
    )

    # Requirement categories that require user clarification or authorization.
    requires_user_clarification_categories: list[str] = field(
        default_factory=lambda: [
            "materially_different_interpretation",
            "consequential_scope_change",
            "irreversible_action",
            "externally_visible_action",
            "unclear_security_requirement",
            "unclear_data_handling_requirement",
            "decision_changing_deliverables",
        ]
    )

    # Auto-approve thresholds.
    auto_approve_confidence_threshold: float = 0.8
    max_clarification_rounds: int = 3

    def classify_need(
        self,
        category: str,
        is_reversible: bool = True,
        is_security_relevant: bool = False,
        is_data_handling_relevant: bool = False,
        changes_scope: bool = False,
    ) -> str:
        """Classify a clarification need into a policy category.

        Returns one of the ClarificationCategory values.
        """
        # Authorization-required cases (highest priority).
        if is_security_relevant or is_data_handling_relevant:
            return ClarificationCategory.REQUIRES_USER_AUTHORIZATION
        if changes_scope:
            return ClarificationCategory.REQUIRES_USER_CLARIFICATION

        # Safe-to-infer cases.
        if category in self.safe_to_infer_categories and is_reversible:
            return ClarificationCategory.SAFE_TO_INFER

        # Investigate-before-asking cases.
        if category in self.investigate_before_asking_categories:
            return ClarificationCategory.INVESTIGATE_BEFORE_ASKING

        # Requires user clarification.
        if category in self.requires_user_clarification_categories:
            return ClarificationCategory.REQUIRES_USER_CLARIFICATION

        # Default: investigate before asking (conservative).
        return ClarificationCategory.INVESTIGATE_BEFORE_ASKING

    def should_auto_approve(self, confidence: float) -> bool:
        """True if a specification with this confidence may be auto-approved
        in Direct mode."""
        return confidence >= self.auto_approve_confidence_threshold

    def clarification_rounds_exhausted(self, rounds_used: int) -> bool:
        return rounds_used >= self.max_clarification_rounds


@dataclass
class ClarificationSession:
    """A clarification session tracking back-and-forth with the user."""

    session_id: str
    specification_id: str
    needs: list[ClarificationNeed] = field(default_factory=list)
    rounds_used: int = 0
    completed: bool = False
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def add_need(self, need: ClarificationNeed) -> None:
        self.needs.append(need)
        self.updated_at = _now()

    def answer_need(self, need_id: str, answer: str) -> bool:
        for need in self.needs:
            if need.need_id == need_id:
                need.answered = True
                need.answer = answer
                self.updated_at = _now()
                return True
        return False

    def unanswered_count(self) -> int:
        return sum(1 for n in self.needs if not n.answered)

    def all_answered(self) -> bool:
        return len(self.needs) > 0 and self.unanswered_count() == 0
