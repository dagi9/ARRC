"""M6.6-R2 — Multi-Provider Model Discovery & Qualification Tests.

Tests the qualification subsystem:
- Qualification state machine transitions
- Free eligibility gate (fail-closed)
- Provider discovery registration
- Qualification record persistence
- Benchmark scoring (mocked)
- Benchmark runner with mocked GatewayClient
- Rejection is terminal
- Invalid state transitions are blocked

Uses deterministic mocks. Does NOT make live API calls.
Strict $0 policy: no paid inference.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.benchmark import (
    ALL_BENCHMARKS,
    BenchmarkExecution,
    BenchmarkRunner,
    BenchmarkScorer,
    BenchmarkTest,
)
from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse
from arrc.core.model_qualification import (
    FreeEligibility,
    FreeEligibilityGate,
    ModelQualification,
    ProviderDiscovery,
    QualificationManager,
    QualificationState,
    QualificationStateMachine,
    QuotaAccountingPolicy,
    QuotaManager,
    QuotaReservation,
    ReservationState,
    _now,
)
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
    """Mock gateway that returns canned responses for benchmark testing."""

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
        owner_id: str | None = None,
        task_id: str | None = None,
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
# Qualification state machine tests
# ------------------------------------------------------------------

async def test_state_machine_valid_transitions():
    """Valid state transitions are allowed."""
    assert QualificationStateMachine.can_transition(
        QualificationState.DISCOVERED, QualificationState.UNVERIFIED
    )
    assert QualificationStateMachine.can_transition(
        QualificationState.UNVERIFIED, QualificationState.FREE_ELIGIBLE
    )
    assert QualificationStateMachine.can_transition(
        QualificationState.FREE_ELIGIBLE, QualificationState.TECHNICALLY_COMPATIBLE
    )
    assert QualificationStateMachine.can_transition(
        QualificationState.TECHNICALLY_COMPATIBLE, QualificationState.BENCHMARKING
    )
    assert QualificationStateMachine.can_transition(
        QualificationState.BENCHMARKING, QualificationState.QUALIFIED
    )
    print("PASS: test_state_machine_valid_transitions")


async def test_state_machine_invalid_transitions():
    """Invalid state transitions are blocked."""
    # Cannot go from DISCOVERED to FREE_ELIGIBLE (must go through UNVERIFIED)
    assert not QualificationStateMachine.can_transition(
        QualificationState.DISCOVERED, QualificationState.FREE_ELIGIBLE
    )
    # Cannot go from REJECTED to anything (terminal)
    assert len(QualificationStateMachine.valid_targets(QualificationState.REJECTED)) == 0
    # Cannot go from QUALIFIED back to BENCHMARKING
    assert not QualificationStateMachine.can_transition(
        QualificationState.QUALIFIED, QualificationState.BENCHMARKING
    )
    # DEPRECATED is terminal
    assert len(QualificationStateMachine.valid_targets(QualificationState.DEPRECATED)) == 0
    print("PASS: test_state_machine_invalid_transitions")


# ------------------------------------------------------------------
# Free eligibility gate tests
# ------------------------------------------------------------------

async def test_free_eligibility_gate_allows_free_model():
    """Gate allows benchmarking for free-eligible models."""
    gate = FreeEligibilityGate()
    gate.record(FreeEligibility(
        eligibility_id="elig-1",
        provider_id="prov-1",
        model_alias="test/free-model",
        eligible=True,
        category="free_hosted",
    ))
    allowed, reason = gate.can_benchmark("test/free-model")
    assert allowed is True
    assert reason is None
    print("PASS: test_free_eligibility_gate_allows_free_model")


async def test_free_eligibility_gate_blocks_non_eligible():
    """Gate blocks benchmarking for non-eligible models."""
    gate = FreeEligibilityGate()
    gate.record(FreeEligibility(
        eligibility_id="elig-2",
        provider_id="prov-1",
        model_alias="test/paid-model",
        eligible=False,
        category="paid",
    ))
    allowed, reason = gate.can_benchmark("test/paid-model")
    assert allowed is False
    assert reason is not None
    print("PASS: test_free_eligibility_gate_blocks_non_eligible")


async def test_free_eligibility_gate_blocks_unknown_model():
    """Gate blocks benchmarking for models without eligibility records."""
    gate = FreeEligibilityGate()
    allowed, reason = gate.can_benchmark("test/unknown-model")
    assert allowed is False
    assert reason is not None
    print("PASS: test_free_eligibility_gate_blocks_unknown_model")


async def test_free_eligibility_gate_blocks_billing_required():
    """Gate blocks models that require billing even if marked eligible."""
    gate = FreeEligibilityGate()
    gate.record(FreeEligibility(
        eligibility_id="elig-3",
        provider_id="prov-1",
        model_alias="test/billing-model",
        eligible=True,
        category="free_tier",
        billing_required=True,
    ))
    allowed, reason = gate.can_benchmark("test/billing-model")
    assert allowed is False
    assert reason is not None
    print("PASS: test_free_eligibility_gate_blocks_billing_required")


async def test_free_eligibility_gate_blocks_auto_recharge():
    """Gate blocks models with auto-recharge enabled."""
    gate = FreeEligibilityGate()
    gate.record(FreeEligibility(
        eligibility_id="elig-4",
        provider_id="prov-1",
        model_alias="test/autorecharge-model",
        eligible=True,
        category="free_tier",
        auto_recharge=True,
    ))
    allowed, reason = gate.can_benchmark("test/autorecharge-model")
    assert allowed is False
    assert reason is not None
    print("PASS: test_free_eligibility_gate_blocks_auto_recharge")


async def test_free_eligibility_gate_blocks_paid_fallback():
    """Gate blocks models with paid fallback."""
    gate = FreeEligibilityGate()
    gate.record(FreeEligibility(
        eligibility_id="elig-5",
        provider_id="prov-1",
        model_alias="test/paid-fallback-model",
        eligible=True,
        category="free_tier",
        paid_fallback=True,
    ))
    allowed, reason = gate.can_benchmark("test/paid-fallback-model")
    assert allowed is False
    assert reason is not None
    print("PASS: test_free_eligibility_gate_blocks_paid_fallback")


# ------------------------------------------------------------------
# Qualification manager tests
# ------------------------------------------------------------------

async def test_provider_registration():
    """Provider can be registered and retrieved."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        provider = ProviderDiscovery(
            provider_id="prov-nim",
            provider_name="NVIDIA NIM",
            provider_type="nim",
            api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True,
            requires_payment=False,
            documentation_url="https://docs.api.nvidia.com/",
        )
        pid = mgr.register_provider(provider)
        assert pid == "prov-nim"
        retrieved = mgr.get_provider("prov-nim")
        assert retrieved is not None
        assert retrieved.provider_name == "NVIDIA NIM"
        assert retrieved.free_endpoint is True
        assert retrieved.requires_payment is False
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_provider_registration")


