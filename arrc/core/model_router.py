"""ARRC Core Model Routing Engine (M4).

Extends ModelRouter with:
- Task-category routing
- Complexity classification
- Capability matching
- Structured routing decisions (persisted to SQLite)
- Capability-aware model selection

All model requests continue to pass through LiteLLM via GatewayClient.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse
from arrc.core.logging import logger
from arrc.core.model_registry import (
    ModelAvailability,
    ModelCapability,
    ModelEntry,
    ModelRegistry,
)
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Complexity classification
# ------------------------------------------------------------------

class TaskComplexity(str):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass
class ComplexityAssessment:
    """Deterministic complexity assessment for a task."""

    level: str  # LOW, MEDIUM, HIGH, CRITICAL
    score: int  # 0-100
    factors: dict[str, int]  # factor name -> weight contribution
    reason: str


# ------------------------------------------------------------------
# Task categories
# ------------------------------------------------------------------

class TaskCategory(str):
    PLANNING = "planning"
    RESEARCH = "research"
    CODING = "coding"
    DEBUGGING = "debugging"
    VERIFICATION = "verification"
    CODE_REVIEW = "code_review"
    SUMMARIZATION = "summarization"
    COMMUNICATION = "communication"
    GENERAL_REASONING = "general_reasoning"


# ------------------------------------------------------------------
# Routing decision
# ------------------------------------------------------------------

@dataclass
class RoutingDecision:
    """A structured model routing decision."""

    routing_decision_id: str
    task_id: str | None
    agent_id: str | None
    agent_role: str
    task_category: str
    complexity: str
    selected_model_alias: str
    selected_deployment: str
    required_capabilities: list[str]
    selection_reason: str
    fallback_used: bool = False
    fallback_attempts: int = 0
    rejected_candidates: list[dict[str, str]] = field(default_factory=list)
    timestamp: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "routing_decision_id": self.routing_decision_id,
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "agent_role": self.agent_role,
            "task_category": self.task_category,
            "complexity": self.complexity,
            "selected_model_alias": self.selected_model_alias,
            "selected_deployment": self.selected_deployment,
            "required_capabilities": self.required_capabilities,
            "selection_reason": self.selection_reason,
            "fallback_used": self.fallback_used,
            "fallback_attempts": self.fallback_attempts,
            "rejected_candidates": self.rejected_candidates,
            "timestamp": self.timestamp,
        }


# ------------------------------------------------------------------
# Model routing engine
# ------------------------------------------------------------------

class ModelRoutingEngine:
    """Central model routing engine.

    Selects models based on:
    - Agent role
    - Task category
    - Task complexity
    - Required capabilities
    - Context-window requirements
    - Model availability
    - Configured fallback policies

    All routing decisions are recorded for observability.
    """

    def __init__(
        self,
        client: GatewayClient,
        registry: ModelRegistry,
        db: Database | None = None,
        role_preferences: dict[str, list[str]] | None = None,
        category_preferences: dict[str, list[str]] | None = None,
        complexity_preferences: dict[str, list[str]] | None = None,
        fallback_max_attempts: int = 3,
    ) -> None:
        self.client = client
        self.registry = registry
        self.db = db
        self.role_preferences = dict(role_preferences or {})
        self.category_preferences = dict(category_preferences or {})
        self.complexity_preferences = dict(complexity_preferences or {})
        self.fallback_max_attempts = fallback_max_attempts

        # Health tracking (per deployment)
        self._health: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Complexity assessment
    # ------------------------------------------------------------------

    def assess_complexity(
        self,
        task_description: str,
        acceptance_criteria: list[str] | None = None,
        dependencies: list[str] | None = None,
        explicit_complexity: str | None = None,
        context_size_estimate: int = 0,
        tool_usage_required: bool = False,
    ) -> ComplexityAssessment:
        """Deterministic complexity assessment.

        Factors:
        - Number of acceptance criteria
        - Dependency count
        - Explicit complexity override
        - Context size
        - Tool usage requirement
        - Task description length (bounded influence)
        """
        factors: dict[str, int] = {}
        score = 0

        # Acceptance criteria count (0-25 points)
        ac_count = len(acceptance_criteria or [])
        ac_points = min(ac_count * 5, 25)
        factors["acceptance_criteria"] = ac_points
        score += ac_points

        # Dependency count (0-20 points)
        dep_count = len(dependencies or [])
        dep_points = min(dep_count * 5, 20)
        factors["dependencies"] = dep_points
        score += dep_points

        # Context size (0-15 points)
        ctx_points = min(context_size_estimate // 500, 15)
        factors["context_size"] = ctx_points
        score += ctx_points

        # Tool usage required (0-10 points)
        tool_points = 10 if tool_usage_required else 0
        factors["tool_usage"] = tool_points
        score += tool_points

        # Description length (bounded, 0-10 points)
        desc_points = min(len(task_description) // 200, 10)
        factors["description_length"] = desc_points
        score += desc_points

        # Explicit override
        if explicit_complexity:
            level = explicit_complexity.upper()
            if level in (TaskComplexity.LOW, TaskComplexity.MEDIUM, TaskComplexity.HIGH, TaskComplexity.CRITICAL):
                score_map = {
                    TaskComplexity.LOW: 25,
                    TaskComplexity.MEDIUM: 50,
                    TaskComplexity.HIGH: 75,
                    TaskComplexity.CRITICAL: 100,
                }
                score = score_map[level]
                factors["explicit_override"] = score
                reason = f"Explicit complexity override: {level}"
            else:
                reason = f"Deterministic assessment (score={score})"
        else:
            # Map score to level
            if score >= 75:
                level = TaskComplexity.CRITICAL
            elif score >= 50:
                level = TaskComplexity.HIGH
            elif score >= 25:
                level = TaskComplexity.MEDIUM
            else:
                level = TaskComplexity.LOW
            reason = f"Deterministic assessment (score={score})"

        return ComplexityAssessment(
            level=level,
            score=score,
            factors=factors,
            reason=reason,
        )

    # ------------------------------------------------------------------
    # Candidate model selection
    # ------------------------------------------------------------------

    def _candidate_models(
        self,
        agent_role: str,
        task_category: str,
        complexity: str,
        required_capabilities: list[str],
        min_context_window: int = 0,
    ) -> tuple[list[ModelEntry], list[str]]:
        """Get eligible candidate models for routing.

        Returns (candidates, skipped_preferences) where skipped_preferences
        lists preferred aliases that were filtered out (e.g., unavailable).
        """
        candidates: list[ModelEntry] = []
        skipped_preferences: list[str] = []

        # Build priority-ordered candidate list from preferences
        preferred_aliases: list[str] = []

        # Role preferences first
        if agent_role in self.role_preferences:
            preferred_aliases.extend(self.role_preferences[agent_role])

        # Category preferences
        if task_category in self.category_preferences:
            preferred_aliases.extend(self.category_preferences[task_category])

        # Complexity preferences
        if complexity in self.complexity_preferences:
            preferred_aliases.extend(self.complexity_preferences[complexity])

        # Deduplicate while preserving order
        seen: set[str] = set()
        ordered_aliases: list[str] = []
        for alias in preferred_aliases:
            if alias not in seen:
                seen.add(alias)
                ordered_aliases.append(alias)

        # Add all available models not already in the list
        # Only when no role preferences exist for this role;
        # otherwise, restrict to preferred models for role isolation.
        has_role_prefs = agent_role in self.role_preferences
        if not has_role_prefs:
            for entry in self.registry.list_available():
                if entry.alias not in seen:
                    ordered_aliases.append(entry.alias)

        # Filter and score candidates
        scored: list[tuple[int, ModelEntry]] = []
        for alias in ordered_aliases:
            entry = self.registry.get_by_alias(alias)
            if entry is None:
                continue
            if entry.availability not in (ModelAvailability.AVAILABLE, ModelAvailability.DEGRADED):
                if alias in ordered_aliases[:5]:
                    skipped_preferences.append(alias)
                continue
            if not entry.satisfies(required_capabilities):
                if alias in ordered_aliases[:5]:
                    skipped_preferences.append(alias)
                continue
            if min_context_window > 0 and not entry.fits_context(min_context_window):
                if alias in ordered_aliases[:5]:
                    skipped_preferences.append(alias)
                continue

            # Compute priority score (higher = better)
            score = entry.priority
            # Boost for exact match on role/category/complexity preference
            if alias in ordered_aliases[:5]:
                score += 10
            scored.append((score, entry))

        # Sort by score descending
        scored.sort(key=lambda x: -x[0])
        return [entry for _, entry in scored], skipped_preferences

    # ------------------------------------------------------------------
    # Routing decision
    # ------------------------------------------------------------------

    def route(
        self,
        agent_role: str,
        task_category: str = TaskCategory.GENERAL_REASONING,
        complexity: str = TaskComplexity.MEDIUM,
        required_capabilities: list[str] | None = None,
        min_context_window: int = 0,
        task_id: str | None = None,
        agent_id: str | None = None,
        explicit_model_alias: str | None = None,
    ) -> tuple[ModelEntry, RoutingDecision]:
        """Select a model for the given requirements.

        Returns (selected_model_entry, routing_decision).
        Raises ModelError if no eligible model is available.
        """
        required_capabilities = required_capabilities or []
        rejected: list[dict[str, str]] = []

        # If explicit model requested, validate it
        if explicit_model_alias:
            entry = self.registry.get_by_alias(explicit_model_alias)
            if entry is not None:
                if entry.availability == ModelAvailability.DISABLED:
                    rejected.append({
                        "alias": explicit_model_alias,
                        "reason": "model is administratively disabled",
                    })
                elif not entry.satisfies(required_capabilities):
                    missing = entry.capabilities.missing(required_capabilities)
                    rejected.append({
                        "alias": explicit_model_alias,
                        "reason": f"missing capabilities: {', '.join(missing)}",
                    })
                elif min_context_window > 0 and not entry.fits_context(min_context_window):
                    rejected.append({
                        "alias": explicit_model_alias,
                        "reason": "context window too small",
                    })
                else:
                    # Explicit model is eligible
                    decision = self._record_decision(
                        task_id=task_id,
                        agent_id=agent_id,
                        agent_role=agent_role,
                        task_category=task_category,
                        complexity=complexity,
                        selected_model=entry,
                        required_capabilities=required_capabilities,
                        selection_reason=f"Explicit model requested: {explicit_model_alias}",
                        fallback_used=False,
                        fallback_attempts=0,
                        rejected_candidates=rejected,
                    )
                    return entry, decision
            else:
                rejected.append({
                    "alias": explicit_model_alias,
                    "reason": "model not found in registry",
                })

        # Get candidate models
        candidates, skipped_preferences = self._candidate_models(
            agent_role=agent_role,
            task_category=task_category,
            complexity=complexity,
            required_capabilities=required_capabilities,
            min_context_window=min_context_window,
        )

        if not candidates:
            decision = self._record_decision(
                task_id=task_id,
                agent_id=agent_id,
                agent_role=agent_role,
                task_category=task_category,
                complexity=complexity,
                selected_model=None,
                required_capabilities=required_capabilities,
                selection_reason="No eligible model available",
                fallback_used=bool(skipped_preferences),
                fallback_attempts=0,
                rejected_candidates=rejected,
            )
            return None, decision

        # Select the best candidate
        selected = candidates[0]

        # Determine if this is a fallback (top preference was skipped)
        fallback_used = bool(skipped_preferences)
        fallback_attempts = 0

        # Try the selected model; if it fails, try fallbacks
        last_error: Exception | None = None

        models_to_try = [selected] + candidates[1:self.fallback_max_attempts]

        for idx, model_entry in enumerate(models_to_try):
            if idx > 0:
                fallback_used = True
                fallback_attempts = idx

            # Check health
            if not self._is_healthy(model_entry.deployment_id):
                rejected.append({
                    "alias": model_entry.alias,
                    "reason": "deployment unhealthy",
                })
                continue

            try:
                # We don't actually call the model here — we just select it.
                # The actual call happens in GatewayClient via the caller.
                # Record the decision and return.
                decision = self._record_decision(
                    task_id=task_id,
                    agent_id=agent_id,
                    agent_role=agent_role,
                    task_category=task_category,
                    complexity=complexity,
                    selected_model=model_entry,
                    required_capabilities=required_capabilities,
                    selection_reason=(
                        f"Selected {model_entry.alias} (deployment={model_entry.deployment_id}) "
                        f"for role={agent_role}, category={task_category}, "
                        f"complexity={complexity}"
                    ),
                    fallback_used=fallback_used,
                    fallback_attempts=fallback_attempts,
                    rejected_candidates=rejected,
                )
                self._record_health(model_entry.deployment_id, success=True)
                return model_entry, decision

            except Exception as exc:
                last_error = exc
                self._record_health(model_entry.deployment_id, success=False)
                rejected.append({
                    "alias": model_entry.alias,
                    "reason": str(exc),
                })
                continue

        # All candidates failed
        decision = self._record_decision(
            task_id=task_id,
            agent_id=agent_id,
            agent_role=agent_role,
            task_category=task_category,
            complexity=complexity,
            selected_model=None,
            required_capabilities=required_capabilities,
            selection_reason="All candidate models failed",
            fallback_used=fallback_used,
            fallback_attempts=fallback_attempts,
            rejected_candidates=rejected,
        )
        raise ModelError(
            code="all_models_failed",
            message=f"All {len(models_to_try)} candidate models failed: {last_error}",
            retryable=False,
        )

    def _record_decision(
        self,
        task_id: str | None,
        agent_id: str | None,
        agent_role: str,
        task_category: str,
        complexity: str,
        selected_model: ModelEntry | None,
        required_capabilities: list[str],
        selection_reason: str,
        fallback_used: bool,
        fallback_attempts: int,
        rejected_candidates: list[dict[str, str]],
    ) -> RoutingDecision:
        """Record a routing decision and persist to SQLite."""
        import uuid

        decision = RoutingDecision(
            routing_decision_id=f"route-{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            agent_id=agent_id,
            agent_role=agent_role,
            task_category=task_category,
            complexity=complexity,
            selected_model_alias=selected_model.alias if selected_model else "none",
            selected_deployment=selected_model.deployment_id if selected_model else "none",
            required_capabilities=required_capabilities,
            selection_reason=selection_reason,
            fallback_used=fallback_used,
            fallback_attempts=fallback_attempts,
            rejected_candidates=rejected_candidates,
        )

        # Persist to SQLite
        if self.db is not None:
            import json as _json

            self.db.execute(
                """INSERT INTO routing_decisions
                   (routing_decision_id, task_id, agent_id, agent_role, task_category,
                    complexity, selected_model_alias, selected_deployment,
                    required_capabilities, selection_reason, fallback_used,
                    fallback_attempts, rejected_candidates, timestamp)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    decision.routing_decision_id,
                    decision.task_id,
                    decision.agent_id,
                    decision.agent_role,
                    decision.task_category,
                    decision.complexity,
                    decision.selected_model_alias,
                    decision.selected_deployment,
                    _json.dumps(decision.required_capabilities),
                    decision.selection_reason,
                    int(decision.fallback_used),
                    decision.fallback_attempts,
                    _json.dumps(decision.rejected_candidates),
                    decision.timestamp,
                ),
            )
            self.db.commit()

        logger.info(
            "Routing decision recorded",
            extra={
                "component": "model_routing_engine",
                "routing_decision_id": decision.routing_decision_id,
                "agent_role": decision.agent_role,
                "selected_model": decision.selected_model_alias,
                "fallback_used": decision.fallback_used,
            },
        )

        return decision

    # ------------------------------------------------------------------
    # Health tracking
    # ------------------------------------------------------------------

    def _is_healthy(self, deployment_id: str) -> bool:
        """Check if a deployment is healthy."""
        h = self._health.get(deployment_id)
        if h is None:
            return True  # Unknown = assume healthy
        return h.get("healthy", True)

    def _record_health(self, deployment_id: str, success: bool) -> None:
        """Record health for a deployment."""
        if deployment_id not in self._health:
            self._health[deployment_id] = {
                "healthy": True,
                "consecutive_failures": 0,
                "last_checked": 0.0,
            }
        h = self._health[deployment_id]
        import time as _time

        if success:
            h["healthy"] = True
            h["consecutive_failures"] = 0
        else:
            h["consecutive_failures"] += 1
            if h["consecutive_failures"] >= 3:
                h["healthy"] = False
        h["last_checked"] = _time.time()

    def get_health_status(self) -> dict[str, Any]:
        """Return health status for all tracked deployments."""
        return dict(self._health)

    def get_routing_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent routing decisions from SQLite."""
        if self.db is None:
            return []
        rows = self.db.fetchall(
            """SELECT * FROM routing_decisions ORDER BY timestamp DESC LIMIT ?""",
            (limit,),
        )
        import json as _json

        return [
            {
                "routing_decision_id": row["routing_decision_id"],
                "task_id": row["task_id"],
                "agent_id": row["agent_id"],
                "agent_role": row["agent_role"],
                "task_category": row["task_category"],
                "complexity": row["complexity"],
                "selected_model_alias": row["selected_model_alias"],
                "selected_deployment": row["selected_deployment"],
                "required_capabilities": _json.loads(row["required_capabilities"] or "[]"),
                "selection_reason": row["selection_reason"],
                "fallback_used": bool(row["fallback_used"]),
                "fallback_attempts": row["fallback_attempts"],
                "rejected_candidates": _json.loads(row["rejected_candidates"] or "[]"),
                "timestamp": row["timestamp"],
            }
            for row in rows
        ]


# ------------------------------------------------------------------
# Extended ModelRouter (backward compatible)
# ------------------------------------------------------------------

class ModelRouter:
    """Extended ModelRouter with M4 routing engine integration.

    Provides capability-aware, task-category, and complexity-aware
    routing while remaining backward compatible with existing code.
    """

    def __init__(
        self,
        client: GatewayClient,
        role_model_map: dict[str, str],
        fallback_map: dict[str, list[str]] | None = None,
        registry: ModelRegistry | None = None,
        db: Database | None = None,
        role_preferences: dict[str, list[str]] | None = None,
        category_preferences: dict[str, list[str]] | None = None,
        complexity_preferences: dict[str, list[str]] | None = None,
        fallback_max_attempts: int = 3,
    ) -> None:
        # Build role_model_map from registry if not provided
        if registry is not None:
            # Use registry aliases as defaults
            for entry in registry.list_available():
                if entry.alias not in role_model_map:
                    role_model_map[entry.alias.split("/")[-1].replace("-", "_")] = entry.alias
        self.client = client
        self.role_model_map = dict(role_model_map)
        self.fallback_map = dict(fallback_map or {})
        self._health: dict[str, Any] = {}
        self.role_preferences = dict(role_preferences or {})
        self.category_preferences = dict(category_preferences or {})
        self.complexity_preferences = dict(complexity_preferences or {})
        self.routing_engine = ModelRoutingEngine(
            client=client,
            registry=registry or ModelRegistry(db=db),
            db=db,
            role_preferences=role_preferences,
            category_preferences=category_preferences,
            complexity_preferences=complexity_preferences,
            fallback_max_attempts=fallback_max_attempts,
        )
        self.registry = self.routing_engine.registry

    def get_model_for_role(self, role: str) -> str:
        """Return the primary model alias for a role (backward compatible)."""
        return self.role_model_map.get(role, "nim/nemotron-3.5-super-vl-120b-a12b")

    def get_fallbacks(self, role: str) -> list[str]:
        """Return fallback model aliases for a role, in order (backward compatible)."""
        return list(self.fallback_map.get(role, []))

    def is_healthy(self, model: str) -> bool:
        """Check if a model deployment is healthy (backward compatible)."""
        return self.routing_engine._is_healthy(model)

    def get_health_status(self) -> dict[str, Any]:
        """Return health status for all tracked deployments (backward compatible)."""
        return self.routing_engine.get_health_status()

    def route_model(
        self,
        agent_role: str,
        task_category: str = TaskCategory.GENERAL_REASONING,
        complexity: str = TaskComplexity.MEDIUM,
        required_capabilities: list[str] | None = None,
        min_context_window: int = 0,
        task_id: str | None = None,
        agent_id: str | None = None,
    ) -> tuple[ModelEntry, RoutingDecision]:
        """Route a model selection using the M4 routing engine."""
        return self.routing_engine.route(
            agent_role=agent_role,
            task_category=task_category,
            complexity=complexity,
            required_capabilities=required_capabilities,
            min_context_window=min_context_window,
            task_id=task_id,
            agent_id=agent_id,
        )

    async def chat_completion_with_role(
        self,
        role: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        correlation_id: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        task_category: str = TaskCategory.GENERAL_REASONING,
        complexity: str = TaskComplexity.MEDIUM,
        required_capabilities: list[str] | None = None,
        min_context_window: int = 0,
        task_id: str | None = None,
        agent_id: str | None = None,
        owner_id: str | None = None,
    ) -> ModelResponse:
        """Send a chat completion using M4 routing.

        Selects the model via the routing engine, then calls the client.
        Falls back through the routing engine's candidate list on failure.
        Falls back to role_model_map when no registry is configured.
        """
        # Try routing engine first (if registry has models)
        entry = None
        try:
            entry, _decision = self.routing_engine.route(
                agent_role=role,
                task_category=task_category,
                complexity=complexity,
                required_capabilities=required_capabilities,
                min_context_window=min_context_window,
                task_id=task_id,
                agent_id=agent_id,
            )
        except ModelError:
            entry = None

        # Fall back to role_model_map (backward compatible)
        if entry is None:
            model_alias = self.role_model_map.get(role, "nim/nemotron-3.5-super-vl-120b-a12b")
        else:
            model_alias = entry.alias

        # Select primary model
        if entry is None:
            primary_alias = self.role_model_map.get(role, "nim/nemotron-3.5-super-vl-120b-a12b")
        else:
            primary_alias = entry.alias

        # Build candidate list: primary first, then fallbacks
        candidates = [primary_alias]
        for fb in self.fallback_map.get(role, []):
            if fb not in candidates:
                candidates.append(fb)

        last_error = None
        for i, model_alias in enumerate(candidates):
            try:
                response = await self.client.chat_completion(
                    model_alias=model_alias,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    role=role,
                    correlation_id=correlation_id,
                    tools=tools,
                    tool_choice=tool_choice,
                    owner_id=owner_id,
                    task_id=task_id,
                )
                if entry is not None and i == 0:
                    self.routing_engine._record_health(entry.deployment_id, success=True)
                elif i > 0:
                    fb_entry = self.routing_engine.registry.get_by_alias(model_alias)
                    if fb_entry is not None:
                        self.routing_engine._record_health(fb_entry.deployment_id, success=True)
                return response
            except ModelError as exc:
                last_error = exc
                if entry is not None and i == 0:
                    self.routing_engine._record_health(entry.deployment_id, success=False)
                continue
            except Exception as exc:
                last_error = exc
                if entry is not None and i == 0:
                    self.routing_engine._record_health(entry.deployment_id, success=False)
                continue

        raise ModelError(
            code="unknown",
            message="All models failed",
            retryable=last_error.retryable if last_error else False,
        ) from last_error


# Backward-compatible alias
ExtendedModelRouter = ModelRouter
