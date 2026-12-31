"""ARRC Model Qualification Subsystem (M6.6-R2).

Multi-provider model discovery, evaluation, benchmarking, and qualification.

Implements:
- Provider discovery records with free-eligibility evidence
- Model qualification state machine (DISCOVERED -> ... -> QUALIFIED/REJECTED)
- Free eligibility gate (fail-closed: no paid inference)
- Benchmark result storage
- Role-specific scoring and qualification decisions
- Quota-aware benchmark controls

All provider interactions go through LiteLLM via GatewayClient.
ARRC never calls providers directly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Qualification states
# ------------------------------------------------------------------

class QualificationState(str):
    """Explicit qualification states with defined transitions."""

    DISCOVERED = "DISCOVERED"
    UNVERIFIED = "UNVERIFIED"
    FREE_ELIGIBLE = "FREE_ELIGIBLE"
    TECHNICALLY_COMPATIBLE = "TECHNICALLY_COMPATIBLE"
    BENCHMARKING = "BENCHMARKING"
    QUALIFIED = "QUALIFIED"
    CONDITIONALLY_QUALIFIED = "CONDITIONALLY_QUALIFIED"
    REJECTED = "REJECTED"
    DEPRECATED = "DEPRECATED"


# Valid state transitions: current_state -> set of allowed next states
_VALID_TRANSITIONS: dict[str, set[str]] = {
    QualificationState.DISCOVERED: {
        QualificationState.UNVERIFIED,
        QualificationState.REJECTED,
    },
    QualificationState.UNVERIFIED: {
        QualificationState.FREE_ELIGIBLE,
        QualificationState.REJECTED,
    },
    QualificationState.FREE_ELIGIBLE: {
        QualificationState.TECHNICALLY_COMPATIBLE,
        QualificationState.REJECTED,
    },
    QualificationState.TECHNICALLY_COMPATIBLE: {
        QualificationState.BENCHMARKING,
        QualificationState.REJECTED,
    },
    QualificationState.BENCHMARKING: {
        QualificationState.QUALIFIED,
        QualificationState.CONDITIONALLY_QUALIFIED,
        QualificationState.REJECTED,
    },
    QualificationState.QUALIFIED: {
        QualificationState.DEPRECATED,
    },
    QualificationState.CONDITIONALLY_QUALIFIED: {
        QualificationState.QUALIFIED,
        QualificationState.REJECTED,
        QualificationState.DEPRECATED,
    },
    QualificationState.REJECTED: set(),  # terminal
    QualificationState.DEPRECATED: set(),  # terminal
}


# ------------------------------------------------------------------
# Quota reservation states
# ------------------------------------------------------------------

class ReservationState(str):
    """Explicit reservation lifecycle states for quota accounting."""

    ACTIVE = "ACTIVE"
    RECONCILED = "RECONCILED"
    RELEASED = "RELEASED"
    UNCERTAIN_CHARGED = "UNCERTAIN_CHARGED"


# Valid reservation state transitions
_VALID_RESERVATION_TRANSITIONS: dict[str, set[str]] = {
    ReservationState.ACTIVE: {
        ReservationState.RECONCILED,
        ReservationState.RELEASED,
        ReservationState.UNCERTAIN_CHARGED,
    },
    ReservationState.RECONCILED: set(),  # terminal
    ReservationState.RELEASED: set(),    # terminal
    ReservationState.UNCERTAIN_CHARGED: set(),  # terminal
}


# ------------------------------------------------------------------
# Quota accounting policy
# ------------------------------------------------------------------

class QuotaAccountingPolicy(str):
    """Policy for how token usage is charged against quota."""

    INPUT_ONLY = "INPUT_ONLY"
    OUTPUT_ONLY = "OUTPUT_ONLY"
    INPUT_PLUS_OUTPUT = "INPUT_PLUS_OUTPUT"


# Valid quota accounting policies. Any value outside this set is invalid
# and must never be used to account for provider consumption.
_VALID_QUOTA_ACCOUNTING_POLICIES: set[str] = {
    QuotaAccountingPolicy.INPUT_ONLY,
    QuotaAccountingPolicy.OUTPUT_ONLY,
    QuotaAccountingPolicy.INPUT_PLUS_OUTPUT,
}


# Valid state transitions: current_state -> set of allowed next states
_VALID_TRANSITIONS: dict[str, set[str]] = {
    QualificationState.DISCOVERED: {
        QualificationState.UNVERIFIED,
        QualificationState.REJECTED,
    },
    QualificationState.UNVERIFIED: {
        QualificationState.FREE_ELIGIBLE,
        QualificationState.REJECTED,
    },
    QualificationState.FREE_ELIGIBLE: {
        QualificationState.TECHNICALLY_COMPATIBLE,
        QualificationState.REJECTED,
    },
    QualificationState.TECHNICALLY_COMPATIBLE: {
        QualificationState.BENCHMARKING,
        QualificationState.REJECTED,
    },
    QualificationState.BENCHMARKING: {
        QualificationState.QUALIFIED,
        QualificationState.CONDITIONALLY_QUALIFIED,
        QualificationState.REJECTED,
    },
    QualificationState.QUALIFIED: {
        QualificationState.DEPRECATED,
    },
    QualificationState.CONDITIONALLY_QUALIFIED: {
        QualificationState.QUALIFIED,
        QualificationState.REJECTED,
        QualificationState.DEPRECATED,
    },
    QualificationState.REJECTED: set(),  # terminal
    QualificationState.DEPRECATED: set(),  # terminal
}


# ------------------------------------------------------------------
# Provider discovery data model
# ------------------------------------------------------------------

@dataclass
class ProviderDiscovery:
    """A discovered inference provider with free-eligibility evidence."""

    provider_id: str
    provider_name: str
    provider_type: str  # nim, litellm, cloudflare, runcrates, groq, openrouter, etc.
    api_endpoint: str | None = None
    free_endpoint: bool = False
    requires_payment: bool = False
    billing_required: bool = False
    auto_recharge: bool = False
    free_quota: dict[str, Any] = field(default_factory=dict)
    rate_limits: dict[str, Any] = field(default_factory=dict)
    documentation_url: str | None = None
    catalogue_url: str | None = None
    last_verified: str | None = None
    verification_status: str = "pending"  # pending, verified, rejected
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider_name": self.provider_name,
            "provider_type": self.provider_type,
            "api_endpoint": self.api_endpoint,
            "free_endpoint": self.free_endpoint,
            "requires_payment": self.requires_payment,
            "billing_required": self.billing_required,
            "auto_recharge": self.auto_recharge,
            "free_quota": self.free_quota,
            "rate_limits": self.rate_limits,
            "documentation_url": self.documentation_url,
            "catalogue_url": self.catalogue_url,
            "last_verified": self.last_verified,
            "verification_status": self.verification_status,
            "notes": self.notes,
        }


# ------------------------------------------------------------------
# Free eligibility record
# ------------------------------------------------------------------

@dataclass
class FreeEligibility:
    """Free eligibility verification record for a model."""

    eligibility_id: str
    provider_id: str
    model_alias: str
    eligible: bool
    category: str  # free_hosted, free_tier, downloadable, paid, promotional
    quota_info: dict[str, Any] = field(default_factory=dict)
    billing_required: bool = False
    auto_recharge: bool = False
    paid_fallback: bool = False
    verification_method: str = "documentation"
    verified_at: str = field(default_factory=_now)
    evidence_url: str | None = None
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligibility_id": self.eligibility_id,
            "provider_id": self.provider_id,
            "model_alias": self.model_alias,
            "eligible": self.eligible,
            "category": self.category,
            "quota_info": self.quota_info,
            "billing_required": self.billing_required,
            "auto_recharge": self.auto_recharge,
            "paid_fallback": self.paid_fallback,
            "verification_method": self.verification_method,
            "verified_at": self.verified_at,
            "evidence_url": self.evidence_url,
            "notes": self.notes,
        }


# ------------------------------------------------------------------
# Qualification data model
# ------------------------------------------------------------------

@dataclass
class ModelQualification:
    """A model qualification record with state and evidence."""

    qualification_id: str
    provider_id: str
    model_alias: str
    deployment_id: str | None = None
    model_name: str | None = None
    provider_model_id: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool = False
    supports_structured_output: bool = False
    supports_vision: bool = False
    supports_streaming: bool = False
    supports_reasoning: bool = False
    supports_coding: bool = False
    state: str = QualificationState.DISCOVERED
    free_eligible: bool = False
    overall_score: float | None = None
    role_suitability: dict[str, Any] = field(default_factory=dict)
    failure_reason: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "qualification_id": self.qualification_id,
            "provider_id": self.provider_id,
            "model_alias": self.model_alias,
            "deployment_id": self.deployment_id,
            "model_name": self.model_name,
            "provider_model_id": self.provider_model_id,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "supports_tools": self.supports_tools,
            "supports_structured_output": self.supports_structured_output,
            "supports_vision": self.supports_vision,
            "supports_streaming": self.supports_streaming,
            "supports_reasoning": self.supports_reasoning,
            "supports_coding": self.supports_coding,
            "state": self.state,
            "free_eligible": self.free_eligible,
            "overall_score": self.overall_score,
            "role_suitability": self.role_suitability,
            "failure_reason": self.failure_reason,
            "evidence": self.evidence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# ------------------------------------------------------------------
# Benchmark result data model
# ------------------------------------------------------------------

@dataclass
class BenchmarkResult:
    """A single benchmark result."""

    result_id: str
    qualification_id: str
    benchmark_name: str  # reasoning, coding, tool_calling, structured_output, context, reliability
    test_version: str
    score: float  # 0-100
    details: dict[str, Any] = field(default_factory=dict)
    latency_ms: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    timestamp: str = field(default_factory=_now)
    provider_response: dict[str, Any] | None = None  # redacted
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "result_id": self.result_id,
            "qualification_id": self.qualification_id,
            "benchmark_name": self.benchmark_name,
            "test_version": self.test_version,
            "score": self.score,
            "details": self.details,
            "latency_ms": self.latency_ms,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "timestamp": self.timestamp,
            "provider_response": self.provider_response,
            "error_message": self.error_message,
        }


# ------------------------------------------------------------------
# Qualification state machine
# ------------------------------------------------------------------

class QualificationStateMachine:
    """Validates and executes qualification state transitions."""

    @staticmethod
    def can_transition(current: str, target: str) -> bool:
        """Return True if transition from current to target is valid."""
        return target in _VALID_TRANSITIONS.get(current, set())

    @staticmethod
    def valid_targets(current: str) -> set[str]:
        """Return the set of valid next states from current."""
        return set(_VALID_TRANSITIONS.get(current, set()))


# ------------------------------------------------------------------
# Free eligibility gate
# ------------------------------------------------------------------

class FreeEligibilityGate:
    """Fail-closed free eligibility gate.

    Before a model can be benchmarked, all free-eligibility requirements
    must be confirmed. If any requirement is uncertain, the gate blocks
    live benchmarking.
    """

    def __init__(self) -> None:
        self._eligibility: dict[str, FreeEligibility] = {}

    def record(self, eligibility: FreeEligibility) -> None:
        """Record a free eligibility determination."""
        self._eligibility[eligibility.model_alias] = eligibility

    def is_eligible(self, model_alias: str) -> bool:
        """Return True only if free eligibility is explicitly confirmed."""
        elig = self._eligibility.get(model_alias)
        return elig is not None and elig.eligible is True

    def get(self, model_alias: str) -> FreeEligibility | None:
        """Return the eligibility record for a model alias."""
        return self._eligibility.get(model_alias)

    def can_benchmark(self, model_alias: str) -> tuple[bool, str | None]:
        """Return (allowed, reason) for live benchmarking of a model.

        The gate fails closed: if eligibility is not explicitly confirmed
        as free, benchmarking is blocked.
        """
        elig = self._eligibility.get(model_alias)
        if elig is None:
            return False, f"No free eligibility record for {model_alias}"
        if not elig.eligible:
            return False, f"Model {model_alias} is not free-eligible (category={elig.category})"
        if elig.billing_required:
            return False, f"Model {model_alias} requires billing"
        if elig.auto_recharge:
            return False, f"Model {model_alias} has auto-recharge enabled"
        if elig.paid_fallback:
            return False, f"Model {model_alias} has paid fallback"
        return True, None

    def all_eligible(self) -> list[str]:
        """Return list of model aliases that are free-eligible."""
        return [
            alias for alias, elig in self._eligibility.items()
            if elig.eligible
        ]


# ------------------------------------------------------------------
# Qualification manager (persistence + business logic)
# ------------------------------------------------------------------


class QualificationManager:
    """Manages model qualification records in SQLite.

    Provides persistence for provider discovery, free eligibility,
    qualification state transitions, and benchmark results.
    """

    def __init__(self, db: Any) -> None:
        self.db = db
        self.eligibility_gate = FreeEligibilityGate()
        self._load_eligibility_from_db()

    def _load_eligibility_from_db(self) -> None:
        """Load all persisted eligibility records into the gate on init.

        Missing or malformed records fail closed (not loaded into the gate).
        Database errors do not silently grant eligibility.
        """
        try:
            rows = self.db.fetchall(
                "SELECT * FROM free_eligibility"
            )
        except Exception:
            # Database errors fail closed: do not load any eligibility,
            # so all models will be blocked by the gate.
            return

        for row in rows:
            try:
                elig = FreeEligibility(
                    eligibility_id=row["eligibility_id"],
                    provider_id=row["provider_id"],
                    model_alias=row["model_alias"],
                    eligible=bool(row["eligible"]),
                    category=row["category"],
                    quota_info=json.loads(row["quota_info"] or "{}"),
                    billing_required=bool(row["billing_required"]),
                    auto_recharge=bool(row["auto_recharge"]),
                    paid_fallback=bool(row["paid_fallback"]),
                    verification_method=row["verification_method"],
                    verified_at=row["verified_at"],
                    evidence_url=row["evidence_url"],
                    notes=row["notes"],
                )
                # Only load records with valid, non-empty required fields.
                if not elig.model_alias or not elig.provider_id:
                    continue
                self.eligibility_gate.record(elig)
            except Exception:
                # Malformed record: fail closed, skip it.
                continue

    # ------------------------------------------------------------------
    # Provider discovery
    # ------------------------------------------------------------------

    def register_provider(self, provider: ProviderDiscovery) -> str:
        """Register a provider discovery record. Returns provider_id."""
        self.db.execute(
            """INSERT OR REPLACE INTO model_providers
               (provider_id, provider_name, provider_type, api_endpoint,
                free_endpoint, requires_payment, billing_required,
                auto_recharge, free_quota, rate_limits,
                documentation_url, catalogue_url, last_verified,
                verification_status, notes, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                provider.provider_id,
                provider.provider_name,
                provider.provider_type,
                provider.api_endpoint,
                int(provider.free_endpoint),
                int(provider.requires_payment),
                int(provider.billing_required),
                int(provider.auto_recharge),
                json.dumps(provider.free_quota),
                json.dumps(provider.rate_limits),
                provider.documentation_url,
                provider.catalogue_url,
                provider.last_verified or _now(),
                provider.verification_status,
                provider.notes,
                _now(),
            ),
        )
        self.db.commit()
        return provider.provider_id

    def get_provider(self, provider_id: str) -> ProviderDiscovery | None:
        """Get a provider discovery record by ID."""
        row = self.db.fetchone(
            "SELECT * FROM model_providers WHERE provider_id = ?",
            (provider_id,),
        )
        if row is None:
            return None
        return ProviderDiscovery(
            provider_id=row["provider_id"],
            provider_name=row["provider_name"],
            provider_type=row["provider_type"],
            api_endpoint=row["api_endpoint"],
            free_endpoint=bool(row["free_endpoint"]),
            requires_payment=bool(row["requires_payment"]),
            billing_required=bool(row["billing_required"]),
            auto_recharge=bool(row["auto_recharge"]),
            free_quota=json.loads(row["free_quota"] or "{}"),
            rate_limits=json.loads(row["rate_limits"] or "{}"),
            documentation_url=row["documentation_url"],
            catalogue_url=row["catalogue_url"],
            last_verified=row["last_verified"],
            verification_status=row["verification_status"],
            notes=row["notes"],
        )

    # ------------------------------------------------------------------
    # Free eligibility
    # ------------------------------------------------------------------

    def record_eligibility(self, eligibility: FreeEligibility) -> str:
        """Record a free eligibility determination and update the gate."""
        self.db.execute(
            """INSERT OR REPLACE INTO free_eligibility
               (eligibility_id, provider_id, model_alias, eligible, category,
                quota_info, billing_required, auto_recharge, paid_fallback,
                verification_method, verified_at, evidence_url, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                eligibility.eligibility_id,
                eligibility.provider_id,
                eligibility.model_alias,
                int(eligibility.eligible),
                eligibility.category,
                json.dumps(eligibility.quota_info),
                int(eligibility.billing_required),
                int(eligibility.auto_recharge),
                int(eligibility.paid_fallback),
                eligibility.verification_method,
                eligibility.verified_at,
                eligibility.evidence_url,
                eligibility.notes,
            ),
        )
        self.db.commit()
        self.eligibility_gate.record(eligibility)
        return eligibility.eligibility_id

    def get_eligibility(self, model_alias: str) -> FreeEligibility | None:
        """Get free eligibility record for a model alias."""
        row = self.db.fetchone(
            "SELECT * FROM free_eligibility WHERE model_alias = ?",
            (model_alias,),
        )
        if row is None:
            return None
        return FreeEligibility(
            eligibility_id=row["eligibility_id"],
            provider_id=row["provider_id"],
            model_alias=row["model_alias"],
            eligible=bool(row["eligible"]),
            category=row["category"],
            quota_info=json.loads(row["quota_info"] or "{}"),
            billing_required=bool(row["billing_required"]),
            auto_recharge=bool(row["auto_recharge"]),
            paid_fallback=bool(row["paid_fallback"]),
            verification_method=row["verification_method"],
            verified_at=row["verified_at"],
            evidence_url=row["evidence_url"],
            notes=row["notes"],
        )

    # ------------------------------------------------------------------
    # Qualification records
    # ------------------------------------------------------------------

    def register_qualification(self, qual: ModelQualification) -> str:
        """Register a new qualification record. Returns qualification_id."""
        vals = (
            qual.qualification_id,
            qual.provider_id,
            qual.model_alias,
            qual.deployment_id,
            qual.model_name,
            qual.provider_model_id,
            qual.context_window,
            qual.max_output_tokens,
            int(qual.supports_tools),
            int(qual.supports_structured_output),
            int(qual.supports_vision),
            int(qual.supports_streaming),
            int(qual.supports_reasoning),
            int(qual.supports_coding),
            qual.state,
            int(qual.free_eligible),
            qual.overall_score,
            json.dumps(qual.role_suitability),
            qual.failure_reason,
            json.dumps(qual.evidence),
            qual.created_at,
            qual.updated_at,
        )
        placeholders = ", ".join(["?"] * len(vals))
        self.db.execute(
            f"""INSERT OR REPLACE INTO model_qualifications
               (qualification_id, provider_id, model_alias, deployment_id,
                model_name, provider_model_id, context_window,
                max_output_tokens, supports_tools, supports_structured_output,
                supports_vision, supports_streaming, supports_reasoning,
                supports_coding, state, free_eligible, overall_score,
                role_suitability, failure_reason, evidence, created_at, updated_at)
               VALUES ({placeholders})""",
            vals,
        )
        self.db.commit()
        return qual.qualification_id

    def get_qualification(self, qualification_id: str) -> ModelQualification | None:
        """Get a qualification record by ID."""
        row = self.db.fetchone(
            "SELECT * FROM model_qualifications WHERE qualification_id = ?",
            (qualification_id,),
        )
        if row is None:
            return None
        return ModelQualification(
            qualification_id=row["qualification_id"],
            provider_id=row["provider_id"],
            model_alias=row["model_alias"],
            deployment_id=row["deployment_id"],
            model_name=row["model_name"],
            provider_model_id=row["provider_model_id"],
            context_window=row["context_window"],
            max_output_tokens=row["max_output_tokens"],
            supports_tools=bool(row["supports_tools"]),
            supports_structured_output=bool(row["supports_structured_output"]),
            supports_vision=bool(row["supports_vision"]),
            supports_streaming=bool(row["supports_streaming"]),
            supports_reasoning=bool(row["supports_reasoning"]),
            supports_coding=bool(row["supports_coding"]),
            state=row["state"],
            free_eligible=bool(row["free_eligible"]),
            overall_score=row["overall_score"],
            role_suitability=json.loads(row["role_suitability"] or "{}"),
            failure_reason=row["failure_reason"],
            evidence=json.loads(row["evidence"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_qualification_by_alias(self, model_alias: str) -> ModelQualification | None:
        """Get a qualification record by model alias."""
        row = self.db.fetchone(
            "SELECT * FROM model_qualifications WHERE model_alias = ?",
            (model_alias,),
        )
        if row is None:
            return None
        return ModelQualification(
            qualification_id=row["qualification_id"],
            provider_id=row["provider_id"],
            model_alias=row["model_alias"],
            deployment_id=row["deployment_id"],
            model_name=row["model_name"],
            provider_model_id=row["provider_model_id"],
            context_window=row["context_window"],
            max_output_tokens=row["max_output_tokens"],
            supports_tools=bool(row["supports_tools"]),
            supports_structured_output=bool(row["supports_structured_output"]),
            supports_vision=bool(row["supports_vision"]),
            supports_streaming=bool(row["supports_streaming"]),
            supports_reasoning=bool(row["supports_reasoning"]),
            supports_coding=bool(row["supports_coding"]),
            state=row["state"],
            free_eligible=bool(row["free_eligible"]),
            overall_score=row["overall_score"],
            role_suitability=json.loads(row["role_suitability"] or "{}"),
            failure_reason=row["failure_reason"],
            evidence=json.loads(row["evidence"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def transition_state(
        self,
        qualification_id: str,
        target_state: str,
        reason: str,
        evidence: dict[str, Any] | None = None,
    ) -> ModelQualification | None:
        """Transition a qualification to a new state with validation.

        Returns the updated qualification, or None if not found.
        Raises ValueError if the transition is invalid.
        """
        qual = self.get_qualification(qualification_id)
        if qual is None:
            return None

        if not QualificationStateMachine.can_transition(qual.state, target_state):
            raise ValueError(
                f"Invalid state transition: {qual.state} -> {target_state}"
            )

        qual.state = target_state
        qual.updated_at = _now()
        if reason:
            qual.evidence["last_transition_reason"] = reason
        if evidence:
            qual.evidence.update(evidence)

        self.db.execute(
            """UPDATE model_qualifications
               SET state = ?, updated_at = ?, evidence = ?
               WHERE qualification_id = ?""",
            (
                qual.state,
                qual.updated_at,
                json.dumps(qual.evidence),
                qual.qualification_id,
            ),
        )
        self.db.commit()
        return qual

    def reject_qualification(
        self, qualification_id: str, reason: str
    ) -> ModelQualification | None:
        """Reject a qualification with a reason."""
        return self.transition_state(
            qualification_id,
            QualificationState.REJECTED,
            reason,
            {"failure_reason": reason},
        )

    # ------------------------------------------------------------------
    # Benchmark results
    # ------------------------------------------------------------------

    def record_benchmark(self, result: BenchmarkResult) -> str:
        """Record a benchmark result."""
        self.db.execute(
            """INSERT OR REPLACE INTO benchmark_results
               (result_id, qualification_id, benchmark_name, test_version,
                score, details, latency_ms, tokens_in, tokens_out,
                timestamp, provider_response, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                result.result_id,
                result.qualification_id,
                result.benchmark_name,
                result.test_version,
                result.score,
                json.dumps(result.details),
                result.latency_ms,
                result.tokens_in,
                result.tokens_out,
                result.timestamp,
                json.dumps(result.provider_response) if result.provider_response else None,
                result.error_message,
            ),
        )
        self.db.commit()
        return result.result_id

    def get_benchmarks(self, qualification_id: str) -> list[BenchmarkResult]:
        """Get all benchmark results for a qualification."""
        rows = self.db.fetchall(
            "SELECT * FROM benchmark_results WHERE qualification_id = ? ORDER BY timestamp",
            (qualification_id,),
        )
        return [
            BenchmarkResult(
                result_id=row["result_id"],
                qualification_id=row["qualification_id"],
                benchmark_name=row["benchmark_name"],
                test_version=row["test_version"],
                score=row["score"],
                details=json.loads(row["details"] or "{}"),
                latency_ms=row["latency_ms"],
                tokens_in=row["tokens_in"],
                tokens_out=row["tokens_out"],
                timestamp=row["timestamp"],
                provider_response=json.loads(row["provider_response"]) if row["provider_response"] else None,
                error_message=row["error_message"],
            )
            for row in rows
        ]