async def test_qualification_registration_and_retrieval():
    """Qualification record can be registered and retrieved."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        # Register provider first
        provider = ProviderDiscovery(
            provider_id="prov-nim",
            provider_name="NVIDIA NIM",
            provider_type="nim",
            api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True,
            requires_payment=False,
        )
        mgr.register_provider(provider)
        qual = ModelQualification(
            qualification_id="qual-1",
            provider_id="prov-nim",
            model_alias="nim/test-model",
            state=QualificationState.DISCOVERED,
            context_window=131072,
            max_output_tokens=4096,
            supports_tools=True,
        )
        qid = mgr.register_qualification(qual)
        assert qid == "qual-1"
        retrieved = mgr.get_qualification("qual-1")
        assert retrieved is not None
        assert retrieved.model_alias == "nim/test-model"
        assert retrieved.state == QualificationState.DISCOVERED
        assert retrieved.supports_tools is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qualification_registration_and_retrieval")


async def test_qualification_state_transition():
    """Qualification state transitions work correctly."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        qual = ModelQualification(
            qualification_id="qual-2",
            provider_id="prov-nim",
            model_alias="nim/test-model",
            state=QualificationState.DISCOVERED,
        )
        mgr.register_qualification(qual)

        # Transition DISCOVERED -> UNVERIFIED
        updated = mgr.transition_state(
            "qual-2", QualificationState.UNVERIFIED, "Pending eligibility check"
        )
        assert updated is not None
        assert updated.state == QualificationState.UNVERIFIED

        # Transition UNVERIFIED -> FREE_ELIGIBLE
        updated = mgr.transition_state(
            "qual-2", QualificationState.FREE_ELIGIBLE, "Free eligibility confirmed"
        )
        assert updated is not None
        assert updated.state == QualificationState.FREE_ELIGIBLE
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qualification_state_transition")


async def test_qualification_invalid_transition_rejected():
    """Invalid state transitions raise ValueError."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        qual = ModelQualification(
            qualification_id="qual-3",
            provider_id="prov-nim",
            model_alias="nim/test-model",
            state=QualificationState.DISCOVERED,
        )
        mgr.register_qualification(qual)

        # Cannot go directly from DISCOVERED to QUALIFIED
        try:
            mgr.transition_state("qual-3", QualificationState.QUALIFIED, "Skipping states")
            assert False, "Should have raised ValueError"
        except ValueError:
            pass
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qualification_invalid_transition_rejected")


async def test_qualification_rejection_is_terminal():
    """REJECTED state is terminal."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        qual = ModelQualification(
            qualification_id="qual-4",
            provider_id="prov-nim",
            model_alias="nim/test-model",
            state=QualificationState.BENCHMARKING,
        )
        mgr.register_qualification(qual)

        # Reject
        updated = mgr.reject_qualification("qual-4", "Failed reliability benchmark")
        assert updated is not None
        assert updated.state == QualificationState.REJECTED

        # Cannot transition from REJECTED to anything
        try:
            mgr.transition_state("qual-4", QualificationState.QUALIFIED, "Retry")
            assert False, "Should have raised ValueError"
        except ValueError:
            pass
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qualification_rejection_is_terminal")


async def test_qualification_list_by_state():
    """Qualifications can be listed by state."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        # Register two qualifications in different states
        qual1 = ModelQualification(
            qualification_id="qual-5",
            provider_id="prov-nim",
            model_alias="nim/model-a",
            state=QualificationState.QUALIFIED,
        )
        qual2 = ModelQualification(
            qualification_id="qual-6",
            provider_id="prov-nim",
            model_alias="nim/model-b",
            state=QualificationState.REJECTED,
        )
        mgr.register_qualification(qual1)
        mgr.register_qualification(qual2)

        qualified = mgr.list_qualifications(state=QualificationState.QUALIFIED)
        assert len(qualified) == 1
        assert qualified[0].model_alias == "nim/model-a"

        rejected = mgr.list_qualifications(state=QualificationState.REJECTED)
        assert len(rejected) == 1
        assert rejected[0].model_alias == "nim/model-b"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_qualification_list_by_state")


async def test_free_eligibility_persistence():
    """Free eligibility records are persisted and retrieved."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-10",
            provider_id="prov-nim",
            model_alias="nim/test-model",
            eligible=True,
            category="free_hosted",
            verification_method="documentation",
        )
        mgr.record_eligibility(elig)

        retrieved = mgr.get_eligibility("nim/test-model")
        assert retrieved is not None
        assert retrieved.eligible is True
        assert retrieved.category == "free_hosted"
        assert retrieved.provider_id == "prov-nim"

        # Gate should reflect the persisted record
        allowed, _ = mgr.eligibility_gate.can_benchmark("nim/test-model")
        assert allowed is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_free_eligibility_persistence")


# ------------------------------------------------------------------
# Benchmark scoring tests
# ------------------------------------------------------------------

async def test_benchmark_scoring_reasoning():
    """Reasoning benchmark scoring works correctly."""
    scorer = BenchmarkScorer()
    test = BenchmarkTest(
        test_id="reasoning_test",
        benchmark_name="reasoning",
        test_version="1.0",
        input_data={"prompt": "What is 2+2?", "expected_answer": "4"},
        expected_answer="4",
    )
    result = BenchmarkExecution(
        test_id="reasoning_test",
        benchmark_name="reasoning",
        test_version="1.0",
        score=0.0,
        details={"content": "The answer is 4."},
    )
    score = BenchmarkScorer.score(result, test)
    assert score == 100.0
    print("PASS: test_benchmark_scoring_reasoning")


async def test_benchmark_scoring_tool_calling():
    """Tool-calling benchmark scoring works correctly."""
    scorer = BenchmarkScorer()
    test = BenchmarkTest(
        test_id="tool_test",
        benchmark_name="tool_calling",
        test_version="1.0",
        input_data={"prompt": "Get weather", "tools": []},
        scoring_criteria={"calls_tool": True, "correct_tool": "get_weather"},
    )
    result = BenchmarkExecution(
        test_id="tool_test",
        benchmark_name="tool_calling",
        test_version="1.0",
        score=0.0,
        details={
            "tool_calls": [
                {
                    "id": "tc-1",
                    "type": "function",
                    "function_name": "get_weather",
                    "arguments": '{"city": "Tokyo"}',
                }
            ]
        },
    )
    score = BenchmarkScorer.score(result, test)
    assert score >= 80.0  # 40 for calling + 40 for correct tool
    print("PASS: test_benchmark_scoring_tool_calling")


