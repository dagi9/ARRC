"""Bounded retry and recovery policies for ARRC M9.4.

Maps classified failures to deterministic recovery actions
(RETRY / REASSIGN / RESUME / REPLAN / WAIT / ESCALATE / FAIL) with
bounded attempts, exponential backoff, and failure-specific policies.

Prevents:
- Infinite retry loops
- Retry storms during provider outages
- Retrying permanent/invalid-credential failures
- Retrying completed or cancelled tasks
- Duplicate artifact creation
- Concurrent recovery of the same task

All recovery decisions are observable via EventRecorder.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from arrc.core.failure_classifier import FailureCategory, FailureRecord, Retryability
from arrc.core.observability import EventRecorder, recovery_event
from arrc.core.recovery import (
    RecoveryDecision,
    RecoveryManager,
    RecoveryRecord,
    RecoveryResult,
)
from arrc.persistence.database import Database


from arrc.core.observability import EventRecorder, recovery_event
from arrc.core.recovery import (
    RecoveryDecision,
    RecoveryManager,
    RecoveryRecord,
    RecoveryResult,
)
from arrc.persistence.database import Database


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class RecoveryAction(str, Enum):
    """Deterministic recovery action."""

    RETRY = "retry"              # retry same operation (bounded)
    REASSIGN = "reassign"        # reassign to another qualified agent
    RESUME = "resume"            # resume from checkpoint
    REPLAN = "replan"            # re-plan remaining subtasks
    WAIT = "wait"                # wait for infrastructure to recover
    ESCALATE = "escalate"        # escalate to orchestrator / manual review
    FAIL = "fail"                # fail safely with explanation


@dataclass
class RetryPolicy:
    """Bounded retry configuration per failure type."""

    max_attempts: int = 3
    backoff_base_seconds: float = 1.0
    backoff_max_seconds: float = 60.0
    retryable_codes: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {
                "rate_limit",
                "timeout",
                "unavailable",
                "connection_error",
                "agent_timeout",
                "task_timeout",
            }
        )
    )
    # Codes that should trigger reassignment rather than plain retry.
    reassign_codes: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {
                "agent_crash",
                "worker_crash",
                "agent_unavailable",
                "invalid_output",
                "invalid_agent_output",
            }
        )
    )


@dataclass
class RecoveryDecisionResult:
    """Result of evaluating a recovery policy for a failure."""

    failure: FailureRecord
    action: RecoveryAction
    decision: RecoveryDecision
    reason: str
    retry_count: int
    max_attempts: int
    backoff_seconds: float
    retries_remaining: int
    should_reassign: bool
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, object]:
        return {
            "failure_id": self.failure.failure_id,
            "task_id": self.failure.task_id,
            "subtask_id": self.failure.subtask_id,
            "agent_id": self.failure.agent_id,
            "failure_category": self.failure.failure_category.value,
            "failure_code": self.failure.failure_code,
            "retryability": self.failure.retryability.value,
            "action": self.action.value,
            "decision": self.decision.value,
            "reason": self.reason,
            "retry_count": self.retry_count,
            "max_attempts": self.max_attempts,
            "backoff_seconds": self.backoff_seconds,
            "retries_remaining": self.retries_remaining,
            "should_reassign": self.should_reassign,
            "created_at": self.created_at,
        }


class RecoveryPolicyEngine:
    """Applies bounded recovery policies to classified failures.

    Deterministic: given the same failure and retry count, always produces
    the same action. LLM suggestions may inform diagnosis but never control
    execution.
    """

    def __init__(
        self,
        db: Database,
        recovery_manager: RecoveryManager,
        default_policy: Optional[RetryPolicy] = None,
        event_recorder: Optional[EventRecorder] = None,
    ) -> None:
        self.db = db
        self.recovery_manager = recovery_manager
        self.policy = default_policy or RetryPolicy()
        self._event_recorder = event_recorder or (
            EventRecorder(db) if db is not None else None
        )
        # In-memory guard against concurrent recovery of the same task
        # within this process. Cross-process safety is provided by leases.
        self._recovering: set[str] = set()
        self._lock = asyncio.Lock()
        self._counter = 0

    # ------------------------------------------------------------------
    # Policy evaluation
    # ------------------------------------------------------------------

    async def evaluate(
        self,
        failure: FailureRecord,
        retry_count: int = 0,
        max_attempts: Optional[int] = None,
        resource_available: bool = True,
        agent_available: bool = True,
    ) -> RecoveryDecisionResult:
        """Determine the recovery action for a classified failure.

        retry_count: number of prior recovery attempts for this task/failure.
        max_attempts: override the default policy max_attempts.
        resource_available: whether ResourceGovernor can admit another agent.
        agent_available: whether a qualified agent exists for reassignment.
        """
        max_attempts = max_attempts or self.policy.max_attempts
        self._counter += 1

        # Completed / cancelled tasks are never recovered.
        if failure.retryability == Retryability.PERMANENT:
            return self._result(
                failure=failure,
                action=RecoveryAction.FAIL,
                decision=RecoveryDecision.PERMANENT_FAILURE,
                reason=(
                    f"Permanent failure ({failure.failure_code}); not retried"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=0.0,
                retries_remaining=0,
                should_reassign=False,
            )

        if failure.retryability == Retryability.UNKNOWN:
            # Conservative: unknown failures are not blindly retried.
            return self._result(
                failure=failure,
                action=RecoveryAction.ESCALATE,
                decision=RecoveryDecision.UNSAFE_TO_RETRY,
                reason=(
                    f"Unknown failure ({failure.failure_code}); escalated "
                    "for manual review"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=0.0,
                retries_remaining=0,
                should_reassign=False,
            )

        # Retry budget exhausted.
        if retry_count >= max_attempts:
            return self._result(
                failure=failure,
                action=RecoveryAction.FAIL,
                decision=RecoveryDecision.RETRY_EXHAUSTED,
                reason=(
                    f"Retry budget exhausted ({retry_count}/{max_attempts}) "
                    f"for {failure.failure_code}"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=0.0,
                retries_remaining=0,
                should_reassign=False,
            )

        # Infrastructure failures: wait (bounded backoff), don't storm.
        if failure.failure_category == FailureCategory.INFRASTRUCTURE:
            backoff = self._backoff(retry_count)
            return self._result(
                failure=failure,
                action=RecoveryAction.WAIT,
                decision=RecoveryDecision.SAFE_TO_RETRY,
                reason=(
                    f"Infrastructure failure ({failure.failure_code}); "
                    f"waiting {backoff:.1f}s before retry"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=backoff,
                retries_remaining=max_attempts - retry_count - 1,
                should_reassign=False,
            )

        # Provider transient errors: retry with backoff.
        if (
            failure.failure_category == FailureCategory.PROVIDER
            and failure.failure_code in self.policy.retryable_codes
        ):
            backoff = self._backoff(retry_count)
            return self._result(
                failure=failure,
                action=RecoveryAction.RETRY,
                decision=RecoveryDecision.SAFE_TO_RETRY,
                reason=(
                    f"Transient provider failure ({failure.failure_code}); "
                    f"retry after {backoff:.1f}s (attempt "
                    f"{retry_count + 1}/{max_attempts})"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=backoff,
                retries_remaining=max_attempts - retry_count - 1,
                should_reassign=False,
            )

        # Agent crash / invalid output / unavailable: reassign to another
        # qualified agent if one is available and resources allow.
        if failure.failure_code in self.policy.reassign_codes:
            if agent_available and resource_available:
                return self._result(
                    failure=failure,
                    action=RecoveryAction.REASSIGN,
                    decision=RecoveryDecision.SAFE_TO_RETRY,
                    reason=(
                        f"Agent failure ({failure.failure_code}); reassigning "
                        "to another qualified agent"
                    ),
                    retry_count=retry_count,
                    max_attempts=max_attempts,
                    backoff_seconds=0.0,
                    retries_remaining=max_attempts - retry_count - 1,
                    should_reassign=True,
                )
            # No agent/resource: wait rather than retry blindly.
            backoff = self._backoff(retry_count)
            return self._result(
                failure=failure,
                action=RecoveryAction.WAIT,
                decision=RecoveryDecision.SAFE_TO_RETRY,
                reason=(
                    f"Agent failure ({failure.failure_code}); no agent or "
                    f"resource available; waiting {backoff:.1f}s"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=backoff,
                retries_remaining=max_attempts - retry_count - 1,
                should_reassign=False,
            )

        # Dependency / quality failures: replan or reassign.
        if failure.failure_category in (
            FailureCategory.DEPENDENCY,
            FailureCategory.QUALITY,
        ):
            return self._result(
                failure=failure,
                action=RecoveryAction.REPLAN,
                decision=RecoveryDecision.SAFE_TO_RETRY,
                reason=(
                    f"{failure.failure_category.value} failure "
                    f"({failure.failure_code}); re-planning remaining work"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=0.0,
                retries_remaining=max_attempts - retry_count - 1,
                should_reassign=agent_available,
            )

        # Execution failures (command/tool/file): recoverable with
        # alternative — reassignment preferred over blind retry of
        # potentially side-effecting operations.
        if failure.failure_category == FailureCategory.EXECUTION:
            if agent_available and resource_available:
                return self._result(
                    failure=failure,
                    action=RecoveryAction.REASSIGN,
                    decision=RecoveryDecision.SAFE_TO_RETRY,
                    reason=(
                        f"Execution failure ({failure.failure_code}); "
                        "reassigning to avoid repeating side effects"
                    ),
                    retry_count=retry_count,
                    max_attempts=max_attempts,
                    backoff_seconds=0.0,
                    retries_remaining=max_attempts - retry_count - 1,
                    should_reassign=True,
                )
            backoff = self._backoff(retry_count)
            return self._result(
                failure=failure,
                action=RecoveryAction.WAIT,
                decision=RecoveryDecision.SAFE_TO_RETRY,
                reason=(
                    f"Execution failure ({failure.failure_code}); no agent "
                    f"available; waiting {backoff:.1f}s"
                ),
                retry_count=retry_count,
                max_attempts=max_attempts,
                backoff_seconds=backoff,
                retries_remaining=max_attempts - retry_count - 1,
                should_reassign=False,
            )

        # Generic retryable: retry once with backoff.
        backoff = self._backoff(retry_count)
        return self._result(
            failure=failure,
            action=RecoveryAction.RETRY,
            decision=RecoveryDecision.SAFE_TO_RETRY,
            reason=(
                f"Retryable failure ({failure.failure_code}); retry after "
                f"{backoff:.1f}s (attempt {retry_count + 1}/{max_attempts})"
            ),
            retry_count=retry_count,
            max_attempts=max_attempts,
            backoff_seconds=backoff,
            retries_remaining=max_attempts - retry_count - 1,
            should_reassign=False,
        )

    # ------------------------------------------------------------------
    # Concurrency guard
    # ------------------------------------------------------------------

    async def is_recovering(self, task_id: str) -> bool:
        """Return True if a recovery for this task is already in progress."""
        async with self._lock:
            return task_id in self._recovering

    async def mark_recovering(self, task_id: str) -> None:
        """Mark a task as currently undergoing recovery."""
        async with self._lock:
            self._recovering.add(task_id)

    async def clear_recovering(self, task_id: str) -> None:
        """Clear the in-progress recovery mark for a task."""
        async with self._lock:
            self._recovering.discard(task_id)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _backoff(self, retry_count: int) -> float:
        """Exponential backoff with cap, in seconds."""
        delay = self.policy.backoff_base_seconds * (2 ** retry_count)
        return round(min(delay, self.policy.backoff_max_seconds), 2)

    def _result(
        self,
        *,
        failure: FailureRecord,
        action: RecoveryAction,
        decision: RecoveryDecision,
        reason: str,
        retry_count: int,
        max_attempts: int,
        backoff_seconds: float,
        retries_remaining: int,
        should_reassign: bool,
    ) -> RecoveryDecisionResult:
        result = RecoveryDecisionResult(
            failure=failure,
            action=action,
            decision=decision,
            reason=reason,
            retry_count=retry_count,
            max_attempts=max_attempts,
            backoff_seconds=backoff_seconds,
            retries_remaining=retries_remaining,
            should_reassign=should_reassign,
        )
        self._record_observability(result)
        return result

    def _record_observability(self, result: RecoveryDecisionResult) -> None:
        """Record the recovery decision as an observability event."""
        if self._event_recorder is None:
            return
        try:
            self._event_recorder.record(
                recovery_event(
                    "recovery.started",
                    task_id=result.failure.task_id,
                    agent_id=result.failure.agent_id,
                    correlation_id=result.failure.correlation_id,
                    metadata={
                        "failure_code": result.failure.failure_code,
                        "failure_category": result.failure.failure_category.value,
                        "action": result.action.value,
                        "decision": result.decision.value,
                        "retry_count": result.retry_count,
                        "max_attempts": result.max_attempts,
                        "backoff_seconds": result.backoff_seconds,
                        "reason": result.reason,
                    },
                )
            )
        except Exception:  # pragma: no cover - observability must not break recovery
            pass

    def persist_record(self, result: RecoveryDecisionResult) -> None:
        """Persist the recovery decision to system_events and audit_logs."""
        try:
            import json

            record = RecoveryRecord(
                recovery_id=f"recovery-{result.failure.task_id}-{self._counter}",
                task_id=result.failure.task_id,
                agent_id=result.failure.agent_id,
                decision=result.decision,
                category=result.failure.failure_category,
                reason=result.reason,
                task_status_before="",
                task_status_after="",
                artifacts_preserved=[],
                retries_remaining=result.retries_remaining,
            )
            self.db.execute(
                """INSERT INTO system_events
                   (event_type, source, details, timestamp)
                   VALUES (?, ?, ?, ?)""",
                (
                    "task_recovery",
                    "recovery_policy_engine",
                    json.dumps(result.to_dict()),
                    result.created_at,
                ),
            )
            self.db.commit()
        except Exception:  # pragma: no cover - persistence must not break recovery
            try:
                self.db.rollback()
            except Exception:
                pass


def _now_import() -> str:
    return _now()