# ------------------------------------------------------------------
# Queries
# ------------------------------------------------------------------

    def list_qualifications(
        self,
        state: str | None = None,
        free_eligible: bool | None = None,
    ) -> list[ModelQualification]:
        """List qualifications, optionally filtered by state and free eligibility."""
        sql = "SELECT * FROM model_qualifications"
        params: tuple = ()
        conditions = []
        if state is not None:
            conditions.append("state = ?")
            params = params + (state,)
        if free_eligible is not None:
            conditions.append("free_eligible = ?")
            params = params + (int(free_eligible),)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY updated_at DESC"

        rows = self.db.fetchall(sql, params)
        return [
            ModelQualification(
                qualification_id=row["qualification_id"],
                provider_id=row["provider_id"],
                model_alias=row["model_alias"],
                deployment_id=row["deployment_id"],
                model_name=row["model_name"],
                provider_model_id=row["provider_model_id"],
                context_window=row["context_window"],
                max_output_tokens=row["max_output_tokens"],
                supports_tools=bool(row["supports_tools"]),
                supports_structured_output=bool(row["supports_structured_output"]),
                supports_vision=bool(row["supports_vision"]),
                supports_streaming=bool(row["supports_streaming"]),
                supports_reasoning=bool(row["supports_reasoning"]),
                supports_coding=bool(row["supports_coding"]),
                state=row["state"],
                free_eligible=bool(row["free_eligible"]),
                overall_score=row["overall_score"],
                role_suitability=json.loads(row["role_suitability"] or "{}"),
                failure_reason=row["failure_reason"],
                evidence=json.loads(row["evidence"] or "{}"),
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]


@dataclass
class QuotaReservation:
    """A quota reservation returned by QuotaManager.reserve_quota."""

    reservation_id: str
    provider_id: str
    model_alias: str
    quota_type: str  # 'requests' or 'tokens'
    reserved_amount: int
    window_start: str
    status: str = ReservationState.ACTIVE


@dataclass
class QuotaManager:
    """Manages free quota reservation and reconciliation for benchmark inference.

    All operations use atomic SQLite transactions (BEGIN IMMEDIATE) to
    prevent concurrent workers from overspending the same allowance.
    Usage persists across process restarts via SQLite.

    Fail-closed: if quota config is missing, malformed, or cannot be
    enforced, benchmarking is blocked.

    Reservation lifecycle states:
      ACTIVE       - Reservation is active, awaiting reconcile/release
      RECONCILED   - Reservation has been reconciled (actual usage charged)
      RELEASED     - Reservation was released without consumption
      UNCERTAIN_CHARGED - Reservation was charged conservatively due to
                          ambiguous outcome (e.g., timeout)

    Once a reservation reaches a terminal state (RECONCILED, RELEASED,
    UNCERTAIN_CHARGED), no further state transition is permitted.
    """

    def __init__(self, db: Any) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Quota configuration
    # ------------------------------------------------------------------

    @staticmethod
    def is_valid_quota_accounting_policy(policy: str | None) -> bool:
        """Return True if the accounting policy is one of the supported values.

        Missing or unknown policies are invalid and must not be used to
        account for provider consumption.
        """
        if policy is None:
            return False
        return policy in _VALID_QUOTA_ACCOUNTING_POLICIES

    def set_quota_config(
        self,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        limit_value: int,
        window_seconds: int,
        quota_accounting_policy: str = QuotaAccountingPolicy.INPUT_PLUS_OUTPUT,
    ) -> str:
        """Set or update a quota limit for a provider/model/quota_type.

        quota_type must be 'requests' or 'tokens'.
        window_seconds is the length of the time window in seconds.
        The window_start is set to now; quotas do not auto-reset daily
        unless the caller configures a window_seconds of 86400.
        quota_accounting_policy determines how token usage is charged:
          INPUT_ONLY      - Only count input/prompt tokens
          OUTPUT_ONLY     - Only count output/completion tokens
          INPUT_PLUS_OUTPUT - Count both input and output tokens
        """
        if quota_type not in ("requests", "tokens"):
            raise ValueError(f"Invalid quota_type: {quota_type}")
        if limit_value < 0:
            raise ValueError(f"limit_value must be non-negative: {limit_value}")
        if window_seconds <= 0:
            raise ValueError(f"window_seconds must be positive: {window_seconds}")
        if not self.is_valid_quota_accounting_policy(quota_accounting_policy):
            raise ValueError(
                f"Invalid quota_accounting_policy: {quota_accounting_policy}"
            )

        config_id = f"quota-{provider_id}-{model_alias}-{quota_type}"
        now = _now()
        self.db.execute(
            """INSERT OR REPLACE INTO provider_quota_config
               (config_id, provider_id, model_alias, quota_type,
                limit_value, window_seconds, window_start, quota_accounting_policy,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                config_id,
                provider_id,
                model_alias,
                quota_type,
                limit_value,
                window_seconds,
                now,
                quota_accounting_policy,
                now,
                now,
            ),
        )
        self.db.commit()
        return config_id

    def get_quota_config(
        self,
        provider_id: str,
        model_alias: str,
        quota_type: str,
    ) -> dict[str, Any] | None:
        """Get the active quota config for a provider/model/quota_type.

        Returns None if no config exists (fail closed).
        """
        row = self.db.fetchone(
            """SELECT * FROM provider_quota_config
               WHERE provider_id = ? AND model_alias = ? AND quota_type = ?""",
            (provider_id, model_alias, quota_type),
        )
        if row is None:
            return None
        return {
            "config_id": row["config_id"],
            "provider_id": row["provider_id"],
            "model_alias": row["model_alias"],
            "quota_type": row["quota_type"],
            "limit_value": row["limit_value"],
            "window_seconds": row["window_seconds"],
            "window_start": row["window_start"],
            "quota_accounting_policy": row["quota_accounting_policy"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ------------------------------------------------------------------
    # Window management
    # ------------------------------------------------------------------

    def _current_window_start(
        self,
        window_seconds: int,
        existing_window_start: str | None,
    ) -> str:
        """Determine the current window start.

        If existing_window_start is None or the window has expired,
        return a new window start (now). Otherwise return the existing
        window start. Quotas never auto-reset unless the window has
        genuinely elapsed.
        """
        now = datetime.now(timezone.utc)
        if existing_window_start is None:
            return now.isoformat()
        try:
            window_start = datetime.fromisoformat(existing_window_start)
        except (ValueError, TypeError):
            return now.isoformat()
        elapsed = (now - window_start).total_seconds()
        if elapsed >= window_seconds:
            return now.isoformat()
        return existing_window_start

    # ------------------------------------------------------------------
    # Quota check and reserve
    # ------------------------------------------------------------------

    def check_quota(
        self,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        amount: int,
    ) -> tuple[bool, str | None]:
        """Check if quota allows the requested amount.

        Returns (allowed, reason). Fails closed if no config exists,
        if the config is malformed, or if the requested amount would
        exceed the limit within the current window.
        """
        if quota_type not in ("requests", "tokens"):
            return False, f"Invalid quota_type: {quota_type}"
        if amount <= 0:
            return False, f"Invalid amount: {amount}"

        config = self.get_quota_config(provider_id, model_alias, quota_type)
        if config is None:
            return (
                False,
                f"No quota config for {provider_id}/{model_alias}/{quota_type}; "
                "benchmarking blocked until an explicit safe quota is configured",
            )

        limit_value = config["limit_value"]
        window_seconds = config["window_seconds"]
        window_start = self._current_window_start(
            window_seconds, config["window_start"]
        )

        # Get current usage within this window
        usage = self._get_usage(provider_id, model_alias, quota_type, window_start)
        if usage is None:
            # No usage record yet; treat as zero consumed/reserved
            consumed = 0
            reserved = 0
        else:
            consumed = usage["consumed"]
            reserved = usage["reserved"]

        if consumed + reserved + amount > limit_value:
            return (
                False,
                f"Quota exhausted for {provider_id}/{model_alias}/{quota_type}: "
                f"consumed={consumed}, reserved={reserved}, requested={amount}, "
                f"limit={limit_value}",
            )

        return True, None

    def reserve_quota(
        self,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        amount: int,
    ) -> QuotaReservation | None:
        """Reserve quota before an inference request.

        Returns a QuotaReservation on success, or None if the quota
        cannot be granted (fail closed).

        Uses BEGIN IMMEDIATE for atomicity across concurrent workers.
        Each reservation receives a unique reservation_id (with UUID)
        so concurrent reservations for the same provider/model/quota_type/
        window/amount remain distinct rows.
        """
        if quota_type not in ("requests", "tokens"):
            return None
        if amount <= 0:
            return None

        config = self.get_quota_config(provider_id, model_alias, quota_type)
        if config is None:
            return None

        limit_value = config["limit_value"]
        window_seconds = config["window_seconds"]
        window_start = self._current_window_start(
            window_seconds, config["window_start"]
        )

        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Re-check usage within the transaction (atomic check-and-reserve)
                usage = self._get_usage_tx(
                    conn, provider_id, model_alias, quota_type, window_start
                )
                if usage is None:
                    consumed = 0
                    reserved = 0
                else:
                    consumed = usage["consumed"]
                    reserved = usage["reserved"]

                if consumed + reserved + amount > limit_value:
                    conn.rollback()
                    return None

                # Insert a new usage row for this reservation (unique reservation_id)
                reservation_id = (
                    f"res-{provider_id}-{model_alias}-{quota_type}-"
                    f"{window_start}-{amount}-{uuid.uuid4().hex[:8]}"
                )
                self._insert_usage_tx(
                    conn,
                    provider_id,
                    model_alias,
                    quota_type,
                    window_start,
                    consumed,
                    amount,
                    reservation_id,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

            return QuotaReservation(
                reservation_id=reservation_id,
                provider_id=provider_id,
                model_alias=model_alias,
                quota_type=quota_type,
                reserved_amount=amount,
                window_start=window_start,
                status=ReservationState.ACTIVE,
            )
        except Exception:
            return None

    def reconcile_quota(
        self,
        reservation: QuotaReservation,
        actual_amount: int | None,
        quota_accounting_policy: str = QuotaAccountingPolicy.INPUT_PLUS_OUTPUT,
    ) -> None:
        """Reconcile a reservation after an inference request.

        Decrements reserved by the reserved amount and increments
        consumed by actual_amount (or reserved_amount if actual is None,
        conservative failure-closed behavior).

        If actual_amount is None (unknown usage), we conservatively
        charge the full reserved amount to consumed.

        Idempotent: calling reconcile_quota twice on the same
        reservation is a no-op after the first reconciliation
        transitions the state to RECONCILED.

        Args:
            reservation: The reservation to reconcile.
            actual_amount: Actual tokens consumed, or None if unknown.
            quota_accounting_policy: How to account for input/output tokens.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                usage = self._get_usage_tx(
                    conn,
                    reservation.provider_id,
                    reservation.model_alias,
                    reservation.quota_type,
                    reservation.window_start,
                    reservation.reservation_id,
                )
                if usage is None:
                    # No usage record; nothing to reconcile
                    conn.rollback()
                    return

                # Idempotency: if already terminal, do nothing
                if usage["status"] != ReservationState.ACTIVE:
                    conn.rollback()
                    return

                # Determine consumed amount and terminal state.
                #
                # SAFETY: An invalid accounting policy is a post-dispatch
                # accounting failure. The request may already have reached
                # the provider, so we MUST NOT release the reservation
                # (which would record zero consumption). We conservatively
                # charge the full reserved amount and transition to
                # UNCERTAIN_CHARGED so the consumption is never lost.
                if not self.is_valid_quota_accounting_policy(
                    quota_accounting_policy
                ):
                    # Invalid policy: conservative charge, never release.
                    consumed_amount = reservation.reserved_amount
                    terminal_status = ReservationState.UNCERTAIN_CHARGED
                elif actual_amount is None:
                    # Unknown usage: conservatively charge full reserved amount.
                    consumed_amount = reservation.reserved_amount
                    terminal_status = ReservationState.RECONCILED
                else:
                    consumed_amount = max(0, actual_amount)
                    terminal_status = ReservationState.RECONCILED

                new_consumed = usage["consumed"] + consumed_amount
                new_reserved = max(0, usage["reserved"] - reservation.reserved_amount)

                self._update_usage_tx(
                    conn,
                    reservation.provider_id,
                    reservation.model_alias,
                    reservation.quota_type,
                    reservation.window_start,
                    reservation.reservation_id,
                    new_consumed,
                    new_reserved,
                    terminal_status,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        except Exception:
            # Swallow errors: reconciliation failure must not crash inference.
            # The reservation remains ACTIVE (unresolved) so crash recovery
            # can conservatively charge it later.
            pass

    def release_reservation(self, reservation: QuotaReservation) -> None:
        """Release a reservation without consuming (for failures/timeouts).

        Decrements reserved by the reserved amount without incrementing
        consumed.

        Idempotent: releasing an already-terminal reservation is a no-op.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                usage = self._get_usage_tx(
                    conn,
                    reservation.provider_id,
                    reservation.model_alias,
                    reservation.quota_type,
                    reservation.window_start,
                    reservation.reservation_id,
                )
                if usage is None:
                    conn.rollback()
                    return

                # Idempotency: if already terminal, do nothing
                if usage["status"] != ReservationState.ACTIVE:
                    conn.rollback()
                    return

                new_reserved = max(0, usage["reserved"] - reservation.reserved_amount)

                self._update_usage_tx(
                    conn,
                    reservation.provider_id,
                    reservation.model_alias,
                    reservation.quota_type,
                    reservation.window_start,
                    reservation.reservation_id,
                    usage["consumed"],
                    new_reserved,
                    ReservationState.RELEASED,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        except Exception:
            pass

    def recover_stranded_reservations(self) -> list[str]:
        """Recover stranded ACTIVE reservations from process crashes.

        Conservatively charges the full reserved amount to consumed
        for any reservation still in ACTIVE state, since we cannot
        determine whether the provider actually processed the request.

        Returns a list of reservation_ids that were recovered.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute(
                    """SELECT usage_id, provider_id, model_alias, quota_type,
                              window_start, consumed, reserved, reservation_id
                         FROM provider_quota_usage
                         WHERE status = ?""",
                    (ReservationState.ACTIVE,),
                ).fetchall()

                recovered_ids = []
                for row in rows:
                    reservation_id = row["reservation_id"]
                    # Charge full reserved amount conservatively
                    self._update_usage_tx(
                        conn,
                        row["provider_id"],
                        row["model_alias"],
                        row["quota_type"],
                        row["window_start"],
                        row["reservation_id"],
                        row["consumed"] + row["reserved"],
                        0,
                        ReservationState.UNCERTAIN_CHARGED,
                    )
                    recovered_ids.append(reservation_id)

                conn.commit()
            except Exception:
                conn.rollback()
                raise
            return recovered_ids
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_usage(
        self,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        window_start: str,
    ) -> dict[str, Any] | None:
        """Get current usage for a provider/model/quota_type/window."""
        row = self.db.fetchone(
            """SELECT SUM(consumed) as consumed, SUM(reserved) as reserved
               FROM provider_quota_usage
               WHERE provider_id = ? AND model_alias = ?
                 AND quota_type = ? AND window_start = ?""",
            (provider_id, model_alias, quota_type, window_start),
        )
        if row is None or (row["consumed"] is None and row["reserved"] is None):
            return None
        return {
            "usage_id": None,
            "provider_id": provider_id,
            "model_alias": model_alias,
            "quota_type": quota_type,
            "consumed": row["consumed"] or 0,
            "reserved": row["reserved"] or 0,
            "window_start": window_start,
            "updated_at": None,
            "status": None,
            "reservation_id": None,
        }

    def _get_usage_tx(
        self,
        conn: sqlite3.Connection,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        window_start: str,
        reservation_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Get current usage within an active transaction."""
        if reservation_id is not None:
            cur = conn.execute(
                """SELECT * FROM provider_quota_usage
                   WHERE provider_id = ? AND model_alias = ?
                     AND quota_type = ? AND window_start = ?
                     AND reservation_id = ?""",
                (provider_id, model_alias, quota_type, window_start, reservation_id),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "usage_id": row["usage_id"],
                "provider_id": row["provider_id"],
                "model_alias": row["model_alias"],
                "quota_type": row["quota_type"],
                "consumed": row["consumed"],
                "reserved": row["reserved"],
                "window_start": row["window_start"],
                "updated_at": row["updated_at"],
                "status": row["status"],
                "reservation_id": row["reservation_id"],
            }
        else:
            cur = conn.execute(
                """SELECT SUM(consumed) as consumed, SUM(reserved) as reserved
                   FROM provider_quota_usage
                   WHERE provider_id = ? AND model_alias = ?
                     AND quota_type = ? AND window_start = ?""",
                (provider_id, model_alias, quota_type, window_start),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "usage_id": None,
                "provider_id": provider_id,
                "model_alias": model_alias,
                "quota_type": quota_type,
                "consumed": row["consumed"] or 0,
                "reserved": row["reserved"] or 0,
                "window_start": window_start,
                "updated_at": None,
                "status": None,
                "reservation_id": None,
            }

    def _insert_usage_tx(
        self,
        conn: sqlite3.Connection,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        window_start: str,
        consumed: int,
        reserved: int,
        reservation_id: str,
    ) -> None:
        """Insert a new usage record within an active transaction."""
        usage_id = f"quota-{provider_id}-{model_alias}-{quota_type}-{window_start}-{uuid.uuid4().hex[:8]}"
        conn.execute(
            """INSERT INTO provider_quota_usage
               (usage_id, provider_id, model_alias, quota_type,
                consumed, reserved, window_start, updated_at,
                status, reservation_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                usage_id,
                provider_id,
                model_alias,
                quota_type,
                consumed,
                reserved,
                window_start,
                _now(),
                ReservationState.ACTIVE,
                reservation_id,
            ),
        )

    def _update_usage_tx(
        self,
        conn: sqlite3.Connection,
        provider_id: str,
        model_alias: str,
        quota_type: str,
        window_start: str,
        reservation_id: str,
        consumed: int,
        reserved: int,
        status: str,
    ) -> None:
        """Update usage record within an active transaction."""
        conn.execute(
            """UPDATE provider_quota_usage
               SET consumed = ?, reserved = ?, updated_at = ?,
                   status = ?
               WHERE reservation_id = ?""",
            (
                consumed,
                reserved,
                _now(),
                status,
                reservation_id,
            ),
        )