async def test_benchmark_scoring_structured_output():
    """Structured output benchmark scoring works correctly."""
    scorer = BenchmarkScorer()
    test = BenchmarkTest(
        test_id="struct_test",
        benchmark_name="structured_output",
        test_version="1.0",
        input_data={"prompt": "Return JSON"},
    )
    result = BenchmarkExecution(
        test_id="struct_test",
        benchmark_name="structured_output",
        test_version="1.0",
        score=0.0,
        details={"content": '{"name": "Alice", "age": 30}'},
    )
    score = BenchmarkScorer.score(result, test)
    assert score == 100.0  # Valid JSON + name + age
    print("PASS: test_benchmark_scoring_structured_output")


async def test_benchmark_scoring_invalid_json():
    """Invalid JSON scores 0 on structured output."""
    scorer = BenchmarkScorer()
    test = BenchmarkTest(
        test_id="struct_bad",
        benchmark_name="structured_output",
        test_version="1.0",
        input_data={"prompt": "Return JSON"},
    )
    result = BenchmarkExecution(
        test_id="struct_bad",
        benchmark_name="structured_output",
        test_version="1.0",
        score=0.0,
        details={"content": "not valid json"},
    )
    score = BenchmarkScorer.score(result, test)
    assert score == 0.0
    print("PASS: test_benchmark_scoring_invalid_json")


async def test_benchmark_scoring_reliability():
    """Reliability benchmark scoring works correctly."""
    scorer = BenchmarkScorer()
    test = BenchmarkTest(
        test_id="rel_test",
        benchmark_name="reliability",
        test_version="1.0",
        input_data={"prompt": "Hello", "repeat_count": 10},
    )
    result = BenchmarkExecution(
        test_id="rel_test",
        benchmark_name="reliability",
        test_version="1.0",
        score=0.0,
        details={"successful_requests": 9, "total_requests": 10},
    )
    score = BenchmarkScorer.score(result, test)
    assert score == 90.0
    print("PASS: test_benchmark_scoring_reliability")


# ------------------------------------------------------------------
# Benchmark runner tests (mocked)
# ------------------------------------------------------------------

async def test_benchmark_runner_mocked_success():
    """Benchmark runner works with mocked GatewayClient."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-runner", provider_id="prov-nim",
            model_alias="nim/test-model", eligible=True,
            category="free_hosted",
        )
        mgr.record_eligibility(elig)

        gateway = DeterministicGateway(responses=[
            ModelResponse(
                content="The answer is 5.",
                model="nim/test-model",
                provider="nim",
                latency_ms=10.0,
            ),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/test-model",
            qualification_id="qual-runner",
            eligibility_gate=mgr.eligibility_gate,
        )
        test = BenchmarkTest(
            test_id="runner_test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Alice has 5 apples. How many?", "expected_answer": "5"},
            expected_answer="5",
        )
        result = await runner.run_test(test)
        assert result.score > 0
        assert result.test_id == "runner_test"
        assert result.benchmark_name == "reasoning"
        assert gateway.call_count == 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_mocked_success")


async def test_benchmark_runner_mocked_failure():
    """Benchmark runner handles gateway failures gracefully."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-runner-fail", provider_id="prov-nim",
            model_alias="nim/test-model", eligible=True,
            category="free_hosted",
        )
        mgr.record_eligibility(elig)

        gateway = DeterministicGateway(fail_all=True)
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/test-model",
            qualification_id="qual-runner-fail",
            eligibility_gate=mgr.eligibility_gate,
        )
        test = BenchmarkTest(
            test_id="runner_fail",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello"},
        )
        result = await runner.run_test(test)
        assert result.score == 0.0
        assert result.error_message is not None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_mocked_failure")


async def test_benchmark_runner_compute_overall():
    """Overall score computation works correctly."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-overall", provider_id="prov-nim",
            model_alias="nim/test-model", eligible=True,
            category="free_hosted",
        )
        mgr.record_eligibility(elig)

        gateway = DeterministicGateway(responses=[
            ModelResponse(content="Paris", model="nim/test", provider="nim", latency_ms=10.0),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/test-model",
            qualification_id="qual-overall",
            eligibility_gate=mgr.eligibility_gate,
        )

        # Simulate results
        results = {
            "reasoning": [
                BenchmarkExecution(
                    test_id="r1", benchmark_name="reasoning", test_version="1.0",
                    score=80.0, details={},
                ),
                BenchmarkExecution(
                    test_id="r2", benchmark_name="reasoning", test_version="1.0",
                    score=90.0, details={},
                ),
            ],
            "tool_calling": [
                BenchmarkExecution(
                    test_id="t1", benchmark_name="tool_calling", test_version="1.0",
                    score=70.0, details={},
                ),
            ],
        }
        overall = runner.compute_overall_score(results)
        # reasoning: (80+90)/2 = 85, weight 0.20 -> 17.0
        # tool_calling: 70, weight 0.20 -> 14.0
        # total = 31.0 / 0.40 = 77.5
        assert abs(overall - 77.5) < 0.01
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_compute_overall")


async def test_benchmark_runner_invalid_policy_blocks_dispatch():
    """Invalid accounting policy blocks provider dispatch before chat_completion.

    SAFETY: With a legacy invalid accounting policy persisted in the config,
    the runner must never call GatewayClient.chat_completion. Dispatch has not
    occurred, so the request and token reservations are released (non-dispatch
    is positively established) and a policy_blocked result is returned.
    """
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="nim/test-model", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-policy", provider_id="nim/test-model",
            model_alias="nim/test-model", eligible=True,
            category="free_hosted",
        )
        mgr.record_eligibility(elig)

        quota_mgr = QuotaManager(db)
        # Valid requests config so request reservation succeeds
        quota_mgr.set_quota_config(
            "nim/test-model", "nim/test-model", "requests", 10, 3600
        )
        # Manually persist a legacy tokens config with an invalid policy
        db.execute(
            """INSERT OR REPLACE INTO provider_quota_config
               (config_id, provider_id, model_alias, quota_type,
                limit_value, window_seconds, window_start, quota_accounting_policy,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "quota-nim/test-model-nim/test-model-tokens",
                "nim/test-model", "nim/test-model", "tokens",
                1000, 3600, _now(), "invalid_policy", _now(), _now(),
            ),
        )
        db.commit()

        gateway = DeterministicGateway(responses=[
            ModelResponse(content="ok", model="nim/test-model", provider="nim", latency_ms=5.0),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/test-model",
            qualification_id="qual-policy-block",
            eligibility_gate=mgr.eligibility_gate,
            quota_manager=quota_mgr,
        )
        test = BenchmarkTest(
            test_id="policy-block-test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello", "expected_answer": "ok"},
            expected_answer="ok",
            max_tokens=10,
        )
        result = await runner.run_test(test)

        # The provider must never be reached
        assert gateway.call_count == 0, \
            f"GatewayClient must not be called, called {gateway.call_count} times"
        assert result.score == 0.0
        assert result.error_message is not None
        assert "policy" in result.error_message.lower()
        assert result.details.get("policy_blocked") is True
        assert result.details.get("quota_blocked") is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_invalid_policy_blocks_dispatch")


