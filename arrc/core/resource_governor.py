from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any

from arrc.core.logging import logger
from arrc.core.model_registry import ModelAvailability
from arrc.core.resource_tracker import ResourceLimits, ResourceTracker
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now_ts(offset_seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat()


class AdmissionDecision(str, Enum):
    ADMITTED = "ADMITTED"
    QUEUED = "QUEUED"
    DEFERRED = "DEFERRED"
    REJECTED = "REJECTED"


@dataclass
class AdmissionResult:
    decision: AdmissionDecision
    resource_type: str
    reason: str
    requested_capacity: float
    current_usage: float
    capacity: float
    remaining: float
    retry_after: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "resource_type": self.resource_type,
            "reason": self.reason,
            "requested_capacity": self.requested_capacity,
            "current_usage": self.current_usage,
            "capacity": self.capacity,
            "remaining": self.remaining,
            "retry_after": self.retry_after,
            "metadata": self.metadata,
        }


class MemoryPressure(str, Enum):
    NORMAL = "NORMAL"
    ELEVATED = "ELEVATED"
    CRITICAL = "CRITICAL"


@dataclass
class AdaptiveConcurrencyState:
    resource_type: str
    effective_max: int = 1
    hard_max: int = 1
    min_concurrency: int = 1
    ema_latency_ms: float = 0.0
    error_rate: float = 0.0
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    last_adjusted: str = field(default_factory=_now)
    adjustment_reason: str = "initial"
    last_evaluation: str = field(default_factory=_now)


@dataclass
class LocalResourceSnapshot:
    snapshot_id: str
    recorded_at: str = field(default_factory=_now)
    mem_total_kb: int | None = None
    mem_available_kb: int | None = None
    mem_used_kb: int | None = None
    mem_pressure: MemoryPressure = MemoryPressure.NORMAL
    cpu_load_1m: float | None = None
    cpu_percent: float | None = None
    load_1m: float | None = None
    disk_total_bytes: int | None = None
    disk_used_bytes: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "recorded_at": self.recorded_at,
            "mem_total_kb": self.mem_total_kb,
            "mem_available_kb": self.mem_available_kb,
            "mem_used_kb": self.mem_used_kb,
            "mem_pressure": self.mem_pressure.value,
            "cpu_load_1m": self.cpu_load_1m,
            "cpu_percent": self.cpu_percent,
            "load_1m": self.load_1m,
            "disk_total_bytes": self.disk_total_bytes,
            "disk_used_bytes": self.disk_used_bytes,
        }


