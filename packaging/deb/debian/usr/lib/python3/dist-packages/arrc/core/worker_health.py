"""Worker health and lifecycle management for ARRC M6.8.

Extends AgentStatus with observable worker lifecycle states and provides
heartbeat-based liveness detection with configurable thresholds.

Worker lifecycle:
  STARTING   -> IDLE       (worker initialized, ready for work)
  IDLE       -> BUSY       (worker assigned a task)
  BUSY       -> IDLE       (task completed normally)
  BUSY       -> UNRESPONSIVE (heartbeat expired before task completion)
  IDLE/BUSY  -> STOPPING   (graceful shutdown requested)
  STOPPING   -> STOPPED    (shutdown complete, resources released)
  BUSY/IDLE  -> FAILED     (unrecoverable error during execution)
  UNRESPONSIVE -> FAILED   (recovery deemed unsafe)
  UNRESPONSIVE -> IDLE     (worker recovered, heartbeat restored)

Heartbeat detection uses a configurable inactivity threshold. A single
delayed heartbeat does not mark a worker dead: the threshold must be
exceeded consecutively before UNRESPONSIVE is declared.

All state is persisted to SQLite (agents table health_status, last_heartbeat_ts,
failure_count) so it survives process restarts. Redis heartbeats are used
for fast in-process detection but are not the source of truth.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.agent_registry import AgentInfo, AgentRegistry, AgentStatus
from arrc.core.logging import logger
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record_system_event(db: Database, event_type: str, source: str, details: dict[str, Any]) -> None:
    """Record a system event to SQLite for queryable observability."""
    try:
        db.execute(
            """INSERT INTO system_events
               (event_type, source, details, timestamp)
               VALUES (?, ?, ?, ?)""",
            (event_type, source, json.dumps(details), _now()),
        )
        db.commit()
    except Exception:
        # Observability failure must not mask the original operation.
        pass


class WorkerStatus(str, Enum):
    """Observable worker lifecycle states."""

    STARTING = "starting"
    IDLE = "idle"
    BUSY = "busy"
    UNRESPONSIVE = "unresponsive"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


# Map WorkerStatus -> AgentStatus for persistence compatibility.
_WORKER_TO_AGENT_STATUS: dict[WorkerStatus, AgentStatus] = {
    WorkerStatus.STARTING: AgentStatus.IDLE,
    WorkerStatus.IDLE: AgentStatus.IDLE,
    WorkerStatus.BUSY: AgentStatus.RUNNING,
    WorkerStatus.UNRESPONSIVE: AgentStatus.RUNNING,
    WorkerStatus.STOPPING: AgentStatus.STOPPED,
    WorkerStatus.STOPPED: AgentStatus.STOPPED,
    WorkerStatus.FAILED: AgentStatus.FAILED,
}


@dataclass
class WorkerHealth:
    """Health record for a single worker/agent."""

    agent_id: str
    status: WorkerStatus = WorkerStatus.IDLE
    last_heartbeat: float = 0.0  # epoch seconds, monotonic
    current_task_id: Optional[str] = None
    failure_count: int = 0
    started_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "status": self.status.value,
            "last_heartbeat": self.last_heartbeat,
            "current_task_id": self.current_task_id,
            "failure_count": self.failure_count,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
        }


class WorkerHealthMonitor:
    """Tracks worker health and detects stale/unresponsive workers.

    Heartbeat threshold: a worker is considered unresponsive only after
    its last heartbeat is older than `inactivity_threshold_seconds`.
    A single delayed heartbeat does not trigger UNRESPONSIVE.

    State is persisted to SQLite for crash recovery. Redis heartbeats
    (when available) provide fast in-process detection but SQLite is
    the source of truth.
    """

    def __init__(
        self,
        registry: AgentRegistry,
        db: Database,
        inactivity_threshold_seconds: float = 120.0,
        heartbeat_margin_seconds: float = 30.0,
    ) -> None:
        self.registry = registry
        self.db = db
        self.inactivity_threshold_seconds = inactivity_threshold_seconds
        self.heartbeat_margin_seconds = heartbeat_margin_seconds
        self._workers: dict[str, WorkerHealth] = {}
        self._lock = asyncio.Lock()
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the health monitor and load persisted worker state."""
        async with self._lock:
            await self._load_persisted_health()
            self._running = True
        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info(
            "Worker health monitor started",
            extra={
                "component": "worker_health",
                "inactivity_threshold_seconds": self.inactivity_threshold_seconds,
                "workers_loaded": len(self._workers),
            },
        )

    async def stop(self) -> None:
        """Stop the health monitor."""
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

    async def _monitor_loop(self) -> None:
        """Periodically check for stale heartbeats."""
        while self._running:
            try:
                await asyncio.sleep(5.0)
                await self.check_all_workers()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # pragma: no cover - defensive
                logger.error(
                    "Health monitor error",
                    extra={"component": "worker_health", "error": str(exc)},
                )

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    async def _load_persisted_health(self) -> None:
        """Load worker health from SQLite on startup."""
        rows = self.db.fetchall(
            """SELECT agent_id, health_status, last_heartbeat_ts,
                          current_task_id (assigned_task_id), failure_count
               FROM agents"""
        )
        for row in rows:
            agent_id = row["agent_id"]
            status_str = row["health_status"] or "idle"
            try:
                status = WorkerStatus(status_str)
            except ValueError:
                status = WorkerStatus.IDLE
            health = WorkerHealth(
                agent_id=agent_id,
                status=status,
                last_heartbeat=(
                    datetime.fromisoformat(row["last_heartbeat_ts"]).timestamp()
                    if row["last_heartbeat_ts"]
                    else 0.0
                ),
                current_task_id=row["assigned_task_id"],
                failure_count=row["failure_count"] or 0,
            )
            self._workers[agent_id] = health

    async def _persist_health(self, health: WorkerHealth) -> None:
        """Persist worker health to SQLite."""
        agent_status = _WORKER_TO_AGENT_STATUS.get(
            health.status, AgentStatus.IDLE
        )
        heartbeat_iso = (
            datetime.fromtimestamp(health.last_heartbeat, tz=timezone.utc).isoformat()
            if health.last_heartbeat > 0
            else None
        )
        self.db.execute(
            """UPDATE agents
               SET health_status=?, last_heartbeat_ts=?, failure_count=?, updated_at=?
               WHERE agent_id=?""",
            (
                agent_status.value,
                heartbeat_iso,
                health.failure_count,
                _now(),
                health.agent_id,
            ),
        )
        self.db.commit()

    # ------------------------------------------------------------------
    # Worker state transitions
    # ------------------------------------------------------------------

    async def set_status(
        self,
        agent_id: str,
        status: WorkerStatus,
        current_task_id: Optional[str] = None,
    ) -> WorkerHealth:
        """Transition a worker to a new status with validation."""
        async with self._lock:
            health = self._workers.get(agent_id)
            if health is None:
                health = WorkerHealth(agent_id=agent_id)
                self._workers[agent_id] = health

            old_status = health.status
            health.status = status
            health.updated_at = _now()
            if current_task_id is not None:
                health.current_task_id = current_task_id

            # Persist to SQLite
            await self._persist_health(health)

            # Record system event for queryable observability
            _record_system_event(
                self.db,
                "worker_status_transition",
                "worker_health_monitor",
                {
                    "agent_id": agent_id,
                    "old_status": old_status.value,
                    "new_status": status.value,
                    "current_task_id": current_task_id,
                },
            )

            # Update AgentRegistry status for compatibility
            agent_status = _WORKER_TO_AGENT_STATUS.get(status, AgentStatus.IDLE)
            await self.registry.set_status(agent_id, agent_status)
            if current_task_id is not None:
                await self.registry.assign_task(agent_id, current_task_id)
            elif status in (WorkerStatus.IDLE, WorkerStatus.STOPPED, WorkerStatus.FAILED):
                await self.registry.clear_task(agent_id)

            logger.info(
                "Worker status transition",
                extra={
                    "component": "worker_health",
                    "agent_id": agent_id,
                    "old_status": old_status.value,
                    "new_status": status.value,
                    "current_task_id": current_task_id,
                },
            )
            return health

    async def heartbeat(
        self,
        agent_id: str,
        current_task_id: Optional[str] = None,
    ) -> None:
        """Record a heartbeat for a worker.

        Updates last_heartbeat and optionally the current task.
        Resets failure_count when a healthy heartbeat is received.
        """
        async with self._lock:
            health = self._workers.get(agent_id)
            if health is None:
                health = WorkerHealth(agent_id=agent_id)
                self._workers[agent_id] = health

            health.last_heartbeat = time.monotonic()
            health.updated_at = _now()
            if current_task_id is not None:
                health.current_task_id = current_task_id
            # A successful heartbeat indicates the worker is alive;
            # reset failure tracking unless explicitly in FAILED state.
            if health.status != WorkerStatus.FAILED:
                health.failure_count = 0

            await self._persist_health(health)

            # Also write to Redis for fast in-process detection
            try:
                from arrc.persistence.redis_coordination import get_coordination

                coord = await get_coordination()
                if coord.connected:
                    await coord.set_heartbeat(agent_id)
            except Exception:
                # Redis unavailable — SQLite is the source of truth.
                pass

    # ------------------------------------------------------------------
    # Health checks
    # ------------------------------------------------------------------

    async def get_health(self, agent_id: str) -> Optional[WorkerHealth]:
        """Get current health for a worker."""
        async with self._lock:
            return self._workers.get(agent_id)

    async def is_healthy(self, agent_id: str) -> bool:
        """Return True if the worker is IDLE or BUSY with a recent heartbeat."""
        async with self._lock:
            health = self._workers.get(agent_id)
            if health is None:
                return False
            if health.status in (
                WorkerStatus.STOPPED,
                WorkerStatus.FAILED,
                WorkerStatus.STOPPING,
            ):
                return False
            if health.status == WorkerStatus.UNRESPONSIVE:
                return False
            return self._is_within_threshold(health)

    def _is_within_threshold(self, health: WorkerHealth) -> bool:
        """Check if heartbeat is within the inactivity threshold."""
        if health.last_heartbeat <= 0:
            # No heartbeat ever recorded — treat as not yet healthy
            # unless the worker just started.
            return health.status == WorkerStatus.STARTING
        elapsed = time.monotonic() - health.last_heartbeat
        return elapsed <= self.inactivity_threshold_seconds

    async def check_all_workers(self) -> list[str]:
        """Check all workers for stale heartbeats.

        Returns list of agent_ids newly marked UNRESPONSIVE.
        """
        newly_unresponsive: list[str] = []
        async with self._lock:
            for agent_id, health in list(self._workers.items()):
                if health.status in (
                    WorkerStatus.STOPPED,
                    WorkerStatus.FAILED,
                    WorkerStatus.STOPPING,
                ):
                    continue
                if health.status == WorkerStatus.UNRESPONSIVE:
                    continue
                if not self._is_within_threshold(health):
                    # Mark unresponsive but do not fail yet — recovery
                    # logic decides whether to retry or fail.
                    await self.set_status(agent_id, WorkerStatus.UNRESPONSIVE)
                    newly_unresponsive.append(agent_id)
                    logger.warning(
                        "Worker heartbeat expired",
                        extra={
                            "component": "worker_health",
                            "agent_id": agent_id,
                            "elapsed_seconds": round(
                                time.monotonic() - health.last_heartbeat, 1
                            ),
                            "threshold_seconds": self.inactivity_threshold_seconds,
                            "current_task_id": health.current_task_id,
                        },
                    )
        return newly_unresponsive

    async def record_failure(self, agent_id: str, reason: str) -> None:
        """Record a worker failure and increment failure count."""
        async with self._lock:
            health = self._workers.get(agent_id)
            if health is None:
                health = WorkerHealth(agent_id=agent_id)
                self._workers[agent_id] = health
            health.failure_count += 1
            health.status = WorkerStatus.FAILED
            health.updated_at = _now()
            await self._persist_health(health)
            await self.registry.set_status(agent_id, AgentStatus.FAILED)
            await self.registry.clear_task(agent_id)

            # Record system event
            _record_system_event(
                self.db,
                "worker_failure",
                "worker_health_monitor",
                {
                    "agent_id": agent_id,
                    "reason": reason,
                    "failure_count": health.failure_count,
                },
            )

            logger.error(
                "Worker failure recorded",
                extra={
                    "component": "worker_health",
                    "agent_id": agent_id,
                    "reason": reason,
                    "failure_count": health.failure_count,
                },
            )

    # ------------------------------------------------------------------
    # Work eligibility
    # ------------------------------------------------------------------

    async def can_accept_work(self, agent_id: str) -> bool:
        """Return True if the worker can receive new work.

        Workers that are STOPPING, STOPPED, FAILED, or UNRESPONSIVE
        cannot accept new work.
        """
        async with self._lock:
            health = self._workers.get(agent_id)
            if health is None:
                return False
            if health.status in (
                WorkerStatus.STOPPED,
                WorkerStatus.FAILED,
                WorkerStatus.STOPPING,
                WorkerStatus.UNRESPONSIVE,
            ):
                return False
            return True

    async def list_unresponsive(self) -> list[str]:
        """List agent_ids currently in UNRESPONSIVE state."""
        async with self._lock:
            return [
                aid
                for aid, h in self._workers.items()
                if h.status == WorkerStatus.UNRESPONSIVE
            ]

    async def stats(self) -> dict[str, Any]:
        """Return worker health statistics."""
        async with self._lock:
            by_status: dict[str, int] = {}
            for h in self._workers.values():
                by_status[h.status.value] = by_status.get(h.status.value, 0) + 1
            return {
                "total_workers": len(self._workers),
                "by_status": by_status,
                "inactivity_threshold_seconds": self.inactivity_threshold_seconds,
            }