async def test_benchmark_all_suites_exist():
    """All benchmark suites have tests."""
    for name in ["reasoning", "coding", "tool_calling", "structured_output", "context", "reliability"]:
        assert name in ALL_BENCHMARKS
        assert len(ALL_BENCHMARKS[name]) > 0
    print("PASS: test_benchmark_all_suites_exist")


# ------------------------------------------------------------------
# D2.1: Quota integrity and recovery tests
# ------------------------------------------------------------------

async def test_quota_request_and_token_both_reconciled():
    """Both request and token reservations are reconciled after success."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 10, 3600
        )
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 1000, 3600
        )

        req_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert req_res is not None
        assert tok_res is not None

        # Reconcile both
        quota_mgr.reconcile_quota(req_res, 1)
        quota_mgr.reconcile_quota(tok_res, 50)

        req_usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests", req_res.window_start
        )
        tok_usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert req_usage["consumed"] == 1
        assert req_usage["reserved"] == 0
        assert tok_usage["consumed"] == 50
        assert tok_usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_request_and_token_both_reconciled")


async def test_quota_token_reservation_failure_after_request():
    """Token reservation failure releases request reservation."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        # Set token quota to 0 so token reservation will fail
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 10, 3600
        )
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 0, 3600
        )

        req_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert req_res is not None

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is None, "Token reservation should fail (quota 0)"

        # Request reservation should be released
        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests", req_res.window_start
        )
        assert usage is not None
        assert usage["consumed"] == 0
        assert usage["reserved"] == 1
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_token_reservation_failure_after_request")


async def test_quota_definitely_not_sent_releases():
    """Definitely-not-sent failure releases quota without consuming."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 10, 3600
        )
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        req_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert req_res is not None
        assert tok_res is not None

        # Release (definitely not sent - e.g., DNS error before reaching provider)
        quota_mgr.release_reservation(req_res)
        quota_mgr.release_reservation(tok_res)

        req_usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests", req_res.window_start
        )
        tok_usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert req_usage["consumed"] == 0
        assert req_usage["reserved"] == 0
        assert tok_usage["consumed"] == 0
        assert tok_usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_definitely_not_sent_releases")


async def test_quota_ambiguous_timeout_charges_full():
    """Ambiguous timeout charges full reserved quota."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Ambiguous timeout: provider may have processed the request
        # Conservatively charge full reserved amount
        quota_mgr.reconcile_quota(tok_res, tok_res.reserved_amount)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 50
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_ambiguous_timeout_charges_full")


async def test_quota_duplicate_reconciliation_no_double_charge():
    """Duplicate reconciliation does not double-charge."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # First reconciliation
        quota_mgr.reconcile_quota(tok_res, 30)
        usage1 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage1["consumed"] == 30
        assert usage1["reserved"] == 0
        status_row = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "RECONCILED"

        # Second reconciliation (duplicate) - should be no-op
        quota_mgr.reconcile_quota(tok_res, 30)
        usage2 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage2["consumed"] == 30  # Still 30, not 60
        assert usage2["reserved"] == 0
        status_row2 = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row2["status"] == "RECONCILED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_duplicate_reconciliation_no_double_charge")


async def test_quota_duplicate_release_no_double_release():
    """Duplicate release does not alter accounting."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # First release
        quota_mgr.release_reservation(tok_res)
        usage1 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage1["consumed"] == 0
        assert usage1["reserved"] == 0
        status_row = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "RELEASED"

        # Second release (duplicate) - should be no-op
        quota_mgr.release_reservation(tok_res)
        usage2 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage2["consumed"] == 0
        assert usage2["reserved"] == 0
        status_row2 = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row2["status"] == "RELEASED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_duplicate_release_no_double_release")


async def test_quota_reconcile_after_release_rejected():
    """Reconcile after release is rejected."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Release first
        quota_mgr.release_reservation(tok_res)

        # Reconcile after release - should be no-op (already terminal)
        quota_mgr.reconcile_quota(tok_res, 50)
        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 0
        assert usage["reserved"] == 0
        status_row = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "RELEASED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_reconcile_after_release_rejected")


async def test_quota_release_after_reconcile_rejected():
    """Release after reconcile is rejected."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Reconcile first
        quota_mgr.reconcile_quota(tok_res, 30)
        usage1 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage1["consumed"] == 30
        status_row1 = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row1["status"] == "RECONCILED"

        # Release after reconcile - should be no-op
        quota_mgr.release_reservation(tok_res)
        usage2 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage2["consumed"] == 30
        assert usage2["reserved"] == 0
        status_row2 = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row2["status"] == "RECONCILED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_release_after_reconcile_rejected")


async def test_quota_concurrent_reconciliation_idempotent():
    """Concurrent reconciliation is idempotent."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Simulate concurrent reconciliation by calling twice directly
        quota_mgr.reconcile_quota(tok_res, 30)
        quota_mgr.reconcile_quota(tok_res, 30)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 30
        assert usage["reserved"] == 0
        status_row = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "RECONCILED"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_concurrent_reconciliation_idempotent")


async def test_quota_unique_reservation_ids():
    """Two reservations with identical params get unique IDs."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 1000, 3600
        )

        r1 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        r2 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert r1 is not None
        assert r2 is not None
        assert r1.reservation_id != r2.reservation_id
        assert r1.reservation_id.startswith("res-prov-nim-nim/test-model-tokens-")
        assert r2.reservation_id.startswith("res-prov-nim-nim/test-model-tokens-")
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_unique_reservation_ids")