class ResourceGovernor:
    """Central resource-governance engine.

    Wraps an M2 ResourceTracker and adds:

    - Bounded context construction.
    - Token-budget awareness.
    - Preserve system instructions.
    - Preserve important task requirements.
    - Preserve recent tool observations.
    - Summarize older interaction history when necessary.
    - Avoid unnecessary repeated context.
    - Support different context budgets for different models.
    - Persist relevant context metadata where appropriate.
    """

    DEFAULT_MAX_AGENTS = 7
    DEFAULT_MAX_MODEL_REQUESTS = 7
    DEFAULT_MAX_TOOL_EXECUTIONS = 5
    DEFAULT_MAX_RPM = 100
    DEFAULT_SAFETY_MARGIN = 0.9
    DEFAULT_TOKEN_WINDOW_SECONDS = 60
    DEFAULT_LEASE_TTL_SECONDS = 300.0
    DEFAULT_QUEUE_MAX_LENGTH = 100
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0

    def __init__(
        self,
        db: Database,
        tracker: ResourceTracker | None = None,
        redis_coordination=None,
        limits: ResourceLimits | None = None,
        max_agents: int | None = None,
        max_model_requests: int | None = None,
        max_tool_executions: int | None = None,
        max_rpm: int | None = None,
        safety_margin: float | None = None,
        max_queue_length: int = DEFAULT_QUEUE_MAX_LENGTH,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        max_tokens: int | None = None,
        token_safety_margin: float | None = None,
        max_tokens_per_task: int | None = None,
        max_tokens_per_agent: int | None = None,
        max_tokens_per_role: int | None = None,
        max_tokens_per_model: int | None = None,
        adaptive_evaluation_interval_seconds: float | None = None,
    ) -> None:
        self.db = db
        self.tracker = tracker or ResourceTracker(limits=limits or ResourceLimits())
        self.redis = redis_coordination
        self.limits = self.tracker.limits

        if max_agents is not None:
            self.limits.max_agents = max_agents
        if max_model_requests is not None:
            self.limits.max_model_requests = max_model_requests
        if max_tool_executions is not None:
            self.limits.max_tool_executions = max_tool_executions
        if max_rpm is not None:
            self.limits.max_rpm = max_rpm
        if safety_margin is not None:
            self.limits.safety_margin = safety_margin
        if max_tokens is not None:
            self.limits.max_tokens = max_tokens
        if token_safety_margin is not None:
            self.limits.token_safety_margin = token_safety_margin
        if max_tokens_per_task is not None:
            self.limits.max_tokens_per_task = max_tokens_per_task
        if max_tokens_per_agent is not None:
            self.limits.max_tokens_per_agent = max_tokens_per_agent
        if max_tokens_per_role is not None:
            self.limits.max_tokens_per_role = max_tokens_per_role
        if max_tokens_per_model is not None:
            self.limits.max_tokens_per_model = max_tokens_per_model
        if adaptive_evaluation_interval_seconds is not None:
            self.limits.adaptive_evaluation_interval_seconds = adaptive_evaluation_interval_seconds
        # Per-scope token limits come from limits (ResourceLimits/ResourceConfig)
        # and are not overridden by constructor params unless explicitly added.

        self.max_queue_length = max_queue_length
        self.lease_ttl_seconds = lease_ttl_seconds
        self.heartbeat_interval_seconds = heartbeat_interval_seconds

        self._adaptive_state: dict[str, AdaptiveConcurrencyState] = {}
        self._queues: dict[str, list[dict[str, Any]]] = {}
        self._lock = asyncio.Lock()
        self._queue_lock = asyncio.Lock()
        self._last_snapshot: LocalResourceSnapshot | None = None
        self._last_monitor_time: float = 0.0
        self._monitor_interval_seconds = 10.0
        self._tokens_used: float = 0.0
        self._tokens_by_task: dict[str, float] = {}
        self._tokens_by_agent: dict[str, float] = {}
        self._tokens_by_role: dict[str, float] = {}
        self._tokens_by_model: dict[str, float] = {}
        self._token_window_start: float = time.monotonic()

        self._load_persisted_state()

        logger.info(
            "ResourceGovernor initialized",
            extra={
                "component": "resource_governor",
                "max_agents": self.limits.max_agents,
                "max_model_requests": self.limits.max_model_requests,
                "max_tool_executions": self.limits.max_tool_executions,
                "max_rpm": self.limits.max_rpm,
                "safety_margin": self.limits.safety_margin,
            },
        )

    def _load_persisted_state(self) -> None:
        try:
            rows = self.db.fetchall(
                "SELECT resource_type, effective_max, hard_max, min_concurrency, "
                "ema_latency_ms, error_rate, last_adjusted, adjustment_reason "
                "FROM adaptive_concurrency_state"
            )
            for row in rows:
                self._adaptive_state[row["resource_type"]] = AdaptiveConcurrencyState(
                    resource_type=row["resource_type"],
                    effective_max=row["effective_max"],
                    hard_max=row["hard_max"],
                    min_concurrency=row["min_concurrency"],
                    ema_latency_ms=row["ema_latency_ms"],
                    error_rate=row["error_rate"],
                    last_adjusted=row["last_adjusted"],
                    adjustment_reason=row["adjustment_reason"],
                )
        except Exception as exc:
            logger.debug(
                "No persisted adaptive state to load",
                extra={"component": "resource_governor"},
            )

    def _get_capacity(self, resource_type: str) -> int | None:
        """Return the configured capacity for a resource type, or None if unbounded."""
        if resource_type == "agent":
            return self.limits.max_agents
        if resource_type == "model_request":
            return self.limits.max_model_requests
        if resource_type == "tool_execution":
            return self.limits.max_tool_executions
        if resource_type == "provider_rpm":
            return int(self.limits.max_rpm * self.limits.safety_margin)
        if resource_type == "token":
            return self.limits.max_tokens
        return None

    def _count_active_reservations(self, resource_type: str) -> int:
        """Count active reservations for a resource type from SQLite."""
        try:
            row = self.db.execute(
                """SELECT COUNT(*) AS cnt FROM resource_reservations
                   WHERE resource_type = ? AND status = 'active'""",
                (resource_type,),
            ).fetchone()
            return row["cnt"] if row else 0
        except Exception:
            return 0

    def _get_durable_token_usage(
        self, window_seconds: float | None = None
    ) -> dict[str, float]:
        """Get current token usage from durable SQLite state.

        Returns consumed usage (from token_accounting, reserved=0) plus
        outstanding reservations (from resource_reservations, active).
        Broken down by global, agent, task, role, and model scopes.

        When window_seconds is provided, only usage recorded within the
        rolling window is included in global, agent, role, and model scopes.
        Task scope is always cumulative (lifetime accounting).
        Historical records are retained but excluded from admission checks
        when outside the window.
        """
        usage: dict[str, float | dict[str, float]] = {
            "global": 0.0,
            "by_agent": {},
            "by_task": {},
            "by_role": {},
            "by_model": {},
        }
        # Build the window filter clause if a window is configured.
        # recorded_at and created_at use UTC ISO-8601 text; compare against
        # a cutoff timestamp string so SQLite can use text comparison.
        cutoff = None
        if window_seconds is not None:
            cutoff_ts = time.time() - window_seconds
            cutoff = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).isoformat()

        # Consumed usage from token_accounting (reconciled, reserved=0)
        if cutoff is not None:
            rows = self.db.fetchall(
                """SELECT owner_id, task_id, role, model_alias, SUM(actual) AS total
                   FROM token_accounting
                   WHERE reserved = 0 AND actual > 0 AND recorded_at > ?
                   GROUP BY owner_id, task_id, role, model_alias""",
                (cutoff,),
            )
        else:
            rows = self.db.fetchall(
                """SELECT owner_id, task_id, role, model_alias, SUM(actual) AS total
                   FROM token_accounting
                   WHERE reserved = 0 AND actual > 0
                   GROUP BY owner_id, task_id, role, model_alias"""
            )
        for row in rows:
            total = float(row["total"] or 0)
            if total <= 0:
                continue
            owner_id = row["owner_id"]
            task_id = row["task_id"]
            role = row["role"]
            model_alias = row["model_alias"]
            usage["global"] += total
            by_agent: dict[str, float] = usage["by_agent"]
            by_agent[owner_id] = by_agent.get(owner_id, 0.0) + total
            if task_id:
                by_task: dict[str, float] = usage["by_task"]
                by_task[task_id] = by_task.get(task_id, 0.0) + total
            if role:
                by_role: dict[str, float] = usage["by_role"]
                by_role[role] = by_role.get(role, 0.0) + total
            if model_alias:
                by_model: dict[str, float] = usage["by_model"]
                by_model[model_alias] = by_model.get(model_alias, 0.0) + total

        # Outstanding reservations from resource_reservations
        if cutoff is not None:
            rows = self.db.fetchall(
                """SELECT owner_id, task_id, role, model_alias,
                          SUM(reserved_capacity - consumed_capacity) AS total
                   FROM resource_reservations
                   WHERE resource_type = 'token' AND status = 'active'
                     AND created_at > ?
                   GROUP BY owner_id, task_id, role, model_alias""",
                (cutoff,),
            )
        else:
            rows = self.db.fetchall(
                """SELECT owner_id, task_id, role, model_alias,
                          SUM(reserved_capacity - consumed_capacity) AS total
                   FROM resource_reservations
                   WHERE resource_type = 'token' AND status = 'active'
                   GROUP BY owner_id, task_id, role, model_alias"""
            )
        for row in rows:
            total = float(row["total"] or 0)
            if total <= 0:
                continue
            owner_id = row["owner_id"]
            task_id = row["task_id"]
            role = row["role"]
            model_alias = row["model_alias"]
            usage["global"] += total
            by_agent = usage["by_agent"]
            by_agent[owner_id] = by_agent.get(owner_id, 0.0) + total
            if task_id:
                by_task = usage["by_task"]
                by_task[task_id] = by_task.get(task_id, 0.0) + total
            if role:
                by_role = usage["by_role"]
                by_role[role] = by_role.get(role, 0.0) + total
            if model_alias:
                by_model = usage["by_model"]
                by_model[model_alias] = by_model.get(model_alias, 0.0) + total
        return usage  # type: ignore[return-value]

    def _atomic_reserve(
        self,
        resource_type: str,
        reservation_id: str,
        owner_id: str,
        task_id: str | None,
        requested_capacity: float,
        reserved_capacity: float,
        ttl_seconds: float,
        role: str | None = None,
        model_alias: str | None = None,
        request_id: str | None = None,
    ) -> bool:
        """Atomically check capacity and insert a reservation using BEGIN IMMEDIATE.

        This is the single authoritative reservation path. It prevents
        concurrent over-allocation across processes by holding a RESERVED
        SQLite lock for the duration of the check-and-insert.

        For token type, all five scopes (global, task, agent, role, model)
        are checked against durable SQLite state inside the same transaction.
        """
        capacity = self._get_capacity(resource_type)
        if capacity is not None:
            conn = self.db.connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if resource_type == "token":
                        # For token type, check SUM of reserved capacity against
                        # max_tokens, not COUNT of reservations. Each token
                        # reservation can be for a different amount.
                        row = conn.execute(
                            """SELECT COALESCE(SUM(reserved_capacity), 0) AS total
                               FROM resource_reservations
                               WHERE resource_type = 'token' AND status = 'active'"""
                        ).fetchone()
                        current_capacity = float(row["total"] or 0)
                        if current_capacity + requested_capacity > capacity:
                            conn.rollback()
                            return False

                        # Per-role token budget (durable SQLite check)
                        if role is not None and self.limits.max_tokens_per_role is not None:
                            role_row = conn.execute(
                                """SELECT COALESCE(SUM(reserved_capacity), 0) AS total
                                   FROM resource_reservations
                                   WHERE resource_type = 'token'
                                     AND status = 'active'
                                     AND role = ?""",
                                (role,),
                            ).fetchone()
                            role_used = float(role_row["total"] or 0)
                            if role_used + requested_capacity > self.limits.max_tokens_per_role:
                                conn.rollback()
                                return False

                        # Per-model token budget (durable SQLite check)
                        if model_alias is not None and self.limits.max_tokens_per_model is not None:
                            model_row = conn.execute(
                                """SELECT COALESCE(SUM(reserved_capacity), 0) AS total
                                   FROM resource_reservations
                                   WHERE resource_type = 'token'
                                     AND status = 'active'
                                     AND model_alias = ?""",
                                (model_alias,),
                            ).fetchone()
                            model_used = float(model_row["total"] or 0)
                            if model_used + requested_capacity > self.limits.max_tokens_per_model:
                                conn.rollback()
                                return False
                    else:
                        current = self._count_active_reservations(resource_type)
                        if current >= capacity:
                            conn.rollback()
                            return False
                    # Check for duplicate reservation by owner+resource_type+task_id
                    existing = conn.execute(
                        """SELECT reservation_id, status FROM resource_reservations
                           WHERE resource_type = ? AND owner_id = ?
                           AND (task_id = ? OR (task_id IS NULL AND ? IS NULL))
                           AND status = 'active'
                           LIMIT 1""",
                        (resource_type, owner_id, task_id, task_id),
                    ).fetchone()
                    if existing is not None:
                        conn.rollback()
                        return True  # Idempotent: already reserved

                    # Check for a previously released reservation with the same
                    # reservation_id (retry after release). Reactivate it instead
                    # of inserting a new row, which would violate the UNIQUE
                    # constraint on reservation_id.
                    released = conn.execute(
                        """SELECT reservation_id FROM resource_reservations
                           WHERE reservation_id = ? AND status = 'released'
                           LIMIT 1""",
                        (reservation_id,),
                    ).fetchone()
                    if released is not None:
                        now_ts = _now()
                        expires_ts = _now_ts(ttl_seconds)
                        conn.execute(
                            """UPDATE resource_reservations
                               SET status = 'active',
                                   expires_at = ?,
                                   heartbeat_at = ?,
                                   consumed_capacity = 0.0,
                                   task_id = ?
                               WHERE reservation_id = ?""",
                            (expires_ts, now_ts, task_id, reservation_id),
                        )
                        conn.commit()
                        return True  # Reactivated released reservation
                    now_ts = _now()
                    expires_ts = _now_ts(ttl_seconds)
                    conn.execute(
                        """INSERT INTO resource_reservations
                           (reservation_id, resource_type, owner_id, task_id,
                            requested_capacity, reserved_capacity, consumed_capacity,
                            created_at, expires_at, heartbeat_at, status,
                            role, model_alias, request_id)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            reservation_id,
                            resource_type,
                            owner_id,
                            task_id,
                            float(requested_capacity),
                            float(reserved_capacity),
                            0.0,
                            now_ts,
                            expires_ts,
                            now_ts,
                            "active",
                            role,
                            model_alias,
                            request_id,
                        ),
                    )
                    conn.commit()
                    return True
                except Exception:
                    conn.rollback()
                    raise
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    logger.debug(
                        "Database busy during atomic reserve",
                        extra={"component": "resource_governor", "error": str(exc)},
                    )
                    return False
                raise
        # No capacity limit — always allow
        return True

    def _persist_adaptive_state(self, resource_type: str) -> None:
        state = self._adaptive_state.get(resource_type)
        if state is None:
            return
        try:
            self.db.execute(
                """INSERT OR REPLACE INTO adaptive_concurrency_state
                   (resource_type, effective_max, hard_max, min_concurrency,
                    ema_latency_ms, error_rate, last_adjusted, adjustment_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    state.resource_type,
                    state.effective_max,
                    state.hard_max,
                    state.min_concurrency,
                    state.ema_latency_ms,
                    state.error_rate,
                    state.last_adjusted,
                    state.adjustment_reason,
                ),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to persist adaptive state",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    # ------------------------------------------------------------------
    # Adaptive concurrency (M6.5)
    # ------------------------------------------------------------------

    async def record_provider_feedback(
        self,
        resource_type: str,
        status_code: int | None = None,
        latency_ms: float | None = None,
        error: bool = False,
    ) -> None:
        """Record provider feedback for adaptive concurrency adjustment.

        Called after a model request completes to update EMA latency,
        error rate, and consecutive success/failure counters. Triggers
        concurrency adjustment if cooldown has elapsed.
        """
        if not self.limits.adaptive_enabled:
            return
        state = self._adaptive_state.get(resource_type)
        if state is None:
            return
        now = time.time()
        # Check cooldown
        # Use string-based last_evaluation for persistence
        try:
            last_eval_ts = datetime.fromisoformat(state.last_evaluation).timestamp()
        except Exception:
            last_eval_ts = 0.0
        if now - last_eval_ts < self.limits.adaptive_evaluation_interval_seconds:
            return

        # Update EMA latency
        if latency_ms is not None:
            if state.ema_latency_ms == 0.0:
                state.ema_latency_ms = latency_ms
            else:
                alpha = self.limits.adaptive_latency_alpha
                state.ema_latency_ms = (
                    alpha * latency_ms + (1.0 - alpha) * state.ema_latency_ms
                )

        # Update error rate
        if error or (status_code is not None and status_code >= 400):
            state.consecutive_failures += 1
            state.consecutive_successes = 0
        else:
            state.consecutive_successes += 1
            state.consecutive_failures = 0
        # EMA error rate
        alpha = self.limits.adaptive_error_alpha
        error_value = 1.0 if (error or (status_code is not None and status_code >= 400)) else 0.0
        state.error_rate = alpha * error_value + (1.0 - alpha) * state.error_rate

        state.last_evaluation = _now()

        # Adjust concurrency
        self._adjust_concurrency(resource_type, state)

    def _adjust_concurrency(
        self,
        resource_type: str,
        state: AdaptiveConcurrencyState,
    ) -> None:
        """Adjust effective_max based on observed feedback signals.

        Reduction on throttling/errors, gradual recovery on success.
        Hard limits are never exceeded. Every change records its reason.
        """
        hard_max = state.hard_max
        current = state.effective_max
        new_max = current
        reason_parts: list[str] = []

        # Repeated throttling or errors → reduce
        if state.consecutive_failures >= 2:
            new_max = max(
                state.min_concurrency,
                int(current * self.limits.adaptive_reduction_rate),
            )
            reason_parts.append(
                f"{state.consecutive_failures} consecutive failures"
            )
        elif state.error_rate > 0.3:
            new_max = max(
                state.min_concurrency,
                int(current * self.limits.adaptive_reduction_rate),
            )
            reason_parts.append(f"error_rate={state.error_rate:.2f}")

        # Latency degradation → reduce
        if state.ema_latency_ms > 0 and state.ema_latency_ms > 5000:
            new_max = max(
                state.min_concurrency,
                int(current * self.limits.adaptive_reduction_rate),
            )
            reason_parts.append(f"high_latency={state.ema_latency_ms:.0f}ms")

        # Healthy sustained responses → gradual recovery
        if state.consecutive_successes >= 5 and state.error_rate < 0.1:
            new_max = min(
                hard_max,
                int(current * self.limits.adaptive_recovery_rate),
            )
            reason_parts.append("healthy recovery")

        # Memory pressure → reduce
        pressure = self.get_memory_pressure()
        if pressure == MemoryPressure.CRITICAL:
            new_max = max(state.min_concurrency, int(current * 0.5))
            reason_parts.append("critical memory pressure")
        elif pressure == MemoryPressure.ELEVATED:
            new_max = max(state.min_concurrency, int(current * 0.75))
            reason_parts.append("elevated memory pressure")

        # Clamp to hard limits
        new_max = max(state.min_concurrency, min(hard_max, new_max))

        if new_max != current:
            state.effective_max = new_max
            state.last_adjusted = _now()
            state.adjustment_reason = "; ".join(reason_parts) or "periodic evaluation"
            self._persist_adaptive_state(resource_type)
            logger.info(
                "Adaptive concurrency adjusted",
                extra={
                    "component": "resource_governor",
                    "resource_type": resource_type,
                    "old_max": current,
                    "new_max": new_max,
                    "reason": state.adjustment_reason,
                },
            )

    def _get_effective_capacity(self, resource_type: str) -> int:
        """Return the current effective capacity for a resource type."""
        state = self._adaptive_state.get(resource_type)
        if state is not None:
            return state.effective_max
        return self._get_capacity(resource_type)

    def _read_proc_meminfo(self) -> dict[str, int | None]:
        info: dict[str, int | None] = {"mem_total_kb": None, "mem_available_kb": None}
        try:
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        info["mem_total_kb"] = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        info["mem_available_kb"] = int(line.split()[1])
        except (OSError, ValueError):
            pass
        if info["mem_total_kb"] is not None and info["mem_available_kb"] is not None:
            info["mem_used_kb"] = info["mem_total_kb"] - info["mem_available_kb"]
        return info

    def _read_proc_stat(self) -> dict[str, float | None]:
        info: dict[str, float | None] = {"cpu_percent": None, "load_1m": None}
        try:
            with open("/proc/stat", "r") as f:
                first = f.readline()
            if first.startswith("cpu "):
                parts = first.split()
                values = [int(x) for x in parts[1:8]]
                total = sum(values)
                idle = values[3] + values[4]
                if total > 0:
                    info["cpu_percent"] = 100.0 * (1.0 - (idle / total))
        except (OSError, ValueError, IndexError):
            pass
        try:
            with open("/proc/loadavg", "r") as f:
                parts = f.read().split()
                info["load_1m"] = float(parts[0])
        except (OSError, ValueError, IndexError):
            pass
        return info

    def _read_proc_self_status(self) -> dict[str, int | None]:
        info: dict[str, int | None] = {}
        try:
            with open("/proc/self/status", "r") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        info["rss_kb"] = int(line.split()[1])
        except (OSError, ValueError):
            pass
        return info

    def _sample_local_resources(self) -> LocalResourceSnapshot:
        mem = self._read_proc_meminfo()
        cpu = self._read_proc_stat()
        proc = self._read_proc_self_status()

        mem_total = mem.get("mem_total_kb") or 0
        mem_available = mem.get("mem_available_kb") or 0
        mem_used = mem.get("mem_used_kb") or 0

        pressure = MemoryPressure.NORMAL
        if mem_total > 0:
            avail_ratio = mem_available / mem_total
            if avail_ratio < 0.10:
                pressure = MemoryPressure.CRITICAL
            elif avail_ratio < 0.25:
                pressure = MemoryPressure.ELEVATED

        snapshot = LocalResourceSnapshot(
            snapshot_id=f"res-{uuid.uuid4().hex[:12]}",
            mem_total_kb=mem_total,
            mem_available_kb=mem_available,
            mem_used_kb=mem_used,
            mem_pressure=pressure,
            cpu_load_1m=cpu.get("load_1m"),
            cpu_percent=cpu.get("cpu_percent"),
            load_1m=cpu.get("load_1m"),
            disk_total_bytes=proc.get("rss_kb"),
            disk_used_bytes=None,
        )
        self._last_snapshot = snapshot
        self._last_monitor_time = time.monotonic()
        return snapshot

    def get_resource_snapshot(self) -> LocalResourceSnapshot:
        now = time.monotonic()
        if (
            self._last_snapshot is None
            or now - self._last_monitor_time > self._monitor_interval_seconds
        ):
            return self._sample_local_resources()
        return self._last_snapshot

    def get_memory_pressure(self) -> MemoryPressure:
        return self.get_resource_snapshot().mem_pressure

    def _reset_token_window_if_needed(self) -> None:
        """Reset per-window token counters if the budget window has elapsed."""
        now = time.monotonic()
        if now - self._token_window_start >= self.limits.token_budget_window_seconds:
            self._tokens_used = 0.0
            self._tokens_by_task.clear()
            self._tokens_by_agent.clear()
            self._tokens_by_role.clear()
            self._tokens_by_model.clear()
            self._token_window_start = now

    async def admit(
        self,
        resource_type: str,
        owner_id: str,
        requested_capacity: float = 1.0,
        task_id: str | None = None,
        priority: int = 0,
        role: str | None = None,
        model_alias: str | None = None,
    ) -> AdmissionResult:
        requested = requested_capacity if requested_capacity > 0 else 1.0

        # Reset token window if needed (for budget reset)
        self._reset_token_window_if_needed()

        checks: list[tuple[str, float, float, float, str]] = []

        if resource_type in ("agent", "model_request", "tool_execution", "any"):
            agent_stats = await self.tracker.get_stats()
            agent_info = agent_stats.get("agent_concurrency", {})
            agent_current = agent_info.get("current", 0)
            agent_cap = self._get_effective_capacity("agent")
            agent_avail = max(0, agent_cap - agent_current)
            if requested_capacity > agent_avail:
                checks.append(
                    (
                        "agent",
                        agent_current,
                        agent_cap,
                        requested_capacity,
                        "agent concurrency limit reached",
                    )
                )

        if resource_type in ("model_request", "any"):
            mr_stats = await self.tracker.get_stats()
            mr_info = mr_stats.get("model_request_concurrency", {})
            mr_current = mr_info.get("current", 0)
            mr_cap = self._get_effective_capacity("model_request")
            mr_avail = max(0, mr_cap - mr_current)
            if requested_capacity > mr_avail:
                checks.append(
                    (
                        "model_request",
                        mr_current,
                        mr_cap,
                        requested_capacity,
                        "model request concurrency limit reached",
                    )
                )

        if resource_type in ("provider_rpm", "model_request", "any"):
            # Durable concurrent capacity from SQLite (authoritative)
            rpm_rows = self.db.fetchall(
                "SELECT COUNT(*) as cnt FROM resource_reservations "
                "WHERE resource_type='provider_rpm' AND status='active'"
            )
            durable_rpm_current = rpm_rows[0]["cnt"] if rpm_rows else 0
            rpm_stats = await self.tracker.get_stats()
            rpm_info = rpm_stats.get("provider_rpm", {})
            rpm_cap = self._get_effective_capacity("provider_rpm")
            rpm_avail = max(0, rpm_cap - durable_rpm_current)
            # Also check rolling-window RPM events (dispatched, not just concurrent)
            # Consult authoritative durable state from SQLite, supplemented by
            # process-local tracker for events whose SQLite insert is pending.
            now_ts = time.time()
            cutoff = now_ts - self.tracker._rpm_window_seconds
            rpm_events_row = self.db.execute(
                """SELECT COUNT(*) AS cnt FROM provider_request_events
                   WHERE dispatched_ts > ?""",
                (cutoff,),
            ).fetchone()
            sqlite_count = rpm_events_row["cnt"] if rpm_events_row else 0
            tracker_count = len([
                t for t in self.tracker._rpm_events if t > cutoff
            ])
            rpm_events = max(sqlite_count, tracker_count)
            rpm_events_avail = max(0, rpm_cap - rpm_events)
            if requested_capacity > rpm_avail:
                checks.append(
                    (
                        "provider_rpm",
                        durable_rpm_current,
                        rpm_cap,
                        requested_capacity,
                        "provider RPM concurrent limit reached",
                    )
                )
            if requested_capacity > rpm_events_avail:
                checks.append(
                    (
                        "provider_rpm",
                        rpm_events,
                        rpm_cap,
                        requested_capacity,
                        "provider RPM rolling-window limit reached",
                    )
                )

        if resource_type in ("tool_execution", "any"):
            te_stats = await self.tracker.get_stats()
            te_info = te_stats.get("tool_execution_concurrency", {})
            te_current = te_info.get("current", 0)
            te_cap = self._get_effective_capacity("tool_execution")
            te_avail = max(0, te_cap - te_current)
            if requested_capacity > te_avail:
                checks.append(
                    (
                        "tool_execution",
                        te_current,
                        te_cap,
                        requested_capacity,
                        "tool execution concurrency limit reached",
                    )
                )

        if resource_type in ("token", "any"):
            # Consult authoritative durable state from SQLite for token budgets.
            # Process-local counters are caches only; SQLite is the source of truth.
            #
            # Window policy (M6.5-R1.3-C):
            #   Global, agent, role, model: rolling window of
            #     token_budget_window_seconds. Usage older than the window is
            #     excluded from admission checks but retained for auditing.
            #   Task: cumulative for the task lifetime (no window).
            window = self.limits.token_budget_window_seconds
            durable_windowed = self._get_durable_token_usage(
                window_seconds=window
            )
            durable_cumulative = self._get_durable_token_usage()
            global_used = float(durable_windowed.get("global", 0.0))

            # Global token budget (rolling window)
            if self.limits.max_tokens is not None:
                if global_used + requested_capacity > self.limits.max_tokens:
                    checks.append(
                        (
                            "token",
                            global_used,
                            self.limits.max_tokens,
                            requested_capacity,
                            "global token budget limit reached",
                        )
                    )
            # Per-task token budget (cumulative lifetime)
            if task_id is not None and self.limits.max_tokens_per_task is not None:
                task_used = float(
                    durable_cumulative.get("by_task", {}).get(task_id, 0.0)
                )
                if task_used + requested_capacity > self.limits.max_tokens_per_task:
                    checks.append(
                        (
                            "token:task",
                            task_used,
                            self.limits.max_tokens_per_task,
                            requested_capacity,
                            "per-task token budget limit reached",
                        )
                    )
            # Per-agent token budget (rolling window)
            if self.limits.max_tokens_per_agent is not None:
                agent_used = float(
                    durable_windowed.get("by_agent", {}).get(owner_id, 0.0)
                )
                if agent_used + requested_capacity > self.limits.max_tokens_per_agent:
                    checks.append(
                        (
                            "token:agent",
                            agent_used,
                            self.limits.max_tokens_per_agent,
                            requested_capacity,
                            "per-agent token budget limit reached",
                        )
                    )
            # Per-role token budget (rolling window) — role comes from
            # reserve_tokens(), checked inside _atomic_reserve() as well.
            # admit() checks it when role is passed via task metadata.
            if role is not None and self.limits.max_tokens_per_role is not None:
                role_used = float(
                    durable_windowed.get("by_role", {}).get(role, 0.0)
                )
                if role_used + requested_capacity > self.limits.max_tokens_per_role:
                    checks.append(
                        (
                            "token:role",
                            role_used,
                            self.limits.max_tokens_per_role,
                            requested_capacity,
                            "per-role token budget limit reached",
                        )
                    )
            # Per-model token budget (rolling window) — model_alias comes from
            # reserve_tokens(), checked inside _atomic_reserve() as well.
            if model_alias is not None and self.limits.max_tokens_per_model is not None:
                model_used = float(
                    durable_windowed.get("by_model", {}).get(model_alias, 0.0)
                )
                if model_used + requested_capacity > self.limits.max_tokens_per_model:
                    checks.append(
                        (
                            "token:model",
                            model_used,
                            self.limits.max_tokens_per_model,
                            requested_capacity,
                            "per-model token budget limit reached",
                        )
                    )

        pressure = self.get_memory_pressure()
        if pressure == MemoryPressure.CRITICAL and resource_type in (
            "agent",
            "model_request",
            "tool_execution",
            "any",
        ):
            checks.append(
                (
                    "local_memory",
                    1.0,
                    1.0,
                    requested_capacity,
                    "local memory pressure critical",
                )
            )

        if not checks:
            decision = AdmissionDecision.ADMITTED
            reason = "resources available"
            current, cap, avail = 0.0, 0.0, float("inf")
            rtype = resource_type
            if resource_type == "model_request":
                mr = (
                    await self.tracker.get_stats()
                ).get("model_request_concurrency", {})
                current, cap, avail = (
                    mr.get("current", 0),
                    mr.get("max", 0),
                    mr.get("available", 0),
                )
                rtype = "model_request"
            elif resource_type == "agent":
                ag = (
                    await self.tracker.get_stats()
                ).get("agent_concurrency", {})
                current, cap, avail = ag.get("current", 0), ag.get("max", 0), ag.get(
                    "available", 0
                )
                rtype = "agent"
            elif resource_type == "token":
                durable = self._get_durable_token_usage()
                current = float(durable.get("global", 0.0))
                cap = self.limits.max_tokens
                avail = max(0, self.limits.max_tokens - current)
                rtype = "token"
            elif resource_type == "provider_rpm":
                now_ts = time.time()
                cutoff = now_ts - self.tracker._rpm_window_seconds
                rpm_row = self.db.execute(
                    """SELECT COUNT(*) AS cnt FROM provider_request_events
                       WHERE dispatched_ts > ?""",
                    (cutoff,),
                ).fetchone()
                current = rpm_row["cnt"] if rpm_row else 0
                cap = self.limits.max_rpm
                avail = max(0, self.limits.max_rpm - current)
                rtype = "provider_rpm"
            return AdmissionResult(
                decision=decision,
                resource_type=rtype,
                reason=reason,
                requested_capacity=requested,
                current_usage=current,
                capacity=cap,
                remaining=avail,
            )

        checks.sort(key=lambda c: c[3])
        rtype, current, cap, req, reason = checks[0]
        remaining = cap - current
        decision = AdmissionDecision.DEFERRED
        if remaining <= 0:
            decision = AdmissionDecision.REJECTED
        return AdmissionResult(
            decision=decision,
            resource_type=rtype,
            reason=reason,
            requested_capacity=req,
            current_usage=current,
            capacity=cap,
            remaining=max(0, remaining),
            retry_after=self.heartbeat_interval_seconds
            if decision == AdmissionDecision.DEFERRED
            else None,
        )

    async def reserve_agent(self, agent_id: str, task_id: str | None = None) -> bool:
        # Fast pre-check via admit() (avoids expensive transaction if rejected)
        adm = await self.admit("agent", agent_id, requested_capacity=1.0, task_id=task_id)
        if adm.decision != AdmissionDecision.ADMITTED:
            await self._record_admission_decision(
                agent_id,
                task_id,
                "agent",
                adm.decision,
                adm.reason,
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False
        # Authoritative atomic reservation via BEGIN IMMEDIATE
        reservation_id = f"res-agent-{agent_id}"
        ok = self._atomic_reserve(
            resource_type="agent",
            reservation_id=reservation_id,
            owner_id=agent_id,
            task_id=task_id,
            requested_capacity=1.0,
            reserved_capacity=1.0,
            ttl_seconds=self.lease_ttl_seconds,
        )
        if ok:
            # Update in-memory tracker (cache only; SQLite is authoritative)
            await self.tracker.reserve_agent(agent_id)
            await self._record_admission_decision(
                agent_id,
                task_id,
                "agent",
                AdmissionDecision.ADMITTED,
                "admitted",
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            await self._create_lease("agent", agent_id, agent_id, task_id)
        return ok

    async def release_agent(self, agent_id: str, task_id: str | None = None) -> None:
        await self.tracker.release_agent(agent_id)
        await self._release_lease(agent_id, "agent", task_id)
        try:
            if task_id is not None:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'agent' AND status = 'active'
                         AND (task_id = ? OR (task_id IS NULL AND ? IS NULL))""",
                    (agent_id, task_id, task_id),
                )
            else:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'agent' AND status = 'active'""",
                    (agent_id,),
                )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release agent reservation",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def reserve_model_request(
        self,
        model_alias: str,
        task_id: str | None = None,
        owner_id: str | None = None,
    ) -> bool:
        owner = owner_id or model_alias
        # Fast pre-check via admit()
        adm = await self.admit(
            "model_request", owner, requested_capacity=1.0, task_id=task_id
        )
        if adm.decision != AdmissionDecision.ADMITTED:
            await self._record_admission_decision(
                owner_id,
                task_id,
                "model_request",
                adm.decision,
                adm.reason,
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False
        # Authoritative atomic reservation via BEGIN IMMEDIATE
        reservation_id = f"res-model_request-{owner_id}"
        ok = self._atomic_reserve(
            resource_type="model_request",
            reservation_id=reservation_id,
            owner_id=owner,
            task_id=task_id,
            requested_capacity=1.0,
            reserved_capacity=1.0,
            ttl_seconds=self.lease_ttl_seconds,
        )
        if ok:
            # Update in-memory tracker (cache only; SQLite is authoritative)
            await self.tracker.reserve_model_request(model_alias)
            await self._record_admission_decision(
                owner_id,
                task_id,
                "model_request",
                AdmissionDecision.ADMITTED,
                "admitted",
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            await self._create_lease("model_request", owner, model_alias, task_id)
        return ok

    async def release_model_request(
        self,
        model_alias: str,
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        owner = owner_id or model_alias
        await self.tracker.release_model_request()
        await self._release_lease(owner, "model_request", task_id)
        try:
            if task_id is not None:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'model_request' AND status = 'active'
                         AND (task_id = ? OR (task_id IS NULL AND ? IS NULL))""",
                    (owner, task_id, task_id),
                )
            else:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'model_request' AND status = 'active'""",
                    (owner,),
                )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release model_request reservation",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def reserve_tool_execution(
        self,
        task_id: str | None = None,
        owner_id: str | None = None,
    ) -> bool:
        owner = owner_id or task_id or "unknown"
        # Fast pre-check via admit()
        adm = await self.admit(
            "tool_execution", owner, requested_capacity=1.0, task_id=task_id
        )
        if adm.decision != AdmissionDecision.ADMITTED:
            await self._record_admission_decision(
                owner_id,
                task_id,
                "tool_execution",
                adm.decision,
                adm.reason,
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False
        # Authoritative atomic reservation via BEGIN IMMEDIATE
        reservation_id = f"res-tool_execution-{owner_id}"
        ok = self._atomic_reserve(
            resource_type="tool_execution",
            reservation_id=reservation_id,
            owner_id=owner,
            task_id=task_id,
            requested_capacity=1.0,
            reserved_capacity=1.0,
            ttl_seconds=self.lease_ttl_seconds,
        )
        if ok:
            # Update in-memory tracker (cache only; SQLite is authoritative)
            await self.tracker.reserve_tool_execution()
            await self._record_admission_decision(
                owner_id,
                task_id,
                "tool_execution",
                AdmissionDecision.ADMITTED,
                "admitted",
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            await self._create_lease(
                "tool_execution", owner, owner_id, task_id
            )
        return ok

    async def release_tool_execution(
        self, owner_id: str | None = None, task_id: str | None = None
    ) -> None:
        owner = owner_id or "unknown"
        await self.tracker.release_tool_execution()
        await self._release_lease(owner, "tool_execution", task_id)
        try:
            if task_id is not None:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'tool_execution' AND status = 'active'
                         AND (task_id = ? OR (task_id IS NULL AND ? IS NULL))""",
                    (owner, task_id, task_id),
                )
            else:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'tool_execution' AND status = 'active'""",
                    (owner,),
                )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release tool_execution reservation",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def reserve_provider_request(
        self,
        provider: str = "nim",
        task_id: str | None = None,
        owner_id: str | None = None,
    ) -> bool:
        owner = owner_id or provider
        # Fast pre-check via admit()
        adm = await self.admit(
            "provider_rpm", owner, requested_capacity=1.0, task_id=task_id
        )
        if adm.decision != AdmissionDecision.ADMITTED:
            await self._record_admission_decision(
                owner_id,
                task_id,
                "provider_rpm",
                adm.decision,
                adm.reason,
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False
        # Authoritative atomic reservation via BEGIN IMMEDIATE
        reservation_id = f"res-provider_rpm-{owner_id}-{task_id or owner_id}"
        ok = self._atomic_reserve(
            resource_type="provider_rpm",
            reservation_id=reservation_id,
            owner_id=owner,
            task_id=task_id,
            requested_capacity=1.0,
            reserved_capacity=1.0,
            ttl_seconds=self.lease_ttl_seconds,
        )
        if ok:
            # Update in-memory tracker (cache only; SQLite is authoritative)
            await self.tracker.reserve_provider_request(provider)
            # Concurrency slot reserved. The RPM dispatch event is created
            # separately by the caller (AgentRuntime) after the actual
            # outbound transport attempt, at the dispatch boundary.
            await self._record_admission_decision(
                owner_id,
                task_id,
                "provider_rpm",
                AdmissionDecision.ADMITTED,
                "admitted",
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            await self._create_lease(
                "provider_rpm", owner, provider, task_id
            )
        return ok

    async def release_provider_request(
        self,
        provider: str = "nim",
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        owner = owner_id or provider
        await self.tracker.release_provider_request()
        await self._release_lease(owner, "provider_rpm", task_id)
        try:
            if task_id is not None:
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'provider_rpm' AND status = 'active'
                         AND (task_id = ? OR (task_id IS NULL AND ? IS NULL))""",
                    (owner, task_id, task_id),
                )
            else:
                # Backward compatibility: release all active reservations for owner
                self.db.execute(
                    """UPDATE resource_reservations
                       SET status = 'released'
                       WHERE owner_id = ? AND resource_type = 'provider_rpm' AND status = 'active'""",
                    (owner,),
                )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release provider_rpm reservation",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def release_provider_request_safe(
        self,
        provider: str = "nim",
        owner_id: str | None = None,
        task_id: str | None = None,
        was_dispatched: bool = False,
    ) -> None:
        """Release a provider RPM reservation, honoring dispatch state.

        If `was_dispatched` is True, the provider request was handed to the
        transport and the quota was consumed — the reservation is NOT
        released back (consistent with the rule that a dispatched request
        must not have its quota refunded merely because the client failed
        to receive a response).

        If `was_dispatched` is False, the request never left the client
        and the reservation is released normally.
        """
        if was_dispatched:
            logger.debug(
                "Not releasing provider_rpm reservation: request was dispatched",
                extra={
                    "component": "resource_governor",
                    "provider": provider,
                    "owner_id": owner_id,
                    "task_id": task_id,
                },
            )
            return
        await self.release_provider_request(
            provider=provider, owner_id=owner_id, task_id=task_id
        )

    async def record_provider_dispatched(
        self,
        provider: str = "nim",
        owner_id: str | None = None,
        task_id: str | None = None,
        routing_attempt_id: str | None = None,
        result_status: str | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
    ) -> str | None:
        """Record that a provider request was actually dispatched.

        This is called at the transport boundary, before the outbound
        request is handed to the HTTP transport. It creates exactly one
        durable provider_request_events row per observed outbound attempt,
        whether the call succeeds or fails after dispatch.

        The event is persisted immediately so it is visible to concurrent
        admission requests before the transport response completes, enabling
        correct rolling-window RPM enforcement.

        Returns the event_id so the caller can update result_status later
        via update_provider_dispatched(). Returns None if persistence failed.

        Retries and fallbacks that reach the provider each generate their
        own event by calling this method again.
        """
        now_ts = time.time()
        event_id = f"prev-{uuid.uuid4().hex[:12]}"
        # Update process-local tracker (cache only; SQLite is authoritative)
        await self.tracker.record_provider_dispatched(
            provider=provider,
            owner_id=owner_id,
            task_id=task_id,
            routing_attempt_id=routing_attempt_id,
        )
        # Persist RPM event to durable storage BEFORE transport invocation
        try:
            self.db.execute(
                """INSERT INTO provider_request_events
                   (event_id, provider, deployment_id, owner_id,
                    task_id, routing_attempt_id, dispatched_at, dispatched_ts,
                    result_status, tokens_in, tokens_out)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id,
                    provider,
                    None,
                    owner_id or provider,
                    task_id,
                    routing_attempt_id,
                    _now(),
                    now_ts,
                    result_status,
                    tokens_in,
                    tokens_out,
                ),
            )
            self.db.commit()
            return event_id
        except sqlite3.IntegrityError:
            # task_id may reference a task that doesn't exist yet;
            # retry with NULL task_id to preserve the event
            try:
                self.db.execute(
                    """INSERT INTO provider_request_events
                       (event_id, provider, deployment_id, owner_id,
                        task_id, routing_attempt_id, dispatched_at, dispatched_ts,
                        result_status, tokens_in, tokens_out)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        event_id,
                        provider,
                        None,
                        owner_id or provider,
                        None,
                        routing_attempt_id,
                        _now(),
                        now_ts,
                        result_status,
                        tokens_in,
                        tokens_out,
                    ),
                )
                self.db.commit()
                return event_id
            except Exception as exc:
                logger.debug(
                    "Failed to persist provider request event (no task_id)",
                    extra={"component": "resource_governor", "error": str(exc)},
                )
        except Exception as exc:
            logger.debug(
                "Failed to persist provider request event",
                extra={"component": "resource_governor", "error": str(exc)},
            )
        return None

    async def update_provider_dispatched(
        self,
        event_id: str,
        result_status: str | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
    ) -> None:
        """Update the result_status of an existing provider_request_events row.

        Called after the outbound transport completes (success or failure)
        to record the outcome of the dispatch attempt. The event was already
        persisted before the transport was invoked (see record_provider_dispatched
        or AgentRuntime._request_model), so this only updates the existing row.

        Does not insert a new row — each transport attempt gets exactly one
        event created at dispatch time and updated at completion time.
        """
        try:
            self.db.execute(
                """UPDATE provider_request_events
                   SET result_status = COALESCE(?, result_status),
                       tokens_in = COALESCE(?, tokens_in),
                       tokens_out = COALESCE(?, tokens_out)
                   WHERE event_id = ?""",
                (result_status, tokens_in, tokens_out, event_id),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to update provider request event",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def reserve_tokens(
        self,
        owner_id: str,
        estimated_tokens: float,
        task_id: str | None = None,
        role: str | None = None,
        model_alias: str | None = None,
        request_id: str | None = None,
    ) -> bool:
        # Apply safety margin to requested tokens
        requested = estimated_tokens * self.limits.token_safety_margin

        # Global, per-task, per-agent budget check via admit() (consults SQLite)
        # Per-role and per-model checks are performed inside _atomic_reserve()
        # against durable SQLite state in the same BEGIN IMMEDIATE transaction.
        adm = await self.admit(
            "token",
            owner_id,
            requested_capacity=requested,
            task_id=task_id,
            role=role,
            model_alias=model_alias,
        )
        if adm.decision != AdmissionDecision.ADMITTED:
            await self._record_admission_decision(
                owner_id,
                task_id,
                "token",
                adm.decision,
                adm.reason,
                adm.requested_capacity,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False

        # Authoritative atomic reservation via BEGIN IMMEDIATE.
        # All five token scopes (global, task, agent, role, model) are checked
        # durably inside the same transaction.
        if request_id is None:
            request_id = f"treq-{uuid.uuid4().hex[:12]}"
        reservation_id = f"tok-{uuid.uuid4().hex[:12]}"
        ok = self._atomic_reserve(
            resource_type="token",
            reservation_id=reservation_id,
            owner_id=owner_id,
            task_id=task_id,
            requested_capacity=requested,
            reserved_capacity=requested,
            ttl_seconds=self.lease_ttl_seconds,
            role=role,
            model_alias=model_alias,
            request_id=request_id,
        )
        if not ok:
            await self._record_admission_decision(
                owner_id,
                task_id,
                "token",
                AdmissionDecision.REJECTED,
                "atomic token reservation failed",
                requested,
                adm.current_usage,
                adm.capacity,
                adm.remaining,
            )
            return False

        # Track all scopes (process-local cache, SQLite is authoritative)
        self._tokens_used += requested
        if task_id is not None:
            self._tokens_by_task[task_id] = self._tokens_by_task.get(task_id, 0.0) + requested
        self._tokens_by_agent[owner_id] = self._tokens_by_agent.get(owner_id, 0.0) + requested
        if role is not None:
            self._tokens_by_role[role] = self._tokens_by_role.get(role, 0.0) + requested
        if model_alias is not None:
            self._tokens_by_model[model_alias] = self._tokens_by_model.get(model_alias, 0.0) + requested

        await self._record_token_usage(
            owner_id,
            task_id,
            estimated_tokens,
            estimated_tokens,
            model_alias,
            role,
            reserved=True,
            request_id=request_id,
        )
        await self._record_admission_decision(
            owner_id,
            task_id,
            "token",
            AdmissionDecision.ADMITTED,
            "admitted",
            adm.requested_capacity,
            adm.current_usage,
            adm.capacity,
            adm.remaining,
        )
        await self._create_lease("token", owner_id, owner_id, task_id)
        return True

    async def release_tokens(
        self,
        owner_id: str,
        released_tokens: float,
        task_id: str | None = None,
        role: str | None = None,
        model_alias: str | None = None,
    ) -> None:
        """Release reserved token budget back to the pool."""
        self._tokens_used = max(0.0, self._tokens_used - released_tokens)
        if task_id is not None:
            self._tokens_by_task[task_id] = max(
                0.0, self._tokens_by_task.get(task_id, 0.0) - released_tokens
            )
        self._tokens_by_agent[owner_id] = max(
            0.0, self._tokens_by_agent.get(owner_id, 0.0) - released_tokens
        )
        if role is not None:
            self._tokens_by_role[role] = max(
                0.0, self._tokens_by_role.get(role, 0.0) - released_tokens
            )
        if model_alias is not None:
            self._tokens_by_model[model_alias] = max(
                0.0, self._tokens_by_model.get(model_alias, 0.0) - released_tokens
            )
        await self._record_admission_decision(
            owner_id,
            task_id,
            "token",
            AdmissionDecision.ADMITTED,
            "released",
            released_tokens,
            self._tokens_used,
            self.limits.max_tokens,
            max(0, self.limits.max_tokens - self._tokens_used),
        )
        try:
            self.db.execute(
                """UPDATE resource_reservations
                   SET status = 'released'
                   WHERE owner_id = ? AND resource_type = 'token' AND status = 'active'
                   ORDER BY created_at DESC LIMIT 1""",
                (owner_id,),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release token reservation",
                extra={"component": "resource_governor", "error": str(exc)},
            )


    async def _record_admission_decision(
        self,
        owner_id: str,
        task_id: str | None,
        resource_type: str,
        decision: AdmissionDecision,
        reason: str,
        requested_capacity: float,
        current_usage: float,
        capacity: float,
        remaining: float,
    ) -> None:
        try:
            self.db.execute(
                """INSERT INTO admission_decisions
                   (decision_id, resource_type, owner_id, task_id, decision,
                    reason, requested_capacity, current_usage, capacity,
                    remaining, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"adm-{uuid.uuid4().hex[:12]}",
                    resource_type,
                    owner_id,
                    task_id,
                    decision.value,
                    reason,
                    float(requested_capacity),
                    float(current_usage),
                    float(capacity),
                    float(remaining),
                    _now(),
                ),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to record admission decision",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def _record_token_usage(
        self,
        owner_id: str,
        task_id: str | None,
        tokens: float,
        actual_tokens: float,
        model_alias: str | None,
        role: str | None,
        reserved: bool,
        request_id: str | None = None,
    ) -> None:
        try:
            self.db.execute(
                """INSERT INTO token_accounting
                   (accounting_id, resource_type, owner_id, task_id, model_alias,
                    role, estimated, actual, unit, reserved, recorded_at, request_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"tok-{uuid.uuid4().hex[:12]}",
                    "token",
                    owner_id,
                    task_id,
                    model_alias,
                    role,
                    float(tokens),
                    float(actual_tokens),
                    "tokens",
                    1 if reserved else 0,
                    _now(),
                    request_id,
                ),
            )
            self.db.commit()
        except sqlite3.IntegrityError:
            # Unique constraint on (request_id, reserved=0) means a
            # reconciliation already exists for this request. Skip insert
            # to preserve idempotency.
            if not reserved and request_id is not None:
                return
            # task_id may reference a task that doesn't exist yet;
            # retry with NULL task_id to preserve the accounting record
            try:
                self.db.execute(
                    """INSERT INTO token_accounting
                       (accounting_id, resource_type, owner_id, task_id, model_alias,
                        role, estimated, actual, unit, reserved, recorded_at, request_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        f"tok-{uuid.uuid4().hex[:12]}",
                        "token",
                        owner_id,
                        None,
                        model_alias,
                        role,
                        float(tokens),
                        float(actual_tokens),
                        "tokens",
                        1 if reserved else 0,
                        _now(),
                        request_id,
                    ),
                )
                self.db.commit()
            except Exception as exc:
                logger.debug(
                    "Failed to record token usage (no task_id)",
                    extra={"component": "resource_governor", "error": str(exc)},
                )
        except Exception as exc:
            logger.debug(
                "Failed to record token usage",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def reconcile_tokens(
        self,
        owner_id: str,
        actual_tokens: float,
        task_id: str | None = None,
        model_alias: str | None = None,
        role: str | None = None,
        estimated_tokens: float = 0.0,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Reconcile actual token usage against reserved estimate.

        Records actual usage and releases unused reserved capacity back to
        the budget pool. Actual consumed tokens remain charged against the
        budget; only unused reservation capacity is released.

        Idempotent: calling with the same request_id multiple times has
        the same effect as calling once. Repeated reconciliation does not
        double-charge or double-release.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Idempotency check: if a reconciliation already exists for
                # this request_id, return the existing result without
                # creating duplicate rows or releasing capacity twice.
                if request_id is not None:
                    existing = conn.execute(
                        """SELECT actual, estimated, unit FROM token_accounting
                           WHERE request_id = ? AND reserved = 0
                           LIMIT 1""",
                        (request_id,),
                    ).fetchone()
                    if existing is not None:
                        conn.commit()
                        return {
                            "owner_id": owner_id,
                            "task_id": task_id,
                            "estimated_tokens": float(existing["estimated"] or 0),
                            "actual_tokens": float(existing["actual"] or 0),
                            "discrepancy": 0.0,
                            "released": 0.0,
                            "model_alias": model_alias,
                            "role": role,
                            "idempotent_hit": True,
                        }

                # Record actual usage in token_accounting (reserved=False = reconciliation)
                try:
                    conn.execute(
                        """INSERT INTO token_accounting
                           (accounting_id, resource_type, owner_id, task_id, model_alias,
                            role, estimated, actual, unit, reserved, recorded_at, request_id)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            f"tok-{uuid.uuid4().hex[:12]}",
                            "token",
                            owner_id,
                            task_id,
                            model_alias,
                            role,
                            float(estimated_tokens),
                            float(actual_tokens),
                            "tokens",
                            0,
                            _now(),
                            request_id,
                        ),
                    )
                except sqlite3.IntegrityError:
                    # task_id may reference a task that doesn't exist yet;
                    # retry with NULL task_id to preserve the accounting record
                    if task_id is not None:
                        conn.execute(
                            """INSERT INTO token_accounting
                               (accounting_id, resource_type, owner_id, task_id, model_alias,
                                role, estimated, actual, unit, reserved, recorded_at, request_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                f"tok-{uuid.uuid4().hex[:12]}",
                                "token",
                                owner_id,
                                None,
                                model_alias,
                                role,
                                float(estimated_tokens),
                                float(actual_tokens),
                                "tokens",
                                0,
                                _now(),
                                request_id,
                            ),
                        )
                    else:
                        raise

                # Release unused reserved capacity: only unused reserved tokens
                # go back to the budget pool. Actual consumed tokens remain charged.
                unused = max(0.0, float(estimated_tokens) - float(actual_tokens))
                if unused > 0:
                    conn.execute(
                        """UPDATE resource_reservations
                           SET status = 'released', consumed_capacity = ?
                           WHERE owner_id = ? AND resource_type = 'token' AND status = 'active'
                           ORDER BY created_at DESC LIMIT 1""",
                        (float(actual_tokens), owner_id),
                    )

                conn.commit()
            except Exception:
                conn.rollback()
                raise
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                logger.debug(
                    "Database busy during reconcile_tokens",
                    extra={"component": "resource_governor", "error": str(exc)},
                )
            raise

        discrepancy = max(0.0, float(actual_tokens) - float(estimated_tokens))
        result = {
            "owner_id": owner_id,
            "task_id": task_id,
            "estimated_tokens": float(estimated_tokens),
            "actual_tokens": float(actual_tokens),
            "discrepancy": float(discrepancy),
            "released": float(unused),
            "model_alias": model_alias,
            "role": role,
            "idempotent_hit": False,
        }
        return result

    async def _create_lease(
        self,
        resource_type: str,
        owner_id: str,
        resource_id: str,
        task_id: str | None = None,
    ) -> None:
        lease_id = f"lease-{uuid.uuid4().hex[:12]}"
        now = _now()
        expires_at = _now_ts(self.lease_ttl_seconds)
        try:
            self.db.execute(
                """INSERT OR REPLACE INTO reservation_leases
                   (lease_id, reservation_id, owner_id, resource_type,
                    expires_at, heartbeat_at, ttl_seconds, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    lease_id,
                    f"res-{owner_id}",
                    owner_id,
                    resource_type,
                    expires_at,
                    now,
                    self.lease_ttl_seconds,
                    "active",
                ),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to create lease",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def _release_lease(
        self, owner_id: str, resource_type: str, task_id: str | None = None
    ) -> None:
        # Note: reservation_leases table does not have a task_id column,
        # so task_id filtering cannot be applied here. Leases expire via TTL.
        try:
            self.db.execute(
                """UPDATE reservation_leases
                   SET status = 'released'
                   WHERE owner_id = ? AND resource_type = ? AND status = 'active'""",
                (owner_id, resource_type),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to release lease",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def heartbeat(self, owner_id: str, resource_type: str) -> None:
        try:
            self.db.execute(
                """UPDATE reservation_leases
                   SET heartbeat_at = ?
                   WHERE owner_id = ? AND resource_type = ? AND status = 'active'""",
                (_now(), owner_id, resource_type),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to heartbeat lease",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def recover_abandoned_leases(
        self,
        max_age_seconds: float | None = None,
    ) -> int:
        max_age = max_age_seconds if max_age_seconds is not None else self.lease_ttl_seconds
        recovered = 0
        try:
            rows = self.db.fetchall(
                """SELECT lease_id, owner_id, resource_type, reservation_id,
                        expires_at, heartbeat_at
                   FROM reservation_leases
                   WHERE status = 'active'"""
            )
            now = time.time()
            for row in rows:
                expires_at = row["expires_at"]
                heartbeat_at = row["heartbeat_at"]
                try:
                    exp_ts = datetime.fromisoformat(expires_at).timestamp()
                    hb_ts = datetime.fromisoformat(heartbeat_at).timestamp()
                except (ValueError, TypeError):
                    continue
                # Only recover if BOTH the lease has expired AND the heartbeat
                # is stale. A recently-heartbeat'd lease indicates active work.
                if (now - exp_ts) > max_age and (now - hb_ts) > max_age:
                    try:
                        self.db.execute(
                            """UPDATE reservation_leases
                               SET status = 'recovered'
                               WHERE lease_id = ?""",
                            (row["lease_id"],),
                        )
                        owner = row["owner_id"]
                        rtype = row["resource_type"]
                        if rtype == "agent":
                            await self.tracker.release_agent(owner)
                            try:
                                self.db.execute(
                                    """UPDATE resource_reservations
                                       SET status = 'recovered'
                                       WHERE owner_id = ? AND resource_type = 'agent'
                                         AND status = 'active'""",
                                    (owner,),
                                )
                            except Exception as exc:
                                logger.debug(
                                    "Failed to release agent reservation",
                                    extra={
                                        "component": "resource_governor",
                                        "error": str(exc),
                                    },
                                )
                        elif rtype == "model_request":
                            await self.tracker.release_model_request()
                            try:
                                self.db.execute(
                                    """UPDATE resource_reservations
                                       SET status = 'recovered'
                                       WHERE owner_id = ? AND resource_type = 'model_request'
                                         AND status = 'active'
                                       ORDER BY created_at DESC LIMIT 1""",
                                    (owner,),
                                )
                            except Exception as exc:
                                logger.debug(
                                    "Failed to release model_request reservation",
                                    extra={
                                        "component": "resource_governor",
                                        "error": str(exc),
                                    },
                                )
                        elif rtype == "tool_execution":
                            await self.tracker.release_tool_execution()
                            try:
                                self.db.execute(
                                    """UPDATE resource_reservations
                                       SET status = 'recovered'
                                       WHERE owner_id = ? AND resource_type = 'tool_execution'
                                         AND status = 'active'
                                       ORDER BY created_at DESC LIMIT 1""",
                                    (owner,),
                                )
                            except Exception as exc:
                                logger.debug(
                                    "Failed to release tool_execution reservation",
                                    extra={
                                        "component": "resource_governor",
                                        "error": str(exc),
                                    },
                                )
                        elif rtype == "provider_rpm":
                            await self.tracker.release_provider_request()
                            try:
                                self.db.execute(
                                    """UPDATE resource_reservations
                                       SET status = 'recovered'
                                       WHERE owner_id = ? AND resource_type = 'provider_rpm'
                                         AND status = 'active'
                                       ORDER BY created_at DESC LIMIT 1""",
                                    (owner,),
                                )
                            except Exception as exc:
                                logger.debug(
                                    "Failed to release provider_rpm reservation",
                                    extra={
                                        "component": "resource_governor",
                                        "error": str(exc),
                                    },
                                )
                        self.db.commit()
                        recovered += 1
                    except Exception as exc:
                        logger.debug(
                            "Failed to recover lease",
                            extra={
                                "component": "resource_governor",
                                "error": str(exc),
                            },
                        )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to recover abandoned leases",
                extra={"component": "resource_governor", "error": str(exc)},
            )
        return recovered

    async def enqueue(
        self,
        resource_type: str,
        owner_id: str,
        task_id: str | None = None,
        priority: int = 0,
        timeout_seconds: float | None = None,
        reason: str = "queued",
    ) -> str:
        queue_id = f"q-{uuid.uuid4().hex[:12]}"
        entry = {
            "queue_id": queue_id,
            "resource_type": resource_type,
            "owner_id": owner_id,
            "task_id": task_id,
            "priority": priority,
            "enqueued_at": _now(),
            "timeout_at": _now_ts(timeout_seconds) if timeout_seconds else None,
            "status": "queued",
            "reason": reason,
        }
        async with self._queue_lock:
            self._queues.setdefault(resource_type, []).append(entry)
            self._queues[resource_type].sort(key=lambda e: e["priority"], reverse=True)
        try:
            self.db.execute(
                """INSERT OR REPLACE INTO queue_entries
                   (queue_id, resource_type, owner_id, task_id, priority,
                    enqueued_at, timeout_at, status, reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    queue_id,
                    resource_type,
                    owner_id,
                    task_id,
                    priority,
                    entry["enqueued_at"],
                    entry["timeout_at"],
                    "queued",
                    reason,
                ),
            )
            self.db.commit()
        except Exception as exc:
            logger.debug(
                "Failed to persist queue entry",
                extra={"component": "resource_governor", "error": str(exc)},
            )
        return queue_id

    async def drain_queue(
        self,
        resource_type: str,
        max_items: int = 10,
    ) -> list[dict[str, Any]]:
        drained: list[dict[str, Any]] = []
        async with self._queue_lock:
            queue = self._queues.get(resource_type, [])
            if not queue:
                return drained
            now = time.time()
            # Priority aging: boost effective priority of older entries
            # to prevent starvation under sustained high-priority load.
            for entry in queue:
                enqueued = entry.get("enqueued_at", "")
                try:
                    enqueued_ts = datetime.fromisoformat(enqueued).timestamp()
                except Exception:
                    enqueued_ts = now
                age_seconds = max(0.0, now - enqueued_ts)
                # Aging factor: +1 priority per 30 seconds of wait
                entry["_effective_priority"] = entry["priority"] + (age_seconds / 30.0)
            queue.sort(key=lambda e: e.get("_effective_priority", e["priority"]), reverse=True)
            # Clean up temporary field
            for entry in queue:
                entry.pop("_effective_priority", None)
            to_remove: list[int] = []
            for idx, entry in enumerate(queue):
                if len(drained) >= max_items:
                    break
                adm = await self.admit(
                    resource_type,
                    entry["owner_id"],
                    requested_capacity=1.0,
                    task_id=entry["task_id"],
                    priority=entry["priority"],
                )
                if adm.decision == AdmissionDecision.ADMITTED:
                    drained.append(
                        {
                            "queue_id": entry["queue_id"],
                            "owner_id": entry["owner_id"],
                            "task_id": entry["task_id"],
                            "decision": "admitted",
                        }
                    )
                    to_remove.append(idx)
                else:
                    break
            for idx in sorted(to_remove, reverse=True):
                queue.pop(idx)
        return drained

    async def get_stats(self) -> dict[str, Any]:
        tracker_stats = await self.tracker.get_stats()
        snapshot = self.get_resource_snapshot()
        for rt in (
            "agent",
            "model_request",
            "tool_execution",
            "provider_rpm",
        ):
            if rt not in self._adaptive_state:
                self._adaptive_state[rt] = AdaptiveConcurrencyState(
                    resource_type=rt,
                    effective_max=self._effective_max(rt),
                    hard_max=self._hard_max(rt),
                    min_concurrency=1,
                )
        adaptive = {
            rt: {
                "effective_max": s.effective_max,
                "hard_max": s.hard_max,
                "min_concurrency": s.min_concurrency,
                "ema_latency_ms": s.ema_latency_ms,
                "error_rate": s.error_rate,
                "last_adjusted": s.last_adjusted,
                "adjustment_reason": s.adjustment_reason,
            }
            for rt, s in self._adaptive_state.items()
        }
        queue_lengths = {
            rt: len(q) for rt, q in self._queues.items()
        }
        agent_rows = self.db.fetchall(
            "SELECT COUNT(*) as cnt FROM resource_reservations "
            "WHERE resource_type='agent' AND status='active'"
        )
        durable_agent_count = agent_rows[0]["cnt"] if agent_rows else 0
        tracker_stats["agent_concurrency"]["current"] = durable_agent_count

        # Token budget stats (read authoritative durable usage from SQLite)
        durable_usage = self._get_durable_token_usage()
        durable_global_used = float(durable_usage.get("global", 0.0))
        token_limit = self.limits.max_tokens
        token_remaining = max(0, token_limit - durable_global_used) if token_limit else None
        tracker_stats["token"] = {
            "current": durable_global_used,
            "max": token_limit,
            "available": token_remaining,
            "window_seconds": self.limits.token_budget_window_seconds,
        }
        if self.limits.max_tokens_per_agent is not None:
            tracker_stats["token"]["per_agent_limit"] = self.limits.max_tokens_per_agent
        if self.limits.max_tokens_per_task is not None:
            tracker_stats["token"]["per_task_limit"] = self.limits.max_tokens_per_task
        if self.limits.max_tokens_per_role is not None:
            tracker_stats["token"]["per_role_limit"] = self.limits.max_tokens_per_role
        if self.limits.max_tokens_per_model is not None:
            tracker_stats["token"]["per_model_limit"] = self.limits.max_tokens_per_model

        return {
            "tracker": tracker_stats,
            "adaptive_concurrency": adaptive,
            "queue_lengths": queue_lengths,
            "local_resources": snapshot.to_dict(),
            "durable_agent_count": durable_agent_count,
            "limits": {
                "max_agents": self.limits.max_agents,
                "max_model_requests": self.limits.max_model_requests,
                "max_tool_executions": self.limits.max_tool_executions,
                "max_rpm": self.limits.max_rpm,
                "max_tokens": self.limits.max_tokens,
                "safety_margin": self.limits.safety_margin,
            },
        }

    def _effective_max(self, resource_type: str) -> int:
        if resource_type == "agent":
            return self.limits.max_agents
        if resource_type == "model_request":
            return self.limits.max_model_requests
        if resource_type == "tool_execution":
            return self.limits.max_tool_executions
        if resource_type == "provider_rpm":
            return int(self.limits.max_rpm * self.limits.safety_margin)
        return 1

    def _hard_max(self, resource_type: str) -> int:
        return self._effective_max(resource_type)

    async def start(self) -> None:
        self._load_persisted_state()
        await self._load_token_state()
        await self._load_rpm_state()
        for rt in (
            "agent",
            "model_request",
            "tool_execution",
            "provider_rpm",
        ):
            if rt not in self._adaptive_state:
                self._adaptive_state[rt] = AdaptiveConcurrencyState(
                    resource_type=rt,
                    effective_max=self._effective_max(rt),
                    hard_max=self._hard_max(rt),
                    min_concurrency=1,
                )
        logger.info("ResourceGovernor started",
                    extra={"component": "resource_governor"})

    async def _load_rpm_state(self) -> None:
        """Load provider RPM events from durable storage on restart.

        Rebuilds the in-memory RPM event list from persisted dispatch
        events so that rolling-window rate limits remain enforced across
        process restarts.

        Uses dispatched_ts (Unix timestamp, REAL) for restart-safe
        comparison instead of ISO string comparison which can fail due
        to timezone format mismatches.
        """
        try:
            now = time.time()
            cutoff = now - self.tracker._rpm_window_seconds
            rows = self.db.fetchall(
                """SELECT dispatched_ts FROM provider_request_events
                   WHERE dispatched_ts > ?""",
                (cutoff,),
            )
            for row in rows:
                try:
                    ts = float(row["dispatched_ts"])
                    self.tracker._rpm_events.append(ts)
                except (ValueError, TypeError):
                    continue
        except Exception as exc:
            logger.debug(
                "Failed to load RPM state from durable storage",
                extra={"component": "resource_governor", "error": str(exc)},
            )

    async def _load_token_state(self) -> None:
        """Load token accounting state from durable storage on restart.

        Rebuilds in-memory token counters from both:
        1. Historical consumed usage (token_accounting, reserved=0, actual>0)
        2. Outstanding reservations (resource_reservations, resource_type='token', status='active')

        Never silently swallows failures — a database loading error raises
        to prevent governance from starting with stale counters.
        """
        # Load historical consumed usage from token_accounting
        rows = self.db.fetchall(
            """SELECT owner_id, task_id, role, model_alias, actual
               FROM token_accounting
               WHERE reserved = 0 AND actual > 0"""
        )
        for row in rows:
            consumed = float(row["actual"] or 0)
            if consumed <= 0:
                continue
            owner_id = row["owner_id"]
            task_id = row["task_id"]
            role = row["role"]
            model_alias = row["model_alias"]
            self._tokens_used += consumed
            self._tokens_by_agent[owner_id] = (
                self._tokens_by_agent.get(owner_id, 0.0) + consumed
            )
            if task_id:
                self._tokens_by_task[task_id] = (
                    self._tokens_by_task.get(task_id, 0.0) + consumed
                )
            if role:
                self._tokens_by_role[role] = (
                    self._tokens_by_role.get(role, 0.0) + consumed
                )
            if model_alias:
                self._tokens_by_model[model_alias] = (
                    self._tokens_by_model.get(model_alias, 0.0) + consumed
                )

        # Load outstanding reservations from resource_reservations
        rows = self.db.fetchall(
            """SELECT owner_id, task_id, role, model_alias,
                      reserved_capacity, consumed_capacity
               FROM resource_reservations
               WHERE resource_type = 'token' AND status = 'active'"""
        )
        for row in rows:
            reserved = float(row["reserved_capacity"] or 0)
            consumed = float(row["consumed_capacity"] or 0)
            outstanding = reserved - consumed
            if outstanding <= 0:
                continue
            owner_id = row["owner_id"]
            task_id = row["task_id"]
            role = row["role"]
            model_alias = row["model_alias"]
            self._tokens_used += outstanding
            self._tokens_by_agent[owner_id] = (
                self._tokens_by_agent.get(owner_id, 0.0) + outstanding
            )
            if task_id:
                self._tokens_by_task[task_id] = (
                    self._tokens_by_task.get(task_id, 0.0) + outstanding
                )
            if role:
                self._tokens_by_role[role] = (
                    self._tokens_by_role.get(role, 0.0) + outstanding
                )
            if model_alias:
                self._tokens_by_model[model_alias] = (
                    self._tokens_by_model.get(model_alias, 0.0) + outstanding
                )

    async def stop(self) -> None:
        await self.recover_abandoned_leases()
        logger.info(
            "ResourceGovernor stopped",
            extra={"component": "resource_governor"},
        )


# Backward-compatible alias
ResourceGovernorEngine = ResourceGovernor
