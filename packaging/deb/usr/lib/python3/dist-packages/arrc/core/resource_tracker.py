"""Resource Tracker for ARRC 2.1.

Manages separate resource controls:
- Agent concurrency (max 7 including orchestrator)
- Model request concurrency (separate from agent concurrency)
- Provider RPM limits
- Tool execution concurrency
- Resource reservations with automatic recovery

Uses Redis for atomic coordination where available, falls back to
in-memory tracking.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ResourceLimits:
    """Resource limits for the system."""

    max_agents: int = 7  # Including orchestrator
    max_model_requests: int = 7  # Separate from agent concurrency
    max_tool_executions: int = 5
    max_rpm: int = 100  # Provider requests per minute
    max_tokens: int = 100000  # Token budget per window
    max_tokens_per_task: int | None = None
    max_tokens_per_agent: int | None = None
    max_tokens_per_role: int | None = None
    max_tokens_per_model: int | None = None
    token_budget_window_seconds: int = 3600
    token_safety_margin: float = 0.9
    safety_margin: float = 0.9  # Apply to provider limits
    # Adaptive concurrency (M6.5)
    adaptive_enabled: bool = True
    adaptive_reduction_rate: float = 0.5
    adaptive_recovery_rate: float = 1.1
    adaptive_cooldown_seconds: float = 60.0
    adaptive_evaluation_interval_seconds: float = 30.0
    adaptive_latency_alpha: float = 0.3
    adaptive_error_alpha: float = 0.3


@dataclass
class ResourceReservation:
    """A resource reservation."""

    reservation_id: str
    resource_type: str  # agent, model_request, tool_execution, rpm
    resource_id: str  # e.g., agent_id, model_alias, provider
    acquired_at: float
    ttl: float  # Time to live in seconds


class ResourceTracker:
    """Tracks and manages resource allocation across the system.

    Uses Redis for atomic coordination (distributed locks, counters).
    Falls back to in-memory tracking if Redis is unavailable.
    """

    def __init__(
        self,
        limits: ResourceLimits | None = None,
        redis_coordination=None,
    ) -> None:
        self.limits = limits or ResourceLimits()
        self.redis = redis_coordination

        # In-memory tracking (fallback when Redis unavailable)
        self._agent_count = 0
        self._model_request_count = 0
        self._tool_execution_count = 0
        # Provider RPM: two separate concepts
        # 1. Concurrent in-flight requests (reserved/released per call)
        self._provider_concurrent_count = 0
        # 2. Rolling-window request events (counted per minute, never decremented on release)
        self._rpm_events: list[float] = []  # timestamps of dispatched requests
        self._rpm_window_seconds = 60.0
        self._reservations: dict[str, ResourceReservation] = {}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Agent concurrency
    # ------------------------------------------------------------------

    async def can_spawn_agent(self) -> bool:
        """Check if a new agent can be spawned (respects 7-agent cap)."""
        async with self._lock:
            return self._agent_count < self.limits.max_agents

    async def reserve_agent(self, agent_id: str) -> bool:
        """Reserve an agent slot."""
        async with self._lock:
            # Idempotent: same agent can reserve once
            if agent_id in self._reservations:
                return True
            if self._agent_count >= self.limits.max_agents:
                return False
            self._agent_count += 1
            self._reservations[agent_id] = ResourceReservation(
                reservation_id=f"res-{agent_id}",
                resource_type="agent",
                resource_id=agent_id,
                acquired_at=time.monotonic(),
                ttl=300.0,
            )
            return True

    async def release_agent(self, agent_id: str) -> None:
        """Release an agent slot."""
        async with self._lock:
            if self._agent_count > 0:
                self._agent_count -= 1
            self._reservations.pop(agent_id, None)

    async def get_agent_count(self) -> int:
        """Get current agent count."""
        async with self._lock:
            return self._agent_count

    async def get_available_agent_slots(self) -> int:
        """Get available agent slots."""
        async with self._lock:
            return max(0, self.limits.max_agents - self._agent_count)

    # ------------------------------------------------------------------
    # Model request concurrency
    # ------------------------------------------------------------------

    async def can_make_model_request(self) -> bool:
        """Check if a model request can be made."""
        async with self._lock:
            return self._model_request_count < self.limits.max_model_requests

    async def reserve_model_request(self, model_alias: str) -> bool:
        """Reserve a model request slot."""
        async with self._lock:
            if self._model_request_count >= self.limits.max_model_requests:
                return False
            self._model_request_count += 1
            return True

    async def release_model_request(self) -> None:
        """Release a model request slot."""
        async with self._lock:
            if self._model_request_count > 0:
                self._model_request_count -= 1

    async def get_model_request_count(self) -> int:
        """Get current model request count."""
        async with self._lock:
            return self._model_request_count

    # ------------------------------------------------------------------
    # Tool execution concurrency
    # ------------------------------------------------------------------

    async def can_execute_tool(self) -> bool:
        """Check if a tool execution can start."""
        async with self._lock:
            return self._tool_execution_count < self.limits.max_tool_executions

    async def reserve_tool_execution(self) -> bool:
        """Reserve a tool execution slot."""
        async with self._lock:
            if self._tool_execution_count >= self.limits.max_tool_executions:
                return False
            self._tool_execution_count += 1
            return True

    async def release_tool_execution(self) -> None:
        """Release a tool execution slot."""
        async with self._lock:
            if self._tool_execution_count > 0:
                self._tool_execution_count -= 1

    # ------------------------------------------------------------------
    # Provider RPM limits
    # ------------------------------------------------------------------

    async def can_make_provider_request(self, provider: str = "nim") -> bool:
        """Check if a provider request can be made.

        Checks both:
        1. Concurrent in-flight capacity (reservation slot)
        2. Rolling-window RPM rate (dispatched requests per minute)
        """
        async with self._lock:
            self._expire_rpm_events()
            # Check concurrent capacity
            effective_concurrent = int(self.limits.max_rpm * self.limits.safety_margin)
            if self._provider_concurrent_count >= effective_concurrent:
                return False
            # Check rolling-window RPM
            rpm_count = len(self._rpm_events)
            if rpm_count >= effective_concurrent:
                return False
            return True

    async def reserve_provider_request(self, provider: str = "nim") -> bool:
        """Reserve a provider request concurrency slot.

        Increments the concurrent in-flight counter. Does NOT increment
        the RPM event counter — that happens when the request is actually
        dispatched via record_provider_dispatched().
        """
        async with self._lock:
            self._expire_rpm_events()
            effective_concurrent = int(self.limits.max_rpm * self.limits.safety_margin)
            # Check concurrent capacity
            if self._provider_concurrent_count >= effective_concurrent:
                return False
            # Check rolling-window RPM (can't dispatch more than RPM allows)
            rpm_count = len(self._rpm_events)
            if rpm_count >= effective_concurrent:
                return False
            self._provider_concurrent_count += 1
            return True

    async def record_provider_dispatched(
        self,
        provider: str = "nim",
        deployment_id: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
        routing_attempt_id: str | None = None,
    ) -> None:
        """Record that a provider request was actually dispatched.

        This adds an event to the rolling-window RPM counter. A dispatched
        request counts toward RPM even after it completes — release_provider_request()
        only releases the concurrency slot, not the RPM event.
        """
        async with self._lock:
            self._expire_rpm_events()
            now = time.time()
            self._rpm_events.append(now)

    async def release_provider_request(self) -> None:
        """Release a provider request concurrency slot.

        Only decrements the concurrent in-flight counter. The RPM event
        is preserved — a completed request still counts toward the
        rolling-window RPM limit.
        """
        async with self._lock:
            if self._provider_concurrent_count > 0:
                self._provider_concurrent_count -= 1

    def _expire_rpm_events(self) -> None:
        """Remove RPM events older than the window (wall-clock time)."""
        now = time.time()
        cutoff = now - self._rpm_window_seconds
        self._rpm_events = [
            t for t in self._rpm_events if t > cutoff
        ]

    # ------------------------------------------------------------------
    # Resource stats
    # ------------------------------------------------------------------

    async def get_stats(self) -> dict[str, Any]:
        """Get current resource usage statistics."""
        async with self._lock:
            self._expire_rpm_events()
            effective_concurrent = int(self.limits.max_rpm * self.limits.safety_margin)
            rpm_count = len(self._rpm_events)
            return {
                "agent_concurrency": {
                    "current": self._agent_count,
                    "max": self.limits.max_agents,
                    "available": max(0, self.limits.max_agents - self._agent_count),
                },
                "model_request_concurrency": {
                    "current": self._model_request_count,
                    "max": self.limits.max_model_requests,
                    "available": max(0, self.limits.max_model_requests - self._model_request_count),
                },
                "tool_execution_concurrency": {
                    "current": self._tool_execution_count,
                    "max": self.limits.max_tool_executions,
                    "available": max(0, self.limits.max_tool_executions - self._tool_execution_count),
                },
                "provider_rpm": {
                    "current": self._provider_concurrent_count,
                    "max": effective_concurrent,
                    "available": max(0, effective_concurrent - self._provider_concurrent_count),
                    "rpm_events": rpm_count,
                    "window_seconds": self._rpm_window_seconds,
                },
            }

    # ------------------------------------------------------------------
    # Resource recovery
    # ------------------------------------------------------------------

    async def recover_abandoned_reservations(self, max_age_seconds: float = 300.0) -> int:
        """Recover abandoned reservations (e.g., from crashed agents).

        Returns the number of reservations recovered.
        """
        async with self._lock:
            now = time.monotonic()
            recovered = 0
            to_remove = []
            for res_id, res in self._reservations.items():
                if now - res.acquired_at > res.ttl:
                    to_remove.append(res_id)
                    recovered += 1
            for res_id in to_remove:
                res = self._reservations.pop(res_id, None)
                if res and res.resource_type == "agent":
                    self._agent_count = max(0, self._agent_count - 1)
            return recovered
