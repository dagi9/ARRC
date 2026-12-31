"""Intent Engineering System — interaction modes.

Three modes govern how IES interacts with the user:

- Direct Mode: clear, sufficiently specified requests. Infer reasonable
  low-risk defaults, produce a specification, avoid unnecessary questioning.
- Guided Mode: objectives with meaningful ambiguity. Identify missing
  information, ask targeted questions, update the specification as answers
  arrive.
- Expert Mode: technically demanding users. Expose structured requirements
  and constraints, show assumptions and trade-offs, allow detailed review.

Mode selection is configurable and persistable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class InteractionMode(str, Enum):
    DIRECT = "direct"
    GUIDED = "guided"
    EXPERT = "expert"


@dataclass
class ModeConfiguration:
    """Configuration for an interaction mode."""

    mode: InteractionMode
    auto_approve_confidence_threshold: float = 0.8
    ask_clarifying_questions: bool = True
    expose_assumptions: bool = False
    require_explicit_approval: bool = False
    max_clarification_rounds: int = 3

    def should_auto_approve(self, confidence: float) -> bool:
        """True if a specification with this confidence may be auto-approved
        in Direct mode."""
        return confidence >= self.auto_approve_confidence_threshold


# Default configurations per mode.
DEFAULT_MODE_CONFIGS: dict[InteractionMode, ModeConfiguration] = {
    InteractionMode.DIRECT: ModeConfiguration(
        mode=InteractionMode.DIRECT,
        auto_approve_confidence_threshold=0.8,
        ask_clarifying_questions=False,
        expose_assumptions=True,
        require_explicit_approval=False,
        max_clarification_rounds=1,
    ),
    InteractionMode.GUIDED: ModeConfiguration(
        mode=InteractionMode.GUIDED,
        auto_approve_confidence_threshold=0.6,
        ask_clarifying_questions=True,
        expose_assumptions=True,
        require_explicit_approval=True,
        max_clarification_rounds=3,
    ),
    InteractionMode.EXPERT: ModeConfiguration(
        mode=InteractionMode.EXPERT,
        auto_approve_confidence_threshold=0.9,
        ask_clarifying_questions=False,
        expose_assumptions=True,
        require_explicit_approval=True,
        max_clarification_rounds=2,
    ),
}


@dataclass
class ModeDecision:
    """Records how a mode was selected and why."""

    selected_mode: InteractionMode
    reason: str
    objective_complexity: Optional[str] = None
    ambiguity_detected: bool = False
    user_preference: Optional[InteractionMode] = None
    created_at: str = field(default_factory=_now)


@dataclass
class ModeResult:
    """Result of processing an objective in a given mode."""

    mode: InteractionMode
    specification_id: str
    clarification_needed: bool = False
    clarification_questions: list[str] = field(default_factory=list)
    auto_approved: bool = False
    assumptions_exposed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class ModeSelector:
    """Selects the appropriate interaction mode for an objective."""

    def __init__(
        self,
        default_mode: InteractionMode = InteractionMode.GUIDED,
        user_preference: Optional[InteractionMode] = None,
    ) -> None:
        self.default_mode = default_mode
        self.user_preference = user_preference

    def select(
        self,
        objective: str,
        ambiguity_score: float = 0.0,
        complexity: Optional[str] = None,
        explicit_mode: Optional[InteractionMode] = None,
    ) -> ModeDecision:
        """Select an interaction mode.

        Explicit user preference takes highest priority. Otherwise, the
        default mode is used unless ambiguity is high enough to warrant
        Guided mode.
        """
        # Explicit user preference overrides everything.
        if explicit_mode is not None:
            return ModeDecision(
                selected_mode=explicit_mode,
                reason="explicit_user_preference",
                objective_complexity=complexity,
                ambiguity_detected=ambiguity_score > 0.5,
                user_preference=self.user_preference,
            )

        # User-configured preference.
        if self.user_preference is not None:
            return ModeDecision(
                selected_mode=self.user_preference,
                reason="user_configured_preference",
                objective_complexity=complexity,
                ambiguity_detected=ambiguity_score > 0.5,
                user_preference=self.user_preference,
            )

        # High ambiguity -> Guided mode.
        if ambiguity_score > 0.6:
            return ModeDecision(
                selected_mode=InteractionMode.GUIDED,
                reason="high_ambiguity",
                objective_complexity=complexity,
                ambiguity_detected=True,
            )

        return ModeDecision(
            selected_mode=self.default_mode,
            reason="default_mode",
            objective_complexity=complexity,
            ambiguity_detected=ambiguity_score > 0.5,
        )

    def config_for(self, mode: InteractionMode) -> ModeConfiguration:
        return DEFAULT_MODE_CONFIGS.get(
            mode, DEFAULT_MODE_CONFIGS[InteractionMode.GUIDED]
        )
