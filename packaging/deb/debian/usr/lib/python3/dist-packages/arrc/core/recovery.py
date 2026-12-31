"""Failure detection and recovery for ARRC M6.8.

Handles:
- Worker process termination (stale heartbeat → UNRESPONSIVE)
- Worker heartbeat expiration
- Orchestrator restart (recover persisted state from SQLite)
- Interrupted task execution (lease expiry → recovery decision)
- Temporary Redis failure (SQLite remains source of truth)
- Gateway/LiteLLM unavailability (bounded retries, safe failure)
- Provider timeouts (conservative: may have been dispatched)
- Resource exhaustion (defer, don't crash)
- Artifact persistence errors (record, don't silently lose)

Conservative recovery principle: when the execution outcome is uncertain
(e.g., an agent died mid-tool-call), do not blindly repeat the operation.
The recovery manager inspects task state, artifacts, and execution traces
before deciding whether a retry is safe.

Recovery decisions:
- SAFE_TO_RETRY: task can be reassigned and re-executed
- PRESERVE_COMPLETED: task already completed, do not retry
- PERMANENT_FAILURE: task failed permanently, do not retry
- UNSAFE_TO_RETRY: outcome uncertain, side effects possible, manual review needed
- RETRY_EXHAUSTED: bounded retry count exceeded
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.agent_registry import AgentRegistry, AgentStatus
from arrc.core.logging import logger
from arrc.core.observability import EventRecorder, recovery_event
from arrc.core.task import Task, TaskStatus
from arrc.core.task_lease import TaskLeaseManager, LeaseStatus
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RecoveryDecision(str, Enum):
    """Outcome of a recovery evaluation."""

    SAFE_TO_RETRY = "safe_to_retry"
    PRESERVE_COMPLETED = "preserve_completed"
    PERMANENT_FAILURE = "permanent_failure"
    UNSAFE_TO_RETRY = "unsafe_to_retry"
    RETRY_EXHAUSTED = "retry_exhausted"


class FailureCategory(str, Enum):
    """Category of failure for recovery decisions."""

    WORKER_CRASH = "worker_crash"
    HEARTBEAT_EXPIRED = "heartbeat_expired"
    TASK_TIMEOUT = "task_timeout"
    GATEWAY_UNAVAILABLE = "gateway_unavailable"
    PROVIDER_TIMEOUT = "provider_timeout"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    ARTIFACT_ERROR = "artifact_error"
    NON_RETRYABLE_ERROR = "non_retryable_error"
    UNKNOWN = "unknown"


# Non-retryable error codes: these indicate permanent failures that
# should not be automatically retried.
NON_RETRYABLE_CODES = {
    "bad_request",
    "model_not_found",
    "model_unavailable",
    "unauthorized",
    "invalid_arguments",
    "model_capability_mismatch",
    "all_models_failed",
}


@dataclass
class RecoveryRecord:
    """A single recovery decision and its rationale."""

    recovery_id: str
    task_id: str
    agent_id: Optional[str]
    decision: RecoveryDecision
    category: FailureCategory
    reason: str
    task_status_before: str
    task_status_after: str
    artifacts_preserved: list[str] = field(default_factory=list)
    retries_remaining: int = 0
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "decision": self.decision.value,
            "category": self.category.value,
            "reason": self.reason,
            "task_status_before": self.task_status_before,
            "task_status_after": self.task_status_after,
            "artifacts_preserved": self.artifacts_preserved,
            "retries_remaining": self.retries_remaining,
            "created_at": self.created_at,
        }


@dataclass
class RecoveryResult:
    """Result of evaluating recovery for a task."""

    decision: RecoveryDecision
    task: Task
    reason: str
    artifacts_preserved: list[str] = field(default_factory=list)
    retries_remaining: int = 0
    should_reassign: bool = False


class RecoveryManager:
    """Detects failures and makes conservative recovery decisions.

    Uses SQLite as the source of truth for task state, artifacts, and
    execution traces. Redis is consulted for fast heartbeat state but
    is never required for recovery.
    """

    def __init__(
        self,
        db: Database,
        registry: AgentRegistry,
        lease_manager: TaskLeaseManager,
        max_retries: int = 3,
    ) -> None:
        self.db = db
        self.registry = registry
        self.lease_manager = lease_manager
        self.max_retries = max_retries
        self._recovery_counter = 0
        # M9.2: observability event recorder.
        self._event_recorder: EventRecorder | None = (
            EventRecorder(db) if db is not None else None
        )

    # ------------------------------------------------------------------
    # Recovery evaluation
    # ------------------------------------------------------------------

    def evaluate_recovery(
        self,
        task_id: str,
        category: FailureCategory = FailureCategory.UNKNOWN,
        reason: str = "",
    ) -> RecoveryResult:
        """Evaluate whether a task is safe to recover/retry.

        Conservative: when uncertain, prefer UNSAFE_TO_RETRY over
        blindly repeating potentially side-effecting operations.
        """
        task = self._get_task(task_id)
        if task is None:
            return RecoveryResult(
                decision=RecoveryDecision.PERMANENT_FAILURE,
                task=Task(task_id=task_id, title="", description=""),
                reason=f"Task {task_id} not found",
            )

        # M9.2: recovery.started observability event.
        if self._event_recorder is not None:
            self._event_recorder.record(
                recovery_event(
                    "recovery.started",
                    task_id=task_id,
                    agent_id=task.assigned_agent_id,
                    correlation_id=task.correlation_id or "",
                    metadata={"category": category.value, "reason": reason},
                )
            )

        before_status = task.status

        # Completed tasks are terminal — never retry.
        if task.status == TaskStatus.COMPLETED:
            return self._record(
                task_id, task, category,
                RecoveryDecision.PRESERVE_COMPLETED,
                reason or "Task already completed; preserving output",
                before_status, TaskStatus.COMPLETED,
                artifacts_preserved=self._artifact_ids_for_task(task_id),
                retries_remaining=0,
            )

        # Failed or cancelled tasks are terminal — do not retry unless
        # explicitly in RETRY_PENDING (which means QA rejection with
        # bounded retries remaining).
        if task.status == TaskStatus.FAILED:
            return self._record(
                task_id, task, category,
                RecoveryDecision.PERMANENT_FAILURE,
                reason or "Task is in terminal FAILED state",
                before_status, TaskStatus.FAILED,
                retries_remaining=0,
            )
        if task.status == TaskStatus.CANCELLED:
            return self._record(
                task_id, task, category,
                RecoveryDecision.PERMANENT_FAILURE,
                reason or "Task is cancelled",
                before_status, TaskStatus.CANCELLED,
                retries_remaining=0,
            )

        # Non-retryable error codes → permanent failure.
        if category == FailureCategory.NON_RETRYABLE_ERROR:
            return self._record(
                task_id, task, category,
                RecoveryDecision.PERMANENT_FAILURE,
                reason or "Non-retryable error",
                before_status, task.status,
                retries_remaining=0,
            )

        # Check retry budget from task result/error metadata.
        retries_used = self._retries_used(task_id)
        retries_remaining = max(0, self.max_retries - retries_used)
        if retries_remaining == 0:
            return self._record(
                task_id, task, category,
                RecoveryDecision.RETRY_EXHAUSTED,
                reason or f"Retry budget exhausted (max={self.max_retries})",
                before_status, task.status,
                retries_remaining=0,
            )

        # For RUNNING/ASSIGNED tasks with an active lease: the lease
        # may still be valid. If the worker is just slow (not dead),
        # don't interrupt — return SAFE_TO_RETRY only if the lease has
        # expired or the worker is unresponsive.
        active_lease = self.lease_manager.get_active_lease_for_task(task_id)
        if task.status == TaskStatus.RUNNING and active_lease is not None:
            # Lease is still active — worker may still be working.
            # Don't preempt; mark as unsafe to avoid duplicate execution.
            return self._record(
                task_id, task, category,
                RecoveryDecision.UNSAFE_TO_RETRY,
                reason or "Task running with active lease; outcome uncertain",
                before_status, task.status,
                retries_remaining=retries_remaining,
            )

        # Lease expired or no lease: task was interrupted. Check for
        # artifacts that may have been partially created. Conservative:
        # if artifacts exist, the tool may have executed; don't blindly
        # repeat write operations.
        artifacts = self._artifact_ids_for_task(task_id)
        if artifacts and task.status in (TaskStatus.RUNNING, TaskStatus.AWAITING_REVIEW):
            # Artifacts exist — tool output may already be persisted.
            # Re-executing could duplicate side effects.
            return self._record(
                task_id, task, category,
                RecoveryDecision.UNSAFE_TO_RETRY,
                reason or (
                    f"Task interrupted with {len(artifacts)} artifact(s) "
                    "already persisted; side effects may exist"
                ),
                before_status, task.status,
                artifacts_preserved=artifacts,
                retries_remaining=retries_remaining,
            )

        # Safe to retry: no active lease, no artifacts, not terminal,
        # retries remain.
        return self._record(
            task_id, task, category,
            RecoveryDecision.SAFE_TO_RETRY,
            reason or "Task interrupted; no active lease, no artifacts, retries remain",
            before_status, TaskStatus.RETRY_PENDING,
            artifacts_preserved=artifacts,
            retries_remaining=retries_remaining - 1,
            should_reassign=True,
        )

    # ------------------------------------------------------------------
    # Orchestrator restart recovery
    # ------------------------------------------------------------------

    def recover_on_startup(self) -> list[RecoveryResult]:
        """Recover all tasks after an orchestrator restart.

        Identifies tasks that were RUNNING or ASSIGNED when the process
        terminated and evaluates each for safe recovery. Expired leases
        are marked expired. Tasks with active leases are left alone
        (the worker may still be alive in another process).

        Returns a list of recovery results.
        """
        results: list[RecoveryResult] = []

        # Expire stale leases first.
        self.lease_manager.expire_stale_leases()

        # Find tasks that were running/assigned/retry_pending.
        rows = self.db.fetchall(
            """SELECT task_id FROM tasks
               WHERE status IN ('running', 'assigned', 'retry_pending')
               ORDER BY updated_at ASC"""
        )

        for row in rows:
            task_id = row["task_id"]
            # Determine category: if there's an expired lease, the worker
            # likely crashed. Otherwise, it's an unknown interruption.
            lease = self.lease_manager.get_active_lease_for_task(task_id)
            if lease is None:
                # No active lease — task was interrupted.
                result = self.evaluate_recovery(
                    task_id,
                    category=FailureCategory.WORKER_CRASH,
                    reason="Task left running/assigned after process termination",
                )
            else:
                # Active lease exists — worker may still be alive.
                # Do not preempt; record as unsafe to retry.
                task = self._get_task(task_id)
                results.append(RecoveryResult(
                    decision=RecoveryDecision.UNSAFE_TO_RETRY,
                    task=task,
                    reason="Active lease exists; worker may still be executing",
                    retries_remaining=0,
                ))
                continue

            results.append(result)

        return results

    def recover_worker_failure(
        self,
        agent_id: str,
    ) -> list[RecoveryResult]:
        """Recover all tasks owned by a failed/unresponsive worker.

        Revokes the worker's leases and evaluates each task for safe
        recovery. Completed tasks are preserved; interrupted tasks with
        no artifacts are safe to retry; tasks with artifacts are unsafe.
        """
        results: list[RecoveryResult] = []

        # Revoke all active leases owned by this agent.
        leases = self.lease_manager.get_leases_for_owner(agent_id)
        for lease in leases:
            if lease.status == LeaseStatus.ACTIVE:
                self.lease_manager.revoke_lease(
                    lease.lease_id,
                    reason=f"Worker {agent_id} unavailable",
                )

        # Find tasks assigned to this agent that are not terminal.
        rows = self.db.fetchall(
            """SELECT task_id FROM tasks
               WHERE assigned_agent_id=? AND status NOT IN
               ('completed', 'failed', 'cancelled')
               ORDER BY updated_at ASC""",
            (agent_id,),
        )

        for row in rows:
            task_id = row["task_id"]
            result = self.evaluate_recovery(
                task_id,
                category=FailureCategory.WORKER_CRASH,
                reason=f"Worker {agent_id} failed; task interrupted",
            )
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # Recording and persistence
    # ------------------------------------------------------------------

    def _record(
        self,
        task_id: str,
        task: Task,
        category: FailureCategory,
        decision: RecoveryDecision,
        reason: str,
        status_before: TaskStatus,
        status_after: TaskStatus,
        artifacts_preserved: list[str] | None = None,
        retries_remaining: int = 0,
        should_reassign: bool = False,
    ) -> RecoveryResult:
        """Record a recovery decision and persist it."""
        self._recovery_counter += 1
        recovery_id = f"recovery-{task_id}-{self._recovery_counter}"

        record = RecoveryRecord(
            recovery_id=recovery_id,
            task_id=task_id,
            agent_id=task.assigned_agent_id,
            decision=decision,
            category=category,
            reason=reason,
            task_status_before=status_before.value,
            task_status_after=status_after.value,
            artifacts_preserved=artifacts_preserved or [],
            retries_remaining=retries_remaining,
        )

        # Persist to system_events for observability.
        self.db.execute(
            """INSERT INTO system_events
               (event_type, source, details, timestamp)
               VALUES (?, ?, ?, ?)""",
            (
                "task_recovery",
                "recovery_manager",
                json.dumps(record.to_dict()),
                _now(),
            ),
        )
        self.db.commit()

        # Also record in audit_logs.
        self.db.execute(
            """INSERT INTO audit_logs
               (correlation_id, event_type, actor, target, details)
               VALUES (?, ?, ?, ?, ?)""",
            (
                task.correlation_id or "",
                "task_recovery",
                record.agent_id or "system",
                task_id,
                json.dumps({
                    "recovery_id": recovery_id,
                    "decision": decision.value,
                    "category": category.value,
                    "reason": reason,
                    "status_before": status_before.value,
                    "status_after": status_after.value,
                }),
            ),
        )
        self.db.commit()

        # M9.2: recovery.completed observability event (decision outcome).
        if self._event_recorder is not None:
            self._event_recorder.record(
                recovery_event(
                    "recovery.completed",
                    task_id=task_id,
                    agent_id=record.agent_id,
                    correlation_id=task.correlation_id or "",
                    metadata={
                        "decision": decision.value,
                        "category": category.value,
                        "reason": reason,
                        "retries_remaining": retries_remaining,
                        "status_before": status_before.value,
                        "status_after": status_after.value,
                    },
                )
            )

        logger.info(
            "Recovery decision recorded",
            extra={
                "component": "recovery",
                "recovery_id": recovery_id,
                "task_id": task_id,
                "decision": decision.value,
                "category": category.value,
                "reason": reason,
            },
        )

        return RecoveryResult(
            decision=decision,
            task=task,
            reason=reason,
            artifacts_preserved=artifacts_preserved or [],
            retries_remaining=retries_remaining,
            should_reassign=should_reassign,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_task(self, task_id: str) -> Optional[Task]:
        row = self.db.fetchone("SELECT * FROM tasks WHERE task_id=?", (task_id,))
        if row is None:
            return None
        return Task(
            task_id=row["task_id"],
            title=row["title"],
            description=row["description"] or "",
            status=TaskStatus(row["status"]),
            priority=row["priority"],
            role_required=row["role_required"],
            model_assigned=row["model_assigned"],
            dependencies=json.loads(row["dependencies"] or "[]"),
            assigned_agent_id=row["assigned_agent_id"],
            parent_task_id=row["parent_task_id"],
            result=json.loads(row["result"]) if row["result"] else None,
            error_message=row["error_message"],
            correlation_id=row["correlation_id"] or "",
            execution_id=row["execution_id"],
            acceptance_criteria=json.loads(row["acceptance_criteria"] or "[]"),
            deliverable_refs=json.loads(row["deliverable_refs"] or "[]"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def _artifact_ids_for_task(self, task_id: str) -> list[str]:
        rows = self.db.fetchall(
            "SELECT artifact_id FROM artifacts WHERE task_id=?",
            (task_id,),
        )
        return [row["artifact_id"] for row in rows]

    def _retries_used(self, task_id: str) -> int:
        """Count recovery attempts for this task from system_events."""
        rows = self.db.fetchall(
            """SELECT COUNT(*) as cnt FROM system_events
               WHERE event_type='task_recovery'
               AND details LIKE ?""",
            (f'%"task_id": "{task_id}"%',),
        )
        if rows:
            return rows[0]["cnt"]
        return 0