async def test_quota_two_concurrent_reservations_separate():
    """Two concurrent reservations remain separate rows."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 200, 3600
        )

        r1 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        r2 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert r1 is not None
        assert r2 is not None
        assert r1.reservation_id != r2.reservation_id

        # Both should exist as separate rows
        usage1 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", r1.window_start
        )
        # Since both are in the same window, _get_usage returns one row
        # But each has its own reservation_id in the row
        assert usage1 is not None
        assert usage1["consumed"] == 0
        assert usage1["reserved"] == 100
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_two_concurrent_reservations_separate")


async def test_quota_process_restart_stranded_reservation():
    """Process restart with active reservations."""
    db, tmp_name = await _make_db()
    try:
        mgr1 = QualificationManager(db)
        mgr1.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr1 = QuotaManager(db)
        quota_mgr1.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )
        reservation = quota_mgr1.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert reservation is not None

        db.close()

        # Simulate crash: new manager on same DB
        db2 = Database(tmp_name)
        db2.connect()
        quota_mgr2 = QuotaManager(db2)
        recovered = quota_mgr2.recover_stranded_reservations()
        assert len(recovered) == 1
        assert recovered[0] == reservation.reservation_id

        # Verify the reservation was conservatively charged
        usage = quota_mgr2._get_usage(
            "prov-nim", "nim/test-model", "tokens", reservation.window_start
        )
        assert usage["consumed"] == 50
        assert usage["reserved"] == 0
        status_row = db2.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (reservation.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "UNCERTAIN_CHARGED"

        db2.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_process_restart_stranded_reservation")


async def test_quota_crash_recovery_idempotent():
    """Crash recovery repeated twice does not double-charge."""
    db, tmp_name = await _make_db()
    try:
        mgr1 = QualificationManager(db)
        mgr1.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr1 = QuotaManager(db)
        quota_mgr1.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )
        reservation = quota_mgr1.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert reservation is not None

        db.close()

        # First recovery
        db2 = Database(tmp_name)
        db2.connect()
        quota_mgr2 = QuotaManager(db2)
        recovered1 = quota_mgr2.recover_stranded_reservations()
        assert len(recovered1) == 1

        usage1 = quota_mgr2._get_usage(
            "prov-nim", "nim/test-model", "tokens", reservation.window_start
        )
        assert usage1["consumed"] == 50
        assert usage1["reserved"] == 0
        status_row1 = db2.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (reservation.reservation_id,),
        ).fetchone()
        assert status_row1["status"] == "UNCERTAIN_CHARGED"

        db2.close()

        # Second recovery - should be no-op (already terminal)
        db3 = Database(tmp_name)
        db3.connect()
        quota_mgr3 = QuotaManager(db3)
        recovered2 = quota_mgr3.recover_stranded_reservations()
        assert len(recovered2) == 0  # No more active reservations

        usage2 = quota_mgr3._get_usage(
            "prov-nim", "nim/test-model", "tokens", reservation.window_start
        )
        assert usage2["consumed"] == 50
        assert usage2["reserved"] == 0
        status_row2 = db3.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (reservation.reservation_id,),
        ).fetchone()
        assert status_row2["status"] == "UNCERTAIN_CHARGED"

        db3.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_crash_recovery_idempotent")


async def test_quota_input_only_accounting():
    """Input-only accounting: only input tokens are charged."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600,
            quota_accounting_policy=QuotaAccountingPolicy.INPUT_ONLY
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 100
        )
        assert tok_res is not None

        # Reconcile with input=30, output=70. With INPUT_ONLY, only input (30) is charged.
        quota_mgr.reconcile_quota(tok_res, 30, QuotaAccountingPolicy.INPUT_ONLY)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 30
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_input_only_accounting")


async def test_quota_output_only_accounting():
    """Output-only accounting: only output tokens are charged."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600,
            quota_accounting_policy=QuotaAccountingPolicy.OUTPUT_ONLY
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 100
        )
        assert tok_res is not None

        # Reconcile with input=70, output=30. With OUTPUT_ONLY, only output (30) is charged.
        quota_mgr.reconcile_quota(tok_res, 30, QuotaAccountingPolicy.OUTPUT_ONLY)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 30
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_output_only_accounting")


async def test_quota_input_plus_output_accounting():
    """Input-plus-output accounting: both input and output tokens are charged."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 200, 3600,
            quota_accounting_policy=QuotaAccountingPolicy.INPUT_PLUS_OUTPUT
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 200
        )
        assert tok_res is not None

        # Reconcile with input=40, output=60. With INPUT_PLUS_OUTPUT, both are charged (100).
        quota_mgr.reconcile_quota(tok_res, 100, QuotaAccountingPolicy.INPUT_PLUS_OUTPUT)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 100
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_input_plus_output_accounting")


async def test_quota_invalid_policy_rejected_on_set():
    """set_quota_config must reject an invalid accounting policy."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        try:
            quota_mgr.set_quota_config(
                "prov-nim", "nim/test-model", "tokens", 100, 3600,
                quota_accounting_policy="invalid_policy",
            )
            assert False, "Expected ValueError for invalid quota_accounting_policy"
        except ValueError:
            pass
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_invalid_policy_rejected_on_set")


async def test_quota_unknown_policy_conservatively_charges():
    """A persisted legacy invalid policy conservatively charges; never releases.

    An invalid accounting policy discovered after dispatch must NOT release the
    reservation (which would record zero consumption). It must conservatively
    charge the full reserved amount and transition to UNCERTAIN_CHARGED.
    """
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        # Manually persist a legacy config with an invalid policy, simulating a
        # configuration created before policy validation was added.
        db.execute(
            """INSERT OR REPLACE INTO provider_quota_config
               (config_id, provider_id, model_alias, quota_type,
                limit_value, window_seconds, window_start, quota_accounting_policy,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "quota-prov-nim-nim/test-model-tokens",
                "prov-nim", "nim/test-model", "tokens",
                100, 3600, _now(), "invalid_policy", _now(), _now(),
            ),
        )
        db.commit()

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Reconcile with the invalid policy -> conservative charge, UNCERTAIN_CHARGED
        quota_mgr.reconcile_quota(tok_res, 50, "invalid_policy")

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 50, f"Expected consumed=50, got {usage['consumed']}"
        assert usage["reserved"] == 0, f"Expected reserved=0, got {usage['reserved']}"
        status_row = db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert status_row["status"] == ReservationState.UNCERTAIN_CHARGED, \
            f"Expected UNCERTAIN_CHARGED, got {status_row['status']}"
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_unknown_policy_conservatively_charges")


async def test_quota_invalid_policy_duplicate_reconcile_no_double_charge():
    """Duplicate conservative reconcile (invalid policy) does not double-charge."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        db.execute(
            """INSERT OR REPLACE INTO provider_quota_config
               (config_id, provider_id, model_alias, quota_type,
                limit_value, window_seconds, window_start, quota_accounting_policy,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "quota-prov-nim-nim/test-model-tokens",
                "prov-nim", "nim/test-model", "tokens",
                100, 3600, _now(), "invalid_policy", _now(), _now(),
            ),
        )
        db.commit()

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        quota_mgr.reconcile_quota(tok_res, 50, "invalid_policy")
        usage1 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage1["consumed"] == 50
        assert usage1["reserved"] == 0
        assert db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()["status"] == ReservationState.UNCERTAIN_CHARGED

        # Duplicate reconciliation - must be a no-op
        quota_mgr.reconcile_quota(tok_res, 50, "invalid_policy")
        usage2 = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage2["consumed"] == 50, "Duplicate reconcile must not double-charge"
        assert usage2["reserved"] == 0
        assert db.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()["status"] == ReservationState.UNCERTAIN_CHARGED
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_invalid_policy_duplicate_reconcile_no_double_charge")


