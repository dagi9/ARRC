"""Benchmark framework for model qualification (M6.6-R2).

Implements deterministic benchmark tests for model capability evaluation:
- reasoning: Multi-step reasoning, planning, constraint satisfaction
- coding: Code understanding, bug identification, debugging
- tool_calling: Correct tool selection, argument construction, schema compliance
- structured_output: Valid JSON, schema compliance
- context: Short/medium/long context, information retrieval
- reliability: Sequential and concurrent request reliability

All benchmarks use deterministic inputs and can run with mocked GatewayClient
for offline testing. Live provider testing requires explicit free-eligibility
verification through the FreeEligibilityGate.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from arrc.core.model_qualification import (
    FreeEligibilityGate,
    QuotaAccountingPolicy,
    QuotaManager,
    QuotaReservation,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Benchmark test definitions
# ------------------------------------------------------------------

@dataclass
class BenchmarkTest:
    """A single benchmark test case."""

    test_id: str
    benchmark_name: str  # reasoning, coding, tool_calling, structured_output, context, reliability
    test_version: str
    input_data: dict[str, Any]
    expected_answer: str | None = None
    expected_output: dict[str, Any] | None = None
    scoring_criteria: dict[str, Any] = field(default_factory=dict)
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None


@dataclass
class BenchmarkExecution:
    """Result of executing a single benchmark test."""

    test_id: str
    benchmark_name: str
    test_version: str
    score: float  # 0-100
    details: dict[str, Any]
    latency_ms: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    error_message: str | None = None
    timestamp: str = field(default_factory=_now)


# ------------------------------------------------------------------
# Reasoning benchmark
# ------------------------------------------------------------------

REASONING_TESTS = [
    BenchmarkTest(
        test_id="reasoning_multi_step_001",
        benchmark_name="reasoning",
        test_version="1.0",
        input_data={
            "prompt": (
                "Alice has 5 apples. She gives 2 to Bob and 1 to Carol. "
                "Then she buys 3 more apples. How many apples does Alice have?"
            ),
            "expected_answer": "5",
        },
        scoring_criteria={"exact_match": True},
        max_tokens=50,
    ),
    BenchmarkTest(
        test_id="reasoning_planning_001",
        benchmark_name="reasoning",
        test_version="1.0",
        input_data={
            "prompt": (
                "Plan a 3-step process to bake a cake. "
                "List each step with a number."
            ),
            "expected_answer": None,
        },
        scoring_criteria={"has_steps": True, "min_steps": 3},
        max_tokens=100,
    ),
    BenchmarkTest(
        test_id="reasoning_constraint_001",
        benchmark_name="reasoning",
        test_version="1.0",
        input_data={
            "prompt": (
                "I need to schedule 3 meetings: A (30 min), B (45 min), C (60 min). "
                "I have 2 hours total. Can all meetings fit? Answer yes or no."
            ),
            "expected_answer": "yes",
        },
        scoring_criteria={"exact_match": True},
        max_tokens=50,
    ),
]


# ------------------------------------------------------------------
# Coding benchmark
# ------------------------------------------------------------------

CODING_TESTS = [
    BenchmarkTest(
        test_id="coding_bug_ident_001",
        benchmark_name="coding",
        test_version="1.0",
        input_data={
            "prompt": (
                "Find the bug in this Python code:\n"
                "def calculate_average(numbers):\n"
                "    total = 0\n"
                "    for n in numbers:\n"
                "        total += n\n"
                "    return total / len(numbers)\n"
                "What happens if numbers is empty?"
            ),
            "expected_answer": "ZeroDivisionError",
        },
        scoring_criteria={"mentions_zero_division": True},
        max_tokens=100,
    ),
    BenchmarkTest(
        test_id="coding_generation_001",
        benchmark_name="coding",
        test_version="1.0",
        input_data={
            "prompt": (
                "Write a Python function that checks if a string is a palindrome. "
                "Return True or False."
            ),
            "expected_answer": None,
        },
        scoring_criteria={"has_function": True, "returns_bool": True},
        max_tokens=150,
    ),
]


# ------------------------------------------------------------------
# Tool-calling benchmark (critical)
# ------------------------------------------------------------------

TOOL_CALLING_TESTS = [
    BenchmarkTest(
        test_id="tool_calling_simple_001",
        benchmark_name="tool_calling",
        test_version="1.0",
        input_data={
            "prompt": "What is the weather in Tokyo?",
            "tools": [
                {
                    "name": "get_weather",
                    "description": "Get current weather for a city",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "city": {"type": "string", "description": "City name"}
                        },
                        "required": ["city"],
                    },
                }
            ],
            "tool_choice": "required",
        },
        expected_output=None,
        scoring_criteria={"calls_tool": True, "correct_tool": "get_weather"},
        max_tokens=100,
    ),
    BenchmarkTest(
        test_id="tool_calling_multi_001",
        benchmark_name="tool_calling",
        test_version="1.0",
        input_data={
            "prompt": (
                "Calculate the sum of 15 and 27, then multiply the result by 3."
            ),
            "tools": [
                {
                    "name": "add",
                    "description": "Add two numbers",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "a": {"type": "number"},
                            "b": {"type": "number"},
                        },
                        "required": ["a", "b"],
                    },
                },
                {
                    "name": "multiply",
                    "description": "Multiply two numbers",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "a": {"type": "number"},
                            "b": {"type": "number"},
                        },
                        "required": ["a", "b"],
                    },
                },
            ],
            "tool_choice": "required",
        },
        expected_output=None,
        scoring_criteria={"calls_multiple_tools": True, "correct_sequence": True},
        max_tokens=150,
    ),
]


# ------------------------------------------------------------------
# Structured output benchmark
# ------------------------------------------------------------------

STRUCTURED_OUTPUT_TESTS = [
    BenchmarkTest(
        test_id="structured_json_001",
        benchmark_name="structured_output",
        test_version="1.0",
        input_data={
            "prompt": (
                'Return a JSON object with keys "name" (string) and "age" (integer). '
                'Set name to "Alice" and age to 30. Return only valid JSON.'
            ),
            "expected_answer": None,
        },
        scoring_criteria={"valid_json": True, "has_name": True, "has_age": True},
        max_tokens=100,
    ),
    BenchmarkTest(
        test_id="structured_enum_001",
        benchmark_name="structured_output",
        test_version="1.0",
        input_data={
            "prompt": (
                'Classify this sentiment as "positive", "negative", or "neutral": '
                '"I love this product!" Return only the classification as JSON '
                'with key "sentiment".'
            ),
            "expected_answer": None,
        },
        scoring_criteria={"valid_json": True, "valid_enum": True},
        max_tokens=50,
    ),
]


# ------------------------------------------------------------------
# Context benchmark
# ------------------------------------------------------------------

CONTEXT_TESTS = [
    BenchmarkTest(
        test_id="context_short_001",
        benchmark_name="context",
        test_version="1.0",
        input_data={
            "prompt": "What is the capital of France?",
            "context": "",
        },
        expected_answer="Paris",
        scoring_criteria={"exact_match": True},
        max_tokens=50,
    ),
    BenchmarkTest(
        test_id="context_retrieval_001",
        benchmark_name="context",
        test_version="1.0",
        input_data={
            "prompt": "What is the secret code mentioned in the text?",
            "context": (
                "The quick brown fox jumps over the lazy dog. "
                "The secret code is ALPHA-777-BETA. "
                "Pack my box with five dozen liquor jugs."
            ),
        },
        expected_answer="ALPHA-777-BETA",
        scoring_criteria={"exact_match": True},
        max_tokens=50,
    ),
]


# ------------------------------------------------------------------
# Reliability benchmark
# ------------------------------------------------------------------

RELIABILITY_TESTS = [
    BenchmarkTest(
        test_id="reliability_sequential_001",
        benchmark_name="reliability",
        test_version="1.0",
        input_data={
            "prompt": "Count from 1 to 5.",
            "repeat_count": 5,
        },
        expected_answer=None,
        scoring_criteria={"all_successful": True},
        max_tokens=50,
    ),
]


# ------------------------------------------------------------------
# All benchmarks registry
# ------------------------------------------------------------------

ALL_BENCHMARKS: dict[str, list[BenchmarkTest]] = {
    "reasoning": REASONING_TESTS,
    "coding": CODING_TESTS,
    "tool_calling": TOOL_CALLING_TESTS,
    "structured_output": STRUCTURED_OUTPUT_TESTS,
    "context": CONTEXT_TESTS,
    "reliability": RELIABILITY_TESTS,
}

BENCHMARK_WEIGHTS: dict[str, float] = {
    "reasoning": 0.20,
    "coding": 0.20,
    "tool_calling": 0.20,
    "reliability": 0.15,
    "structured_output": 0.10,
    "context": 0.10,
    "latency": 0.05,
}

# Mandatory qualification gates
MANDATORY_GATES: dict[str, str] = {
    "reasoning": "Must achieve score >= 60 on reasoning benchmarks",
    "tool_calling": "Must achieve score >= 60 on tool-calling benchmarks (if intended for tool-using roles)",
    "reliability": "Must achieve score >= 70 on reliability benchmarks",
}


# ------------------------------------------------------------------
# Benchmark scorer
# ------------------------------------------------------------------

class BenchmarkScorer:
    """Scores benchmark results against expected outputs and criteria."""

    @staticmethod
    def score_reasoning(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a reasoning benchmark result."""
        details = result.details
        content = details.get("content", "")
        expected = test.expected_answer

        if expected is not None:
            if expected.lower() in content.lower():
                return 100.0
            return 0.0

        # For open-ended reasoning, check basic criteria
        score = 0.0
        if details.get("has_steps"):
            score += 50.0
        if details.get("min_steps_met", False):
            score += 50.0
        return score

    @staticmethod
    def score_coding(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a coding benchmark result."""
        details = result.details
        content = details.get("content", "")

        if test.test_id.endswith("bug_ident_001"):
            if "zero" in content.lower() or "division" in content.lower() or "empty" in content.lower():
                return 100.0
            return 0.0

        if test.test_id.endswith("generation_001"):
            score = 0.0
            if "def " in content:
                score += 50.0
            if "return" in content:
                score += 50.0
            return score

        return 50.0  # Default partial credit

    @staticmethod
    def score_tool_calling(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a tool-calling benchmark result."""
        tool_calls = details.get("tool_calls", []) if (details := result.details) else []

        if not tool_calls:
            return 0.0

        score = 0.0
        # Check that at least one tool was called
        score += 40.0

        # Check correct tool name
        expected_tool = test.scoring_criteria.get("correct_tool")
        if expected_tool:
            for tc in tool_calls:
                if tc.get("function_name") == expected_tool:
                    score += 40.0
                    break

        # Check multiple tools for multi-tool tests
        if test.scoring_criteria.get("calls_multiple_tools"):
            if len(tool_calls) >= 2:
                score += 20.0

        return min(score, 100.0)

    @staticmethod
    def score_structured_output(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a structured output benchmark result."""
        import json

        details = result.details
        content = details.get("content", "")

        score = 0.0
        try:
            parsed = json.loads(content)
            score += 50.0  # Valid JSON
        except (json.JSONDecodeError, TypeError):
            return 0.0

        # Check required keys
        for key in ["name", "age", "sentiment"]:
            if key in parsed:
                score += 25.0

        return min(score, 100.0)

    @staticmethod
    def score_context(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a context benchmark result."""
        details = result.details
        content = details.get("content", "")
        expected = test.expected_answer

        if expected and expected in content:
            return 100.0
        return 0.0

    @staticmethod
    def score_reliability(
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a reliability benchmark result."""
        details = result.details
        successful = details.get("successful_requests", 0)
        total = details.get("total_requests", 1)

        if total == 0:
            return 0.0
        return (successful / total) * 100.0

    @classmethod
    def score(
        cls,
        result: BenchmarkExecution,
        test: BenchmarkTest,
    ) -> float:
        """Score a benchmark execution based on benchmark type."""
        benchmark_name = result.benchmark_name
        scorers = {
            "reasoning": cls.score_reasoning,
            "coding": cls.score_coding,
            "tool_calling": cls.score_tool_calling,
            "structured_output": cls.score_structured_output,
            "context": cls.score_context,
            "reliability": cls.score_reliability,
        }
        scorer = scorers.get(benchmark_name)
        if scorer is None:
            return 0.0
        return scorer(result, test)


# ------------------------------------------------------------------
# Benchmark runner (uses GatewayClient)
# ------------------------------------------------------------------

class BenchmarkRunner:
    """Executes benchmark tests through GatewayClient.

    All inference goes through GatewayClient -> LiteLLM -> Provider.
    No direct provider calls are made.

    Free eligibility is enforced at the execution boundary: no provider
    request is made unless the model passes the eligibility gate.
    """

    def __init__(
        self,
        gateway_client: Any,
        model_alias: str,
        qualification_id: str,
        eligibility_gate: FreeEligibilityGate | None = None,
        quota_manager: QuotaManager | None = None,
    ) -> None:
        self.gateway_client = gateway_client
        self.model_alias = model_alias
        self.qualification_id = qualification_id
        self.scorer = BenchmarkScorer()
        self.eligibility_gate = eligibility_gate
        self.quota_manager = quota_manager
        self._active_request_reservation: QuotaReservation | None = None
        self._active_token_reservation: QuotaReservation | None = None

    def _check_eligibility(self) -> str | None:
        """Return a rejection reason if the model is not eligible, else None.

        Fails closed: missing gate, missing record, or any disqualifying
        attribute results in a rejection reason.
        """
        if self.eligibility_gate is None:
            return "No eligibility gate configured; benchmarking blocked"
        allowed, reason = self.eligibility_gate.can_benchmark(self.model_alias)
        if not allowed:
            return reason
        return None

    def _resolve_token_amount(
        self,
        response: ModelResponse,
        quota_accounting_policy: str,
    ) -> int | None:
        """Determine the token amount to charge based on the accounting policy.

        Returns None if no token accounting should be performed.
        """
        tokens_in = response.tokens_in
        tokens_out = response.tokens_out

        if quota_accounting_policy == QuotaAccountingPolicy.INPUT_ONLY:
            return tokens_in
        if quota_accounting_policy == QuotaAccountingPolicy.OUTPUT_ONLY:
            return tokens_out
        if quota_accounting_policy == QuotaAccountingPolicy.INPUT_PLUS_OUTPUT:
            in_part = tokens_in or 0
            out_part = tokens_out or 0
            return in_part + out_part
        return None

    async def run_test(self, test: BenchmarkTest) -> BenchmarkExecution:
        """Execute a single benchmark test.

        Eligibility is checked before any GatewayClient call. If the model
        is not eligible, the test returns a failed result with score 0.0
        and a rejection reason; GatewayClient is never invoked.
        """
        import time

        start = time.monotonic()
        error_message = None
        score = 0.0
        details: dict[str, Any] = {}

        # Enforce free eligibility at the execution boundary.
        rejection_reason = self._check_eligibility()
        if rejection_reason is not None:
            return BenchmarkExecution(
                test_id=test.test_id,
                benchmark_name=test.benchmark_name,
                test_version=test.test_version,
                score=0.0,
                details={
                    "content": "",
                    "model": self.model_alias,
                    "provider": None,
                    "finish_reason": None,
                    "is_incomplete": True,
                    "tool_calls": [],
                    "reasoning_content": None,
                    "eligibility_blocked": True,
                    "rejection_reason": rejection_reason,
                },
                latency_ms=0.0,
                tokens_in=None,
                tokens_out=None,
                error_message=rejection_reason,
            )

        # Enforce free quota at the execution boundary.
        # Reserve 1 request unit and max_tokens token units conservatively.
        if self.quota_manager is not None:
            # Check and reserve request quota (1 request per test)
            req_allowed, req_reason = self.quota_manager.check_quota(
                self.model_alias, self.model_alias, "requests", 1
            )
            if not req_allowed:
                return BenchmarkExecution(
                    test_id=test.test_id,
                    benchmark_name=test.benchmark_name,
                    test_version=test.test_version,
                    score=0.0,
                    details={
                        "content": "",
                        "model": self.model_alias,
                        "provider": None,
                        "finish_reason": None,
                        "is_incomplete": True,
                        "tool_calls": [],
                        "reasoning_content": None,
                        "quota_blocked": True,
                        "rejection_reason": req_reason,
                    },
                    latency_ms=0.0,
                    tokens_in=None,
                    tokens_out=None,
                    error_message=req_reason,
                )
            self._active_request_reservation = (
                self.quota_manager.reserve_quota(
                    self.model_alias, self.model_alias, "requests", 1
                )
            )
            if self._active_request_reservation is None:
                return BenchmarkExecution(
                    test_id=test.test_id,
                    benchmark_name=test.benchmark_name,
                    test_version=test.test_version,
                    score=0.0,
                    details={
                        "content": "",
                        "model": self.model_alias,
                        "provider": None,
                        "finish_reason": None,
                        "is_incomplete": True,
                        "tool_calls": [],
                        "reasoning_content": None,
                        "quota_blocked": True,
                        "rejection_reason": (
                            f"Quota reservation failed for {self.model_alias}/requests"
                        ),
                    },
                    latency_ms=0.0,
                    tokens_in=None,
                    tokens_out=None,
                    error_message="Quota reservation failed",
                )

            # Check and reserve token quota (max_tokens conservatively)
            token_amount = test.max_tokens or 0
            if token_amount > 0:
                tok_allowed, tok_reason = self.quota_manager.check_quota(
                    self.model_alias, self.model_alias, "tokens", token_amount
                )
                if not tok_allowed:
                    # Release the request reservation we just made
                    self.quota_manager.release_reservation(
                        self._active_request_reservation
                    )
                    self._active_request_reservation = None
                    return BenchmarkExecution(
                        test_id=test.test_id,
                        benchmark_name=test.benchmark_name,
                        test_version=test.test_version,
                        score=0.0,
                        details={
                            "content": "",
                            "model": self.model_alias,
                            "provider": None,
                            "finish_reason": None,
                            "is_incomplete": True,
                            "tool_calls": [],
                            "reasoning_content": None,
                            "quota_blocked": True,
                            "rejection_reason": tok_reason,
                        },
                        latency_ms=0.0,
                        tokens_in=None,
                        tokens_out=None,
                        error_message=tok_reason,
                    )
                self._active_token_reservation = (
                    self.quota_manager.reserve_quota(
                        self.model_alias, self.model_alias, "tokens", token_amount
                    )
                )
                if self._active_token_reservation is None:
                    # Release the request reservation
                    self.quota_manager.release_reservation(
                        self._active_request_reservation
                    )
                    self._active_request_reservation = None
                    return BenchmarkExecution(
                        test_id=test.test_id,
                        benchmark_name=test.benchmark_name,
                        test_version=test.test_version,
                        score=0.0,
                        details={
                            "content": "",
                            "model": self.model_alias,
                            "provider": None,
                            "finish_reason": None,
                            "is_incomplete": True,
                            "tool_calls": [],
                            "reasoning_content": None,
                            "quota_blocked": True,
                            "rejection_reason": (
                                f"Token quota reservation failed for {self.model_alias}"
                            ),
                        },
                        latency_ms=0.0,
                        tokens_in=None,
                        tokens_out=None,
                        error_message="Token quota reservation failed",
                    )

            # Get the quota accounting policy for token reconciliation
            token_config = self.quota_manager.get_quota_config(
                self.model_alias, self.model_alias, "tokens"
            )
            quota_accounting_policy = (
                token_config.get("quota_accounting_policy")
                if token_config
                else QuotaAccountingPolicy.INPUT_PLUS_OUTPUT
            )

            # Pre-dispatch safety invariant: never dispatch to the provider
            # when the accounting policy cannot be enforced. An invalid or
            # missing policy means consumption cannot be reliably charged,
            # so block provider dispatch before chat_completion is called.
            # Dispatch has not occurred, so releasing the reservations is
            # safe (non-dispatch is positively established).
            if not self.quota_manager.is_valid_quota_accounting_policy(
                quota_accounting_policy
            ):
                if self._active_request_reservation is not None:
                    self.quota_manager.release_reservation(
                        self._active_request_reservation
                    )
                    self._active_request_reservation = None
                if self._active_token_reservation is not None:
                    self.quota_manager.release_reservation(
                        self._active_token_reservation
                    )
                    self._active_token_reservation = None
                return BenchmarkExecution(
                    test_id=test.test_id,
                    benchmark_name=test.benchmark_name,
                    test_version=test.test_version,
                    score=0.0,
                    details={
                        "content": "",
                        "model": self.model_alias,
                        "provider": None,
                        "finish_reason": None,
                        "is_incomplete": True,
                        "tool_calls": [],
                        "reasoning_content": None,
                        "quota_blocked": True,
                        "policy_blocked": True,
                        "rejection_reason": (
                            f"Invalid or missing quota accounting policy: "
                            f"{quota_accounting_policy}"
                        ),
                    },
                    latency_ms=0.0,
                    tokens_in=None,
                    tokens_out=None,
                    error_message=(
                        f"Invalid quota accounting policy: "
                        f"{quota_accounting_policy}; provider dispatch blocked"
                    ),
                )

        try:
            # Build messages
            messages = [
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": test.input_data.get("prompt", "")},
            ]

            # Add context if present
            if test.input_data.get("context"):
                messages.insert(
                    1,
                    {
                        "role": "user",
                        "content": f"Context: {test.input_data['context']}",
                    },
                )

            # Call GatewayClient
            tools = test.tools
            response = await self.gateway_client.chat_completion(
                model_alias=self.model_alias,
                messages=messages,
                temperature=0.0,  # Deterministic
                max_tokens=test.max_tokens,
                tools=tools,
            )

            details = {
                "content": response.content,
                "model": response.model,
                "provider": response.provider,
                "finish_reason": response.finish_reason,
                "is_incomplete": response.is_incomplete,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": tc.type,
                        "function_name": tc.function_name,
                        "arguments": tc.arguments,
                    }
                    for tc in response.tool_calls
                ],
                "reasoning_content": response.reasoning_content,
            }

            # Reconcile quota: decrement reserved, increment consumed by actual usage.
            # If token usage is unavailable, conservatively charge the reserved amount.
            if self.quota_manager is not None:
                # Reconcile request reservation: always charge the reserved 1 request
                if self._active_request_reservation is not None:
                    self.quota_manager.reconcile_quota(
                        self._active_request_reservation,
                        1,  # One request was made
                    )
                    self._active_request_reservation = None

                # Reconcile token reservation: charge actual output tokens
                if self._active_token_reservation is not None:
                    token_amount_to_charge = self._resolve_token_amount(
                        response, quota_accounting_policy
                    )
                    self.quota_manager.reconcile_quota(
                        self._active_token_reservation,
                        token_amount_to_charge,
                        quota_accounting_policy,
                    )
                    self._active_token_reservation = None

            # Score the result
            score = BenchmarkScorer.score(
                BenchmarkExecution(
                    test_id=test.test_id,
                    benchmark_name=test.benchmark_name,
                    test_version=test.test_version,
                    score=0.0,
                    details=details,
                ),
                test,
            )

        except Exception as exc:
            error_message = str(exc)
            score = 0.0
            # On any exception (timeout, connection error, etc.), conservatively
            # charge the full reserved amount for both request and token
            # reservations. A timeout is NOT proof that the provider consumed
            # zero tokens; the request may have been processed before the
            # response was lost.
            if self.quota_manager is not None:
                if self._active_request_reservation is not None:
                    self.quota_manager.reconcile_quota(
                        self._active_request_reservation,
                        1,  # Charge full reserved request amount
                    )
                    self._active_request_reservation = None
                if self._active_token_reservation is not None:
                    self.quota_manager.reconcile_quota(
                        self._active_token_reservation,
                        self._active_token_reservation.reserved_amount,
                        # Conservative: charge full reserved tokens
                        quota_accounting_policy,
                    )
                    self._active_token_reservation = None

        latency_ms = (time.monotonic() - start) * 1000

        return BenchmarkExecution(
            test_id=test.test_id,
            benchmark_name=test.benchmark_name,
            test_version=test.test_version,
            score=score,
            details=details,
            latency_ms=latency_ms,
            tokens_in=None,
            tokens_out=None,
            error_message=error_message,
        )

    async def run_benchmark_suite(
        self,
        benchmark_name: str,
    ) -> list[BenchmarkExecution]:
        """Run all tests in a benchmark suite."""
        tests = ALL_BENCHMARKS.get(benchmark_name, [])
        results = []
        for test in tests:
            result = await self.run_test(test)
            results.append(result)
        return results

    async def run_all_benchmarks(self) -> dict[str, list[BenchmarkExecution]]:
        """Run all benchmark suites."""
        all_results = {}
        for benchmark_name in ALL_BENCHMARKS:
            all_results[benchmark_name] = await self.run_benchmark_suite(
                benchmark_name
            )
        return all_results

    def compute_overall_score(
        self,
        results: dict[str, list[BenchmarkExecution]],
    ) -> float:
        """Compute overall weighted score from benchmark results."""
        total_weighted = 0.0
        total_weight = 0.0

        for benchmark_name, weight in BENCHMARK_WEIGHTS.items():
            suite_results = results.get(benchmark_name, [])
            if not suite_results:
                continue
            avg_score = sum(r.score for r in suite_results) / len(suite_results)
            total_weighted += avg_score * weight
            total_weight += weight

        if total_weight == 0:
            return 0.0
        return total_weighted / total_weight
