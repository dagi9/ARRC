"""Agent Configuration System — Model Selection and Compatibility.

Selects appropriate LiteLLM models for agents based on task requirements,
model catalog metadata, and compatibility assessment.

Separates:
- Catalog availability (what models exist in the catalog)
- Compatibility assessment (does model meet requirements)
- Runtime provider availability (is the provider reachable)
- Runtime health (is the model currently responsive)

No direct NVIDIA NIM calls - all inference routes through LiteLLM.
No paid fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ModelCompatibilityStatus(str, Enum):
    """Result of model compatibility assessment."""

    COMPATIBLE = "compatible"       # model meets all requirements
    PARTIALLY_COMPATIBLE = "partially_compatible"  # meets most, minor gaps
    INCOMPATIBLE = "incompatible"   # does not meet key requirements
    BLOCKED = "blocked"             # model unavailable or not permitted
    UNKNOWN = "unknown"             # insufficient information to assess


@dataclass
class ModelCompatibilityFactor:
    """A single factor in model compatibility assessment."""

    name: str
    status: ModelCompatibilityStatus
    detail: str
    blocking: bool = False


@dataclass
class ModelCompatibilityResult:
    """Result of evaluating model compatibility for an agent."""

    model_alias: str
    model_provider: str = "litellm"
    status: ModelCompatibilityStatus = ModelCompatibilityStatus.UNKNOWN
    score: float = 0.0  # 0.0-1.0
    factors: list[ModelCompatibilityFactor] = field(default_factory=list)
    missing_capabilities: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def is_usable(self) -> bool:
        return self.status in (
            ModelCompatibilityStatus.COMPATIBLE,
            ModelCompatibilityStatus.PARTIALLY_COMPATIBLE,
        )


# ---------------------------------------------------------------------------
# Model Selection Engine
# ---------------------------------------------------------------------------


class ModelSelectionEngine:
    """Selects and evaluates models for agent configurations.

    Uses the existing model catalog (from ARRC config) and LiteLLM routing.
    Does not make direct provider calls - all inference goes through LiteLLM.
    """

    def __init__(
        self,
        model_catalog: Optional[dict[str, Any]] = None,
        model_router: Optional[Any] = None,
        gateway_client: Optional[Any] = None,
    ) -> None:
        self.model_catalog = model_catalog or {}
        self.model_router = model_router
        self.gateway_client = gateway_client

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def select_model(
        self,
        requirements: dict[str, Any],
        preferred_alias: Optional[str] = None,
        excluded_models: Optional[list[str]] = None,
    ) -> ModelCompatibilityResult:
        """Select the best model for given requirements.

        Returns a ModelCompatibilityResult. Callers should check is_usable()
        before using the selected model.
        """
        excluded = set(excluded_models or [])

        # Get candidate models from catalog
        candidates = self._get_candidate_models(requirements, excluded)

        if not candidates:
            # Check if any non-excluded models exist in catalog at all
            catalog = self.model_catalog or {}
            any_available = any(
                alias not in excluded and isinstance(info, dict)
                for alias, info in catalog.items()
            )
            if not any_available:
                return ModelCompatibilityResult(
                    model_alias=preferred_alias or "default",
                    status=ModelCompatibilityStatus.BLOCKED,
                    score=0.0,
                    factors=[
                        ModelCompatibilityFactor(
                            name="model_availability",
                            status=ModelCompatibilityStatus.BLOCKED,
                            detail="No compatible models available in catalog",
                            blocking=True,
                        )
                    ],
                    notes=["No models meet requirements"],
                )
            # Models exist but none meet requirements
            missing_caps: list[str] = []
            if requirements.get("supports_tools", False):
                missing_caps.append("tool_calling")
            if requirements.get("supports_structured_output", False):
                missing_caps.append("structured_output")
            return ModelCompatibilityResult(
                model_alias=preferred_alias or "default",
                status=ModelCompatibilityStatus.INCOMPATIBLE,
                score=0.0,
                missing_capabilities=missing_caps,
                factors=[
                    ModelCompatibilityFactor(
                        name="model_availability",
                        status=ModelCompatibilityStatus.INCOMPATIBLE,
                        detail="Models exist in catalog but none meet requirements",
                        blocking=True,
                    )
                ],
                notes=["Models exist but none meet requirements"],
            )

        # Score each candidate
        scored = []
        for alias, info in candidates.items():
            result = self._evaluate_model_compatibility(alias, info, requirements)
            scored.append((result.score, alias, result))

        # Sort by score descending
        scored.sort(key=lambda x: x[0], reverse=True)

        best_alias, best_score, best_result = scored[0]

        # Check if fallback is needed
        if best_result.status == ModelCompatibilityStatus.BLOCKED:
            return best_result

        return best_result

    def evaluate_compatibility(
        self,
        model_alias: str,
        requirements: dict[str, Any],
    ) -> ModelCompatibilityResult:
        """Evaluate a specific model's compatibility with requirements."""
        model_catalog = self.model_catalog or {}
        info = model_catalog.get(model_alias, {})
        return self._evaluate_model_compatibility(model_alias, info, requirements)

    def get_available_models(self) -> list[dict[str, Any]]:
        """Get all available models from the catalog."""
        catalog = self.model_catalog or {}
        models = []
        for alias, info in catalog.items():
            models.append(
                {
                    "alias": alias,
                    **(
                        info if isinstance(info, dict) else {}
                    ),
                }
            )
        return models

    def is_model_available(self, model_alias: str) -> bool:
        """Check if a model is available in the catalog."""
        catalog = self.model_catalog or {}
        return model_alias in catalog

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_candidate_models(
        self,
        requirements: dict[str, Any],
        excluded: set[str],
    ) -> dict[str, dict[str, Any]]:
        """Get models that meet basic requirements."""
        catalog = self.model_catalog or {}
        candidates = {}

        requires_tools = requirements.get("supports_tools", False)
        requires_structured = requirements.get("supports_structured_output", False)
        min_context = requirements.get("min_context_window", 0)

        for alias, info in catalog.items():
            if alias in excluded:
                continue
            if not isinstance(info, dict):
                continue

            # Check basic capabilities
            info_caps = info.get("capabilities", {})
            if requires_tools and not info_caps.get("supports_tools", False):
                continue
            if requires_structured and not info_caps.get(
                "supports_structured_output", False
            ):
                continue
            if min_context and info_caps.get("context_window", 0) < min_context:
                continue

            candidates[alias] = info

        return candidates

    def _evaluate_model_compatibility(
        self,
        model_alias: str,
        model_info: dict[str, Any],
        requirements: dict[str, Any],
    ) -> ModelCompatibilityResult:
        """Evaluate a single model's compatibility with requirements."""
        result = ModelCompatibilityResult(
            model_alias=model_alias,
            model_provider="litellm",
        )

        factors = []
        score = 1.0

        # Check tool calling support
        info_caps = model_info.get("capabilities", {})
        if requirements.get("supports_tools", False):
            if info_caps.get("supports_tools", False):
                factors.append(
                    ModelCompatibilityFactor(
                        name="tool_calling",
                        status=ModelCompatibilityStatus.COMPATIBLE,
                        detail="Model supports tool calling",
                    )
                )
            else:
                factors.append(
                    ModelCompatibilityFactor(
                        name="tool_calling",
                        status=ModelCompatibilityStatus.INCOMPATIBLE,
                        detail="Model does not support tool calling",
                        blocking=True,
                    )
                )
                result.missing_capabilities.append("tool_calling")

        # Check structured output support
        if requirements.get("supports_structured_output", False):
            if info_caps.get("supports_structured_output", False):
                factors.append(
                    ModelCompatibilityFactor(
                        name="structured_output",
                        status=ModelCompatibilityStatus.COMPATIBLE,
                        detail="Model supports structured output",
                    )
                )
            else:
                factors.append(
                    ModelCompatibilityFactor(
                        name="structured_output",
                        status=ModelCompatibilityStatus.INCOMPATIBLE,
                        detail="Model does not support structured output",
                        blocking=True,
                    )
                )
                result.missing_capabilities.append("structured_output")

        # Check context window
        min_context = requirements.get("min_context_window", 0)
        if min_context:
            model_context = info_caps.get("context_window", 0)
            if model_context >= min_context:
                factors.append(
                    ModelCompatibilityFactor(
                        name="context_window",
                        status=ModelCompatibilityStatus.COMPATIBLE,
                        detail=f"Context window {model_context} >= required {min_context}",
                    )
                )
            else:
                factors.append(
                    ModelCompatibilityFactor(
                        name="context_window",
                        status=ModelCompatibilityStatus.INCOMPATIBLE,
                        detail=f"Context window {model_context} < required {min_context}",
                        blocking=True,
                    )
                )

        # Score calculation
        blocking_factors = [f for f in factors if f.blocking]
        if blocking_factors:
            result.status = ModelCompatibilityStatus.BLOCKED
            result.score = 0.0
        elif any(
            f.status == ModelCompatibilityStatus.PARTIALLY_COMPATIBLE
            for f in factors
        ):
            result.status = ModelCompatibilityStatus.PARTIALLY_COMPATIBLE
            result.score = 0.5
        else:
            result.status = ModelCompatibilityStatus.COMPATIBLE
            result.score = 1.0

        result.factors = factors
        return result


# Default model selection engine instance
default_model_selector = ModelSelectionEngine()