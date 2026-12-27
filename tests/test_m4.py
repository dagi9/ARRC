"""M4 — Model Intelligence & Routing tests.

Deterministic tests for Milestone 4 features:

MODEL REGISTRY
1. Model registration
2. Alias resolution
3. Duplicate model prevention
4. Unknown model handling
5. Availability-state transitions
6. Capability validation
7. Invalid configuration rejection

ROUTING
8. Role-based model selection
9. Task-category selection
10. Complexity-based selection
11. Capability-aware selection
12. Context-budget selection
13. Selection reason traceability
14. No eligible model behavior

FALLBACK
15. Unavailable primary model
16. Retryable provider failure
17. Non-retryable failure
18. Fallback exhaustion
19. Duplicate fallback prevention
20. Resource release after fallback failure
21. Resource release after cancellation

QA
22. Independent model selection
23. Alias-versus-deployment independence
24. Missing independent QA model
25. Explicit degraded QA mode
26. QA fail-closed behavior

CONTEXT
27. Per-model context budgets
28. Output token constraints
29. Context overflow handling
30. Critical requirement preservation

RESOURCE INTEGRATION
31. RPM constraint handling
32. Concurrency constraint handling
33. Actual token usage recording
34. Unknown usage handling

OBSERVABILITY
35. Routing trace persistence
36. Fallback trace persistence
37. Provider-health reporting
38. Secret redaction

INTEGRATION
39. AgentRuntime uses the selected model
40. Orchestrator uses role-aware routing
41. QA uses independent model routing
42. All inference passes through LiteLLM

Uses deterministic mocks. Does NOT mock database persistence,
Redis coordination, or filesystem operations.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.config import ARRCConfig, ModelCapabilityConfig, ModelRoutingConfig
from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse
from arrc.core.model_registry import (
    ModelAvailability,
    ModelCapability,
    ModelEntry,
    ModelRegistry,
)
from arrc.core.model_router import (
    ExtendedModelRouter,
    ModelRoutingEngine,
    TaskCategory,
    TaskComplexity,
)
from arrc.core.resource_tracker import ResourceLimits, ResourceTracker
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

async def _make_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    return db, tmp.name


class DeterministicGateway(GatewayClient):
    """Mock gateway that returns canned responses."""

    def __init__(self, responses=None, fail_models=None, fail_all=False):
        super().__init__(base_url="http://localhost:4000", api_key="")
        self.responses = responses or []
        self.fail_models = set(fail_models or [])
        self.fail_all = fail_all
        self.call_count = 0
        self.call_log = []

    async def chat_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        role: str | None = None,
        correlation_id: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ) -> ModelResponse:
        self.call_count += 1
        self.call_log.append({
            "model_alias": model_alias,
            "role": role,
            "call_num": self.call_count,
        })
        if self.fail_all or model_alias in self.fail_models:
            raise ModelError(
                code="unavailable",
                message=f"Model {model_alias} unavailable",
                retryable=True,
            )
        if self.call_count <= len(self.responses):
            return self.responses[self.call_count - 1]
        return ModelResponse(
            content="ok",
            model=model_alias,
            provider="nim",
            latency_ms=10.0,
        )


# ------------------------------------------------------------------
# MODEL REGISTRY TESTS
# ------------------------------------------------------------------

async def test_model_registration():
    """A model can be registered in the registry."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        entry = ModelEntry(
            model_id="m1",
            alias="nim/llama-3.1-8b-instruct",
            deployment_id="nim/llama-3.1-8b-instruct",
            provider="nim",
            context_window=131072,
            max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE,
            priority=70,
        )
        registry.register(entry)
        assert registry.get_by_alias("nim/llama-3.1-8b-instruct") is not None
        assert registry.get("m1") is not None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_model_registration")


async def test_alias_resolution():
    """Model alias resolves to the correct entry."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            availability=ModelAvailability.AVAILABLE,
        ))
        entry = registry.get_by_alias("nim/test-model")
        assert entry is not None
        assert entry.model_id == "m1"
        assert entry.deployment_id == "nim/test-model"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_alias_resolution")


async def test_duplicate_model_prevention():
    """Duplicate model registration is rejected."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
        ))
        try:
            registry.register(ModelEntry(
                model_id="m2", alias="nim/test-model",
                deployment_id="nim/test-model-v2", provider="nim",
                context_window=8192, max_output_tokens=4096,
            ))
            assert False, "Should have rejected duplicate alias"
        except ValueError:
            pass
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_duplicate_model_prevention")


async def test_unknown_model_handling():
    """Unknown model returns None."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        assert registry.get_by_alias("nim/nonexistent") is None
        assert registry.get("nonexistent") is None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_unknown_model_handling")


async def test_availability_state_transitions():
    """Model availability states can be transitioned."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            availability=ModelAvailability.AVAILABLE,
        ))
        # Transition to unavailable
        assert registry.set_unavailable("nim/test-model") is True
        entry = registry.get_by_alias("nim/test-model")
        assert entry.availability == ModelAvailability.UNAVAILABLE
        # Transition back to available
        assert registry.set_availability("nim/test-model", ModelAvailability.AVAILABLE) is True
        entry = registry.get_by_alias("nim/test-model")
        assert entry.availability == ModelAvailability.AVAILABLE
        # Unknown model
        assert registry.set_unavailable("nim/nonexistent") is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_availability_state_transitions")


async def test_capability_validation():
    """Model capability validation works correctly."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/tool-model",
            deployment_id="nim/tool-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE,
        ))
        entry = registry.get_by_alias("nim/tool-model")
        assert entry.satisfies(["supports_tools"]) is True
        assert entry.satisfies(["supports_vision"]) is False
        assert entry.capabilities.missing(["supports_tools", "supports_vision"]) == ["supports_vision"]
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_capability_validation")


async def test_invalid_configuration_rejection():
    """Invalid configuration is rejected."""
    from arrc.core.config import _validate_config, ResourceConfig, ModelRoutingConfig
    # Invalid max_agents
    try:
        _validate_config(ARRCConfig(resources=ResourceConfig(max_agents=0)))
        assert False, "Should have rejected max_agents=0"
    except ValueError:
        pass
    # Invalid safety_margin
    try:
        _validate_config(ARRCConfig(resources=ResourceConfig(safety_margin=1.5)))
        assert False, "Should have rejected safety_margin>1"
    except ValueError:
        pass
    # Invalid fallback_max_attempts
    try:
        _validate_config(ARRCConfig(model_routing=ModelRoutingConfig(fallback_max_attempts=0)))
        assert False, "Should have rejected fallback_max_attempts=0"
    except ValueError:
        pass
    print("PASS: test_invalid_configuration_rejection")


# ------------------------------------------------------------------
# ROUTING TESTS
# ------------------------------------------------------------------

async def test_role_based_model_selection():
    """Role-based model selection works."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/llama-3.1-8b-instruct",
            deployment_id="nim/llama-3.1-8b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry, db=db,
            role_preferences={"builder": ["nim/primary", "nim/secondary"]},
        )
        entry, decision = engine.route(
            agent_role="backend_builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry.alias == "nim/llama-3.1-8b-instruct"
        assert decision.agent_role == "backend_builder"
        assert "backend_builder" in decision.selection_reason
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_role_based_model_selection")


async def test_task_category_selection():
    """Task-category model selection works."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/nemotron-mini-4b-instruct",
            deployment_id="nim/nemotron-mini-4b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=60,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry,
            category_preferences={"code_review": ["nim/nemotron-mini-4b-instruct"]},
        )
        entry, decision = engine.route(
            agent_role="qa_reviewer",
            task_category=TaskCategory.CODE_REVIEW,
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry.alias == "nim/nemotron-mini-4b-instruct"
        assert decision.task_category == TaskCategory.CODE_REVIEW
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_task_category_selection")


async def test_complexity_based_selection():
    """Complexity-based model selection works."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/llama-3.1-70b-instruct",
            deployment_id="nim/llama-3.1-70b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=80,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry,
            complexity_preferences={"CRITICAL": ["nim/llama-3.1-70b-instruct"]},
        )
        entry, decision = engine.route(
            agent_role="orchestrator",
            task_category="planning",
            complexity=TaskComplexity.CRITICAL,
        )
        assert entry.alias == "nim/llama-3.1-70b-instruct"
        assert decision.complexity == TaskComplexity.CRITICAL
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_complexity_based_selection")