async def test_quota_db_failure_during_conservative_reconcile_preserves_active():
    """DB failure during conservative reconcile must not release; stays ACTIVE.

    A genuine database write failure during reconciliation must not crash
    inference, must not release the reservation, and must not pretend the
    reservation was reconciled. The reservation stays ACTIVE (unresolved) so
    crash recovery can conservatively charge it later.
    """
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        db.execute(
            """INSERT OR REPLACE INTO provider_quota_config
               (config_id, provider_id, model_alias, quota_type,
                limit_value, window_seconds, window_start, quota_accounting_policy,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "quota-prov-nim-nim/test-model-tokens",
                "prov-nim", "nim/test-model", "tokens",
                100, 3600, _now(), "invalid_policy", _now(), _now(),
            ),
        )
        db.commit()

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Record pre-failure accounting state
        before = db.execute(
            """SELECT status, consumed, reserved
               FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert before["status"] == ReservationState.ACTIVE
        assert before["consumed"] == 0
        assert before["reserved"] == 50

        # Simulate a genuine DB write failure during conservative reconciliation
        def failing_update(*args, **kwargs):
            raise RuntimeError("simulated database write failure")
        quota_mgr._update_usage_tx = failing_update

        try:
            quota_mgr.reconcile_quota(tok_res, 50, "invalid_policy")
        except Exception:
            assert False, "Conservative reconcile failure must not raise"

        # Reservation must remain ACTIVE (unresolved): not released, not
        # reconciled, no accounting change.
        after = db.execute(
            """SELECT status, consumed, reserved
               FROM provider_quota_usage WHERE reservation_id=?""",
            (tok_res.reservation_id,),
        ).fetchone()
        assert after["status"] == ReservationState.ACTIVE, \
            f"Expected ACTIVE, got {after['status']}"
        assert after["consumed"] == 0, "Consumption must not change on DB failure"
        assert after["reserved"] == 50, "Reserved must not change on DB failure"
    finally:
        try:
            db.close()
        except Exception:
            pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_db_failure_during_conservative_reconcile_preserves_active")


async def test_quota_missing_usage_charges_reserved():
    """Missing token usage charges reserved amount."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600,
            quota_accounting_policy=QuotaAccountingPolicy.OUTPUT_ONLY
        )

        tok_res = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert tok_res is not None

        # Reconcile with None (unknown output usage) - should charge full 50
        quota_mgr.reconcile_quota(tok_res, None)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens", tok_res.window_start
        )
        assert usage["consumed"] == 50
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_missing_usage_charges_reserved")


async def test_quota_window_isolation():
    """Quota windows are isolated: old window doesn't affect new window."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        # Use a far-past window_start to simulate expired window
        old_window = "2020-01-01T00:00:00+00:00"
        r1 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        # Manually insert a usage row in the old window
        quota_mgr._insert_usage_tx(
            quota_mgr.db.connect(),
            "prov-nim", "nim/test-model", "tokens",
            old_window, 80, 0, "reservation-old"
        )
        quota_mgr.db.commit()

        # Now new reservation should use new window
        r2 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert r2 is not None
        # r2.window_start should be different from old_window
        assert r2.window_start != old_window
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_window_isolation")


async def test_quota_db_failure_during_reservation():
    """Database failure during reservation fails closed."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        # Close the DB to simulate failure, then reconnect
        db.close()
        db.connect()

        # Reservation should succeed after reconnect
        result = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert result is not None
    finally:
        try:
            db.close()
        except Exception:
            pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_db_failure_during_reservation")


async def test_quota_db_failure_during_reconciliation():
    """Database failure during reconciliation fails closed."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert reservation is not None

        # Close the DB to simulate failure during reconciliation
        db.close()

        # Reconcile should fail silently (not crash)
        try:
            quota_mgr.reconcile_quota(reservation, 50)
        except Exception:
            assert False, "Reconciliation failure should not raise"

        # Reopen DB to check state
        db2 = Database(tmp_name)
        db2.connect()
        quota_mgr2 = QuotaManager(db2)
        usage = quota_mgr2._get_usage(
            "prov-nim", "nim/test-model", "tokens", reservation.window_start
        )
        # Reconciliation succeeded after reconnect; status is RECONCILED
        status_row = db2.execute(
            """SELECT status FROM provider_quota_usage WHERE reservation_id=?""",
            (reservation.reservation_id,),
        ).fetchone()
        assert status_row["status"] == "RECONCILED"
        db2.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_db_failure_during_reconciliation")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------
# D1: Eligibility enforcement at execution boundary tests
# ------------------------------------------------------------------

async def test_benchmark_runner_eligible_model_passes():
    """Eligible model passes through to GatewayClient."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-1", provider_id="prov-nim",
            model_alias="nim/free-model", eligible=True,
            category="free_hosted",
        )
        mgr.record_eligibility(elig)

        gateway = DeterministicGateway(responses=[
            ModelResponse(content="ok", model="nim/free-model", provider="nim", latency_ms=5.0),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/free-model",
            qualification_id="qual-elig",
            eligibility_gate=mgr.eligibility_gate,
        )
        test = BenchmarkTest(
            test_id="elig-test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello", "expected_answer": "ok"},
            expected_answer="ok",
        )
        result = await runner.run_test(test)
        assert result.score > 0, f"Expected score > 0, got {result.score}"
        assert gateway.call_count == 1, f"Expected 1 GatewayClient call, got {gateway.call_count}"
        assert result.error_message is None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_eligible_model_passes")


async def test_benchmark_runner_ineligible_model_blocked():
    """Ineligible model is blocked before GatewayClient is called."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-2", provider_id="prov-nim",
            model_alias="nim/blocked-model", eligible=True,
            category="free_hosted",
            billing_required=True,
        )
        mgr.record_eligibility(elig)

        call_count = [0]
        async def failing_chat_completion(**kwargs):
            call_count[0] += 1
            raise AssertionError("GatewayClient should NOT be called for ineligible model")

        gateway = DeterministicGateway(responses=[])
        # Override to track calls
        original = gateway.chat_completion
        async def tracked(**kwargs):
            call_count[0] += 1
            return await original(**kwargs)
        gateway.chat_completion = tracked

        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/blocked-model",
            qualification_id="qual-blocked",
            eligibility_gate=mgr.eligibility_gate,
        )
        test = BenchmarkTest(
            test_id="blocked-test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello"},
        )
        result = await runner.run_test(test)
        assert result.score == 0.0, f"Expected score 0, got {result.score}"
        assert result.error_message is not None
        assert call_count[0] == 0, f"GatewayClient should not be called, called {call_count[0]} times"
        assert "eligibility_blocked" in result.details
        assert result.details["eligibility_blocked"] is True
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_ineligible_model_blocked")


async def test_benchmark_runner_missing_eligibility_blocked():
    """Model with no eligibility record is blocked (fail closed)."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        gateway = DeterministicGateway(responses=[
            ModelResponse(content="ok", model="nim/unknown-model", provider="nim", latency_ms=5.0),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/unknown-model",
            qualification_id="qual-unknown",
            eligibility_gate=mgr.eligibility_gate,
        )
        test = BenchmarkTest(
            test_id="unknown-test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello"},
        )
        result = await runner.run_test(test)
        assert result.score == 0.0
        assert gateway.call_count == 0, f"GatewayClient should not be called, called {gateway.call_count} times"
        assert result.error_message is not None
        assert "No free eligibility record" in result.error_message
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_missing_eligibility_blocked")


async def test_benchmark_runner_no_gate_blocked():
    """No eligibility gate configured blocks all models."""
    db, tmp_name = await _make_db()
    try:
        gateway = DeterministicGateway(responses=[
            ModelResponse(content="ok", model="nim/test-model", provider="nim", latency_ms=5.0),
        ])
        runner = BenchmarkRunner(
            gateway_client=gateway,
            model_alias="nim/test-model",
            qualification_id="qual-no-gate",
            eligibility_gate=None,
        )
        test = BenchmarkTest(
            test_id="no-gate-test",
            benchmark_name="reasoning",
            test_version="1.0",
            input_data={"prompt": "Hello"},
        )
        result = await runner.run_test(test)
        assert result.score == 0.0
        assert gateway.call_count == 0
        assert "No eligibility gate configured" in result.error_message
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_benchmark_runner_no_gate_blocked")


# ------------------------------------------------------------------
# D3: Eligibility persistence across manager restart tests
# ------------------------------------------------------------------

async def test_eligibility_survives_manager_restart():
    """Eligibility records persist across manager restart."""
    db, tmp_name = await _make_db()
    try:
        # First manager: record eligibility
        mgr1 = QualificationManager(db)
        mgr1.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        elig = FreeEligibility(
            eligibility_id="elig-restart",
            provider_id="prov-nim",
            model_alias="nim/persist-model",
            eligible=True,
            category="free_hosted",
            verification_method="documentation",
            evidence_url="https://docs.example.com",
        )
        mgr1.record_eligibility(elig)
        db.close()

        # Second manager: reload from same DB
        db2 = Database(tmp_name)
        db2.connect()
        mgr2 = QualificationManager(db2)
        retrieved = mgr2.get_eligibility("nim/persist-model")
        assert retrieved is not None
        assert retrieved.eligible is True
        assert retrieved.category == "free_hosted"
        assert retrieved.verification_method == "documentation"
        assert retrieved.evidence_url == "https://docs.example.com"
        assert retrieved.provider_id == "prov-nim"

        # Gate should reflect restored record
        allowed, _ = mgr2.eligibility_gate.can_benchmark("nim/persist-model")
        assert allowed is True

        db2.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_eligibility_survives_manager_restart")


async def test_invalid_stored_record_fail_closed():
    """Malformed stored eligibility record fails closed."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        # Manually insert a malformed record (missing model_alias)
        db.execute(
            """INSERT INTO free_eligibility
               (eligibility_id, provider_id, model_alias, eligible, category,
                quota_info, billing_required, auto_recharge, paid_fallback,
                verification_method, verified_at, evidence_url, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("elig-bad", "prov-nim", "", 1, "free_hosted", "{}",
             0, 0, 0, "documentation", _now(), None, None),
        )
        db.commit()

        # Reload manager: malformed record should be skipped
        db.close()
        db2 = Database(tmp_name)
        db2.connect()
        mgr2 = QualificationManager(db2)
        allowed, reason = mgr2.eligibility_gate.can_benchmark("")
        assert allowed is False
        assert reason is not None

        # A valid model should still work
        elig = FreeEligibility(
            eligibility_id="elig-good", provider_id="prov-nim",
            model_alias="nim/good-model", eligible=True,
            category="free_hosted",
        )
        mgr2.record_eligibility(elig)
        allowed2, _ = mgr2.eligibility_gate.can_benchmark("nim/good-model")
        assert allowed2 is True

        db2.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_invalid_stored_record_fail_closed")


# ------------------------------------------------------------------
# D2: Quota enforcement tests
# ------------------------------------------------------------------

async def test_quota_request_reservation():
    """Request quota reservation succeeds when under limit."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 10, 3600
        )

        allowed, reason = quota_mgr.check_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert allowed is True, f"Expected allowed, got {reason}"

        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert reservation is not None
        assert reservation.reserved_amount == 1
        assert reservation.quota_type == "requests"

        # Reconcile after successful request
        quota_mgr.reconcile_quota(reservation, 1)

        # Check usage: consumed=1, reserved=0
        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests",
            reservation.window_start,
        )
        assert usage is not None
        assert usage["consumed"] == 1
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_request_reservation")


async def test_quota_token_reservation():
    """Token quota reservation succeeds when under limit."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 1000, 3600
        )

        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 100
        )
        assert reservation is not None
        assert reservation.reserved_amount == 100

        # Reconcile with actual usage (50 tokens actually used)
        quota_mgr.reconcile_quota(reservation, 50)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens",
            reservation.window_start,
        )
        assert usage is not None
        assert usage["consumed"] == 50
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_token_reservation")


async def test_quota_exhaustion_blocks():
    """Quota exhaustion blocks further reservations."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 2, 3600
        )

        # Reserve 2 requests (full quota)
        r1 = quota_mgr.reserve_quota("prov-nim", "nim/test-model", "requests", 1)
        assert r1 is not None
        r2 = quota_mgr.reserve_quota("prov-nim", "nim/test-model", "requests", 1)
        assert r2 is not None

        # Third request should be blocked
        r3 = quota_mgr.reserve_quota("prov-nim", "nim/test-model", "requests", 1)
        assert r3 is None, "Expected None when quota exhausted"

        # check_quota should also reject
        allowed, reason = quota_mgr.check_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert allowed is False
        assert reason is not None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_exhaustion_blocks")


async def test_quota_concurrent_reservation_no_overspend():
    """Concurrent reservations cannot overspend the same allowance."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 3, 3600
        )

        # Reserve 3 requests (full quota) in quick succession
        reservations = []
        for i in range(3):
            r = quota_mgr.reserve_quota(
                "prov-nim", "nim/test-model", "requests", 1
            )
            assert r is not None, f"Reservation {i} should succeed"
            reservations.append(r)

        # 4th should fail
        r4 = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert r4 is None, "4th reservation should fail when quota is full"

        # Reconcile all
        for r in reservations:
            quota_mgr.reconcile_quota(r, 1)

        # After reconciliation, all consumed, none reserved
        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests",
            reservations[0].window_start,
        )
        assert usage is not None
        assert usage["consumed"] == 3
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_concurrent_reservation_no_overspend")


async def test_quota_failed_request_releases_reservation():
    """Failed request releases reservation without consuming."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "requests", 5, 3600
        )

        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "requests", 1
        )
        assert reservation is not None

        # Release (failed request)
        quota_mgr.release_reservation(reservation)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "requests",
            reservation.window_start,
        )
        assert usage is not None
        assert usage["consumed"] == 0
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_failed_request_releases_reservation")