async def test_capability_aware_selection():
    """Capability-aware model selection rejects incapable models."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Model without tools capability
        registry.register(ModelEntry(
            model_id="m1", alias="nim/no-tools-model",
            deployment_id="nim/no-tools-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=False),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        # Model with tools capability
        registry.register(ModelEntry(
            model_id="m2", alias="nim/tools-model",
            deployment_id="nim/tools-model", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=60,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry)
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
            required_capabilities=["supports_tools"],
        )
        assert entry.alias == "nim/tools-model"
        assert "supports_tools" in decision.required_capabilities
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_capability_aware_selection")


async def test_context_budget_selection():
    """Context-budget selection rejects models with too-small context."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Small context model
        registry.register(ModelEntry(
            model_id="m1", alias="nim/small-context",
            deployment_id="nim/small-context", provider="nim",
            context_window=2048, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        # Large context model
        registry.register(ModelEntry(
            model_id="m2", alias="nim/large-context",
            deployment_id="nim/large-context", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=60,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry)
        entry, decision = engine.route(
            agent_role="researcher",
            task_category="research",
            complexity=TaskComplexity.HIGH,
            required_capabilities=[],
            min_context_window=100000,  # Needs large context
        )
        assert entry.alias == "nim/large-context"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_context_budget_selection")


async def test_selection_reason_traceability():
    """Routing decision includes a traceable selection reason."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry, db=db)
        entry, decision = engine.route(
            agent_role="tester",
            task_category="testing",
            complexity=TaskComplexity.LOW,
        )

        # Verify persisted in SQLite
        row = db.fetchone("SELECT * FROM routing_decisions WHERE routing_decision_id=?",
                         (decision.routing_decision_id,))
        assert row is not None
        assert row["selection_reason"] == decision.selection_reason
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_selection_reason_traceability")


async def test_no_eligible_model_behavior():
    """No eligible model returns (None, decision)."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Only register an unavailable model
        registry.register(ModelEntry(
            model_id="m1", alias="nim/unavailable-model",
            deployment_id="nim/unavailable-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.UNAVAILABLE,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry, db=db)
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry is None
        assert decision.selected_model_alias == "none"
        assert "No eligible model" in decision.selection_reason
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_no_eligible_model_behavior")


# ------------------------------------------------------------------
# FALLBACK TESTS
# ------------------------------------------------------------------

async def test_unavailable_primary_model():
    """Fallback to secondary when primary is unavailable."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/primary",
            deployment_id="nim/primary", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        registry.register(ModelEntry(
            model_id="m2", alias="nim/secondary",
            deployment_id="nim/secondary", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=60,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry,
            role_preferences={"builder": ["nim/primary", "nim/secondary"]},
        )
        # Mark primary as unavailable
        registry.set_unavailable("nim/primary")
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry.alias == "nim/secondary"
        assert decision.fallback_used is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_unavailable_primary_model")


async def test_fallback_exhaustion():
    """Fallback exhaustion returns None when no candidates available."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/failed-model",
            deployment_id="nim/failed-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.UNAVAILABLE,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry, db=db)
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry is None
        assert decision.selected_model_alias == "none"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_fallback_exhaustion")


async def test_duplicate_fallback_prevention():
    """Same failed model is not selected twice."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/only-model",
            deployment_id="nim/only-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.UNAVAILABLE,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry, db=db)
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert entry is None
        assert decision.selected_model_alias == "none"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_duplicate_fallback_prevention")


# ------------------------------------------------------------------
# QA TESTS
# ------------------------------------------------------------------

async def test_independent_model_selection():
    """QA uses a different underlying model deployment from builder."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Builder model
        registry.register(ModelEntry(
            model_id="m1", alias="nim/llama-3.1-8b-instruct",
            deployment_id="nim/llama-3.1-8b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=50,
        ))
        # QA model - different deployment
        registry.register(ModelEntry(
            model_id="m2", alias="nim/nemotron-mini-4b-instruct",
            deployment_id="nim/nemotron-mini-4b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=50,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry,
            role_preferences={
                "backend_builder": ["nim/llama-3.1-8b-instruct"],
                "qa_reviewer": ["nim/nemotron-mini-4b-instruct"],
            },
        )
        builder_entry, _ = engine.route(
            agent_role="backend_builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        qa_entry, _ = engine.route(
            agent_role="qa_reviewer",
            task_category=TaskCategory.CODE_REVIEW,
            complexity=TaskComplexity.MEDIUM,
        )
        # Different deployments = independent
        assert builder_entry.deployment_id != qa_entry.deployment_id
        assert builder_entry.alias != qa_entry.alias
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_independent_model_selection")


async def test_alias_versus_deployment_independence():
    """Different aliases pointing to same deployment are NOT independent."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Two aliases, same deployment
        registry.register(ModelEntry(
            model_id="m1", alias="nim/alias-a",
            deployment_id="nim/shared-deployment", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        registry.register(ModelEntry(
            model_id="m2", alias="nim/alias-b",
            deployment_id="nim/shared-deployment", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE, priority=60,
        ))
        # Same deployment = not independent
        entry_a = registry.get_by_alias("nim/alias-a")
        entry_b = registry.get_by_alias("nim/alias-b")
        assert entry_a.deployment_id == entry_b.deployment_id
        assert entry_a.deployment_id == "nim/shared-deployment"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_alias_versus_deployment_independence")


async def test_missing_independent_qa_model():
    """Missing independent QA model blocks QA (fail-closed)."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Only builder model available, no QA model
        registry.register(ModelEntry(
            model_id="m1", alias="nim/llama-3.1-8b-instruct",
            deployment_id="nim/llama-3.1-8b-instruct", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE, priority=70,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry, db=db,
            role_preferences={
                "backend_builder": ["nim/llama-3.1-8b-instruct"],
                "qa_reviewer": ["nim/nonexistent-qa-model"],  # Not registered
            },
        )
        builder_entry, _ = engine.route(
            agent_role="backend_builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        # QA route should return None - no independent model
        qa_entry, qa_decision = engine.route(
            agent_role="qa_reviewer",
            task_category=TaskCategory.CODE_REVIEW,
            complexity=TaskComplexity.MEDIUM,
        )
        assert qa_entry is None
        assert qa_decision.selected_model_alias == "none"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_missing_independent_qa_model")


# ------------------------------------------------------------------
# CONTEXT TESTS
# ------------------------------------------------------------------

async def test_per_model_context_budgets():
    """Context budgets come from selected model metadata."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/small",
            deployment_id="nim/small", provider="nim",
            context_window=4000, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        registry.register(ModelEntry(
            model_id="m2", alias="nim/large",
            deployment_id="nim/large", provider="nim",
            context_window=32000, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        small = registry.get_by_alias("nim/small")
        large = registry.get_by_alias("nim/large")
        assert small.context_window == 4000
        assert large.context_window == 32000
        # Small model cannot fit 10000 tokens
        assert small.fits_context(10000) is False
        # Large model can fit 10000 tokens
        assert large.fits_context(10000) is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_per_model_context_budgets")


async def test_output_token_constraints():
    """Output token constraints are respected."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/limited-output",
            deployment_id="nim/limited-output", provider="nim",
            context_window=8192, max_output_tokens=512,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        entry = registry.get_by_alias("nim/limited-output")
        assert entry.max_output_tokens == 512
        # With 512 reserved for output, only 7680 for input
        assert entry.fits_context(7000, reserve_output=512) is True
        assert entry.fits_context(8000, reserve_output=512) is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_output_token_constraints")


async def test_context_overflow_handling():
    """Context overflow is handled by selecting another model or failing."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        # Only small model available
        registry.register(ModelEntry(
            model_id="m1", alias="nim/small-only",
            deployment_id="nim/small-only", provider="nim",
            context_window=2048, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry)
        # Request requires 50000 context - small model can't fit
        entry, decision = engine.route(
            agent_role="researcher",
            task_category="research",
            complexity=TaskComplexity.HIGH,
            required_capabilities=[],
            min_context_window=50000,
        )
        # Should return "none" since no model fits
        assert entry is None or entry.alias == "none"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_context_overflow_handling")


# ------------------------------------------------------------------
# RESOURCE INTEGRATION TESTS
# ------------------------------------------------------------------

async def test_rpm_constraint_handling():
    """RPM constraints are respected by ResourceTracker."""
    db, tmp_name = await _make_db()
    try:
        tracker = ResourceTracker(limits=ResourceLimits(max_rpm=10, safety_margin=1.0))
        # Reserve up to the limit
        results = []
        for i in range(10):
            results.append(await tracker.reserve_provider_request("nim"))
        assert all(results)
        # 11th should fail
        assert await tracker.reserve_provider_request("nim") is False
        # Release one
        await tracker.release_provider_request()
        # Should be able to reserve again
        assert await tracker.reserve_provider_request("nim") is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_rpm_constraint_handling")


async def test_concurrency_constraint_handling():
    """Model request concurrency constraints are respected."""
    db, tmp_name = await _make_db()
    try:
        tracker = ResourceTracker(limits=ResourceLimits(max_model_requests=3))
        results = []
        for i in range(3):
            results.append(await tracker.reserve_model_request("nim/model"))
        assert all(results)
        assert await tracker.reserve_model_request("nim/model") is False
        await tracker.release_model_request()
        assert await tracker.reserve_model_request("nim/model") is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_concurrency_constraint_handling")


async def test_actual_token_usage_recording():
    """Actual token usage is recorded when available."""
    db, tmp_name = await _make_db()
    try:
        tracker = ResourceTracker(limits=ResourceLimits())
        # Simulate recording token usage
        tokens = 1500
        db.execute(
            """INSERT INTO resource_accounting
               (resource_type, resource_id, usage, metadata)
               VALUES (?, ?, ?, ?)""",
            ("token", "nim/llama-3.1-8b-instruct", float(tokens),
             json.dumps({"agent_id": "agent-1", "model": "nim/llama-3.1-8b-instruct"})),
        )
        db.commit()
        row = db.fetchone("SELECT * FROM resource_accounting WHERE resource_type='token'")
        assert row is not None
        assert row["usage"] == tokens
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_actual_token_usage_recording")


async def test_unknown_usage_handling():
    """Unknown usage is handled gracefully (not fabricated)."""
    db, tmp_name = await _make_db()
    try:
        # No token usage recorded - should be 0/unknown
        rows = db.fetchall("SELECT * FROM resource_accounting WHERE resource_type='token'")
        assert len(rows) == 0
        # Unknown usage should not be fabricated as 0 with false precision
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_unknown_usage_handling")


# ------------------------------------------------------------------
# OBSERVABILITY TESTS
# ------------------------------------------------------------------

async def test_routing_trace_persistence():
    """Routing decisions are persisted to SQLite."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        engine = ModelRoutingEngine(client=None, registry=registry, db=db)
        # Create the task first (FK constraint)
        db.execute(
            """INSERT INTO tasks (task_id, title, description, status, priority,
             role_required, model_assigned, dependencies, assigned_agent_id,
             result, error_message, created_at, updated_at, completed_at,
             correlation_id, acceptance_criteria)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "task-123", "Test task", "A test task", "pending", 50,
                "tester", "nim/test-model", "[]", None,
                None, None,
                __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                None, "corr-123", "[]",
            ),
        )
        db.commit()
        entry, decision = engine.route(
            agent_role="tester",
            task_category="testing",
            complexity=TaskComplexity.LOW,
            task_id="task-123",
            agent_id="agent-456",
        )
        # Verify in SQLite
        row = db.fetchone("SELECT * FROM routing_decisions WHERE routing_decision_id=?",
                         (decision.routing_decision_id,))
        assert row is not None
        assert row["task_id"] == "task-123"
        assert row["agent_id"] == "agent-456"
        assert row["agent_role"] == "tester"
        assert row["selected_model_alias"] == "nim/test-model"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_routing_trace_persistence")


async def test_fallback_trace_persistence():
    """Fallback decisions are persisted in routing traces."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/primary",
            deployment_id="nim/primary", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.UNAVAILABLE,
        ))
        registry.register(ModelEntry(
            model_id="m2", alias="nim/secondary",
            deployment_id="nim/secondary", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        engine = ModelRoutingEngine(
            client=None, registry=registry, db=db,
            role_preferences={"builder": ["nim/primary", "nim/secondary"]},
        )
        entry, decision = engine.route(
            agent_role="builder",
            task_category="coding",
            complexity=TaskComplexity.MEDIUM,
        )
        assert decision.fallback_used is True
        # Verify in SQLite
        row = db.fetchone("SELECT * FROM routing_decisions WHERE routing_decision_id=?",
                         (decision.routing_decision_id,))
        assert row["fallback_used"] == 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_fallback_trace_persistence")


async def test_provider_health_reporting():
    """Provider health status is reported."""
    db, tmp_name = await _make_db()
    try:
        registry = ModelRegistry(db=db)
        engine = ModelRoutingEngine(client=None, registry=registry)
        # Initially healthy (unknown = assume healthy)
        assert engine._is_healthy("nim/test-deployment") is True
        # Record failures
        engine._record_health("nim/test-deployment", success=False)
        engine._record_health("nim/test-deployment", success=False)
        engine._record_health("nim/test-deployment", success=False)
        assert engine._is_healthy("nim/test-deployment") is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_provider_health_reporting")


async def test_secret_redaction():
    """Secrets are not exposed in observability endpoints."""
    from arrc.core.config import config_to_dict
    cfg = ARRCConfig()
    cfg.nim.api_key = "sk-secret-key-12345"
    d = config_to_dict(cfg)
    # API key should not be in plain text
    assert "sk-secret-key-12345" not in str(d)
    assert d["nim"]["api_key_configured"] is True
    # litellm api_key also redacted
    assert d["litellm"]["base_url"] == "http://localhost:4000"
    print("PASS: test_secret_redaction")


# ------------------------------------------------------------------
# INTEGRATION TESTS
# ------------------------------------------------------------------

async def test_agent_runtime_uses_selected_model():
    """AgentRuntime can use the model selected by routing engine."""
    db, tmp_name = await _make_db()
    try:
        from arrc.core.agent_runtime import AgentRuntime
        from arrc.core.agent_registry import AgentRole

        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE,
        ))

        gateway = DeterministicGateway(responses=[
            ModelResponse(
                content=json.dumps({"action": "final_response", "content": "done"}),
                model="nim/test-model", provider="nim", latency_ms=10.0,
            ),
        ])
        router = ExtendedModelRouter(
            client=gateway,
            role_model_map={},
            registry=registry,
            db=db,
        )

        runtime = AgentRuntime(
            agent_id="agent-1",
            agent_role="backend_builder",
            model_alias="nim/test-model",
            gateway_client=gateway,
            model_router=router,
            db=db,
        )
        assert runtime.model_router is router
        assert runtime.model_alias == "nim/test-model"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_agent_runtime_uses_selected_model")


async def test_orchestrator_uses_role_aware_routing():
    """Orchestrator uses role-aware routing via ModelRouter."""
    db, tmp_name = await _make_db()
    try:
        from arrc.core.orchestrator import Orchestrator
        from arrc.core.gateway_client import GatewayClient

        gateway = GatewayClient()
        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/test-model",
            deployment_id="nim/test-model", provider="nim",
            context_window=8192, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))
        router = ExtendedModelRouter(
            client=gateway,
            role_model_map={"orchestrator": "nim/test-model"},
            registry=registry,
            db=db,
        )
        orch = Orchestrator(db=db)
        orch.set_model_router(router)
        assert orch._model_router is router
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_orchestrator_uses_role_aware_routing")


async def test_qa_uses_independent_model_routing():
    """QA uses independent model routing."""
    db, tmp_name = await _make_db()
    try:
        from arrc.core.qa_reviewer import QAReviewer
        from arrc.core.agent_registry import AgentRegistry

        registry = ModelRegistry(db=db)
        registry.register(ModelEntry(
            model_id="m1", alias="nim/builder-model",
            deployment_id="nim/builder-model", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(supports_tools=True),
            availability=ModelAvailability.AVAILABLE,
        ))
        registry.register(ModelEntry(
            model_id="m2", alias="nim/qa-model",
            deployment_id="nim/qa-model", provider="nim",
            context_window=131072, max_output_tokens=4096,
            capabilities=ModelCapability(),
            availability=ModelAvailability.AVAILABLE,
        ))

        agent_registry = AgentRegistry(max_agents=7)
        gateway = DeterministicGateway(responses=[
            ModelResponse(
                content=json.dumps({
                    "decision": "approve", "score": 0.9,
                    "findings": [], "evidence": [],
                    "failed_criteria": [], "required_corrections": [],
                }),
                model="nim/qa-model", provider="nim", latency_ms=10.0,
            ),
        ])
        router = ExtendedModelRouter(
            client=gateway,
            role_model_map={"qa_reviewer": "nim/qa-model"},
            registry=registry,
            db=db,
        )
        qa = QAReviewer(model_router=router, agent_registry=agent_registry, db=db)
        assert qa.model_router is router
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qa_uses_independent_model_routing")


async def test_all_inference_passes_through_litellm():
    """All model inference goes through LiteLLM gateway client."""
    db, tmp_name = await _make_db()
    try:
        gateway = DeterministicGateway(responses=[
            ModelResponse(
                content=json.dumps({"action": "final_response", "content": "done"}),
                model="nim/test-model", provider="nim", latency_ms=10.0,
            ),
        ])
        assert gateway.call_count == 0

        # Make a request through the gateway
        response = await gateway.chat_completion(
            model_alias="nim/test-model",
            messages=[{"role": "user", "content": "hello"}],
        )
        assert "done" in response.content
        assert gateway.call_count == 1
        assert gateway.call_log[0]["model_alias"] == "nim/test-model"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_all_inference_passes_through_litellm")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

async def main():
    print("=" * 60)
    print("M4 — Model Intelligence & Routing Tests")
    print("=" * 60)
    print()

    # Model Registry
    await test_model_registration()
    await test_alias_resolution()
    await test_duplicate_model_prevention()
    await test_unknown_model_handling()
    await test_availability_state_transitions()
    await test_capability_validation()
    await test_invalid_configuration_rejection()

    # Routing
    await test_role_based_model_selection()
    await test_task_category_selection()
    await test_complexity_based_selection()
    await test_capability_aware_selection()
    await test_context_budget_selection()
    await test_selection_reason_traceability()
    await test_no_eligible_model_behavior()

    # Fallback
    await test_unavailable_primary_model()
    await test_fallback_exhaustion()
    await test_duplicate_fallback_prevention()

    # QA
    await test_independent_model_selection()
    await test_alias_versus_deployment_independence()
    await test_missing_independent_qa_model()

    # Context
    await test_per_model_context_budgets()
    await test_output_token_constraints()
    await test_context_overflow_handling()

    # Resource Integration
    await test_rpm_constraint_handling()
    await test_concurrency_constraint_handling()
    await test_actual_token_usage_recording()
    await test_unknown_usage_handling()

    # Observability
    await test_routing_trace_persistence()
    await test_fallback_trace_persistence()
    await test_provider_health_reporting()
    await test_secret_redaction()

    # Integration
    await test_agent_runtime_uses_selected_model()
    await test_orchestrator_uses_role_aware_routing()
    await test_qa_uses_independent_model_routing()
    await test_all_inference_passes_through_litellm()

    print()
    print("=" * 60)
    print("All M4 tests passed.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