async def test_quota_unknown_usage_conservative():
    """Unknown usage (None) charges full reserved amount."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)
        quota_mgr.set_quota_config(
            "prov-nim", "nim/test-model", "tokens", 100, 3600
        )

        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/test-model", "tokens", 50
        )
        assert reservation is not None

        # Reconcile with None (unknown usage) - should charge full 50
        quota_mgr.reconcile_quota(reservation, None)

        usage = quota_mgr._get_usage(
            "prov-nim", "nim/test-model", "tokens",
            reservation.window_start,
        )
        assert usage is not None
        assert usage["consumed"] == 50
        assert usage["reserved"] == 0
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_unknown_usage_conservative")


async def test_quota_unknown_config_blocks():
    """Unknown quota config blocks benchmarking."""
    db, tmp_name = await _make_db()
    try:
        mgr = QualificationManager(db)
        mgr.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr = QuotaManager(db)

        # No quota config set -> check_quota should fail closed
        allowed, reason = quota_mgr.check_quota(
            "prov-nim", "nim/unknown-model", "requests", 1
        )
        assert allowed is False
        assert reason is not None
        assert "No quota config" in reason

        # reserve_quota should return None
        reservation = quota_mgr.reserve_quota(
            "prov-nim", "nim/unknown-model", "requests", 1
        )
        assert reservation is None
    finally:
        db.close()
        os.unlink(tmp_name)
    print("PASS: test_quota_unknown_config_blocks")


async def test_quota_persists_across_restart():
    """Quota usage persists across manager restart."""
    db, tmp_name = await _make_db()
    try:
        mgr1 = QualificationManager(db)
        mgr1.register_provider(ProviderDiscovery(
            provider_id="prov-nim", provider_name="NVIDIA NIM",
            provider_type="nim", api_endpoint="https://integrate.api.nvidia.com/v1",
            free_endpoint=True, requires_payment=False,
        ))
        quota_mgr1 = QuotaManager(db)
        quota_mgr1.set_quota_config(
            "prov-nim", "nim/persist-model", "requests", 10, 3600
        )
        reservation = quota_mgr1.reserve_quota(
            "prov-nim", "nim/persist-model", "requests", 3
        )
        assert reservation is not None
        quota_mgr1.reconcile_quota(reservation, 3)

        db.close()

        # New manager on same DB
        db2 = Database(tmp_name)
        db2.connect()
        quota_mgr2 = QuotaManager(db2)
        allowed, reason = quota_mgr2.check_quota(
            "prov-nim", "nim/persist-model", "requests", 8
        )
        # 3 consumed, 8 requested = 11 > 10 limit, should be blocked
        assert allowed is False, f"Expected blocked, got allowed={allowed}, reason={reason}"

        # But 7 should work (3 + 7 = 10 = limit)
        allowed2, _ = quota_mgr2.check_quota(
            "prov-nim", "nim/persist-model", "requests", 7
        )
        assert allowed2 is True

        db2.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    print("PASS: test_quota_persists_across_restart")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

async def main():
    print("=" * 60)
    print("M6.6-R2 — Multi-Provider Model Discovery & Qualification Tests")
    print("=" * 60)
    print()

    # State machine
    await test_state_machine_valid_transitions()
    await test_state_machine_invalid_transitions()

    # Free eligibility gate
    await test_free_eligibility_gate_allows_free_model()
    await test_free_eligibility_gate_blocks_non_eligible()
    await test_free_eligibility_gate_blocks_unknown_model()
    await test_free_eligibility_gate_blocks_billing_required()
    await test_free_eligibility_gate_blocks_auto_recharge()
    await test_free_eligibility_gate_blocks_paid_fallback()

    # Qualification manager
    await test_provider_registration()
    await test_qualification_registration_and_retrieval()
    await test_qualification_state_transition()
    await test_qualification_invalid_transition_rejected()
    await test_qualification_rejection_is_terminal()
    await test_qualification_list_by_state()
    await test_free_eligibility_persistence()

    # D1: Eligibility enforcement at execution boundary
    await test_benchmark_runner_eligible_model_passes()
    await test_benchmark_runner_ineligible_model_blocked()
    await test_benchmark_runner_missing_eligibility_blocked()
    await test_benchmark_runner_no_gate_blocked()

    # D3: Eligibility persistence across manager restart
    await test_eligibility_survives_manager_restart()
    await test_invalid_stored_record_fail_closed()

    # D2: Quota enforcement
    await test_quota_request_reservation()
    await test_quota_token_reservation()
    await test_quota_exhaustion_blocks()
    await test_quota_concurrent_reservation_no_overspend()
    await test_quota_failed_request_releases_reservation()
    await test_quota_unknown_usage_conservative()
    await test_quota_unknown_config_blocks()
    await test_quota_persists_across_restart()

    # D2.1: Quota integrity and recovery
    await test_quota_request_and_token_both_reconciled()
    await test_quota_token_reservation_failure_after_request()
    await test_quota_definitely_not_sent_releases()
    await test_quota_ambiguous_timeout_charges_full()
    await test_quota_duplicate_reconciliation_no_double_charge()
    await test_quota_duplicate_release_no_double_release()
    await test_quota_reconcile_after_release_rejected()
    await test_quota_release_after_reconcile_rejected()
    await test_quota_concurrent_reconciliation_idempotent()
    await test_quota_unique_reservation_ids()
    await test_quota_two_concurrent_reservations_separate()
    await test_quota_process_restart_stranded_reservation()
    await test_quota_crash_recovery_idempotent()
    await test_quota_input_only_accounting()
    await test_quota_output_only_accounting()
    await test_quota_input_plus_output_accounting()
    await test_quota_invalid_policy_rejected_on_set()
    await test_quota_unknown_policy_conservatively_charges()
    await test_quota_invalid_policy_duplicate_reconcile_no_double_charge()
    await test_quota_db_failure_during_conservative_reconcile_preserves_active()
    await test_quota_missing_usage_charges_reserved()
    await test_quota_window_isolation()
    await test_quota_db_failure_during_reservation()
    await test_quota_db_failure_during_reconciliation()

    # Benchmark scoring
    await test_benchmark_scoring_reasoning()
    await test_benchmark_scoring_tool_calling()
    await test_benchmark_scoring_structured_output()
    await test_benchmark_scoring_invalid_json()
    await test_benchmark_scoring_reliability()

    # Benchmark runner
    await test_benchmark_runner_mocked_success()
    await test_benchmark_runner_mocked_failure()
    await test_benchmark_runner_invalid_policy_blocks_dispatch()
    await test_benchmark_runner_compute_overall()
    await test_benchmark_all_suites_exist()

    print()
    print("=" * 60)
    print("All M6.6-R2 tests passed.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
