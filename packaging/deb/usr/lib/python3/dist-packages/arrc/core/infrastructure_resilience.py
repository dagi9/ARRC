"""Provider and infrastructure resilience for ARRC M9.4.5.

Health-aware behavior on top of GatewayClient:

- Tracks provider (LiteLLM/NIM) health state over time.
- Performs bounded health checks (cooldown between checks; no repeated
  restarts of healthy services).
- Distinguishes service startup failures from temporary request failures.
- Never switches to paid providers; never exposes API keys.
- Degrades gracefully: when the provider is unavailable, orchestration
  waits rather than failing unboundedly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.gateway_client import GatewayClient, ModelError
from arrc.core.logging import logger
from arrc.core.observability import EventRecorder, orchestration_event
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


class ProviderHealth(str, Enum):
    """Provider health state."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"       # some failures but still responding
    UNAVAILABLE = "unavailable"  # not responding / down
    UNKNOWN = "unknown"          # not yet probed


@dataclass
class HealthSnapshot:
    """A single provider health probe result."""

    model_alias: str
    healthy: bool
    latency_ms: float
    error_code: Optional[str]
    error_message: Optional[str]
    probed_at: str
    retryable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_alias": self.model_alias,
            "healthy": self.healthy,
            "latency_ms": self.latency_ms,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "probed_at": self.probed_at,
            "retryable": self.retryable,
        }


class InfrastructureResilienceManager:
    """Monitors provider/infrastructure health and guides graceful degradation.

    Does not restart services itself (RuntimeSupervisor owns lifecycle).
    Does not switch providers. Does not expose secrets.
    """

    def __init__(
        self,
        gateway_client: GatewayClient,
        db: Database,
        event_recorder: Optional[EventRecorder] = None,
        health_cooldown_seconds: float = 30.0,
    ) -> None:
        self.gateway_client = gateway_client
        self.db = db
        self._event_recorder = event_recorder or (
            EventRecorder(db) if db is not None else None
        )
        self.health_cooldown_seconds = health_cooldown_seconds
        # model_alias -> ProviderHealth
        self._health: dict[str, ProviderHealth] = {}
        # model_alias -> last health snapshot
        self._snapshots: dict[str, HealthSnapshot] = {}
        # model_alias -> last probe time (iso) for cooldown gating
        self._last_probe: dict[str, str] = {}
        self._probe_counter = 0

    # ------------------------------------------------------------------
    # Health probing (bounded)
    # ------------------------------------------------------------------

    async def probe_health(self, model_alias: str) -> HealthSnapshot:
        """Probe provider health for a model, honoring the cooldown.

        Returns a cached snapshot if within cooldown and a previous
        probe exists; otherwise performs a fresh health check.
        """
        now = _now()
        last = self._last_probe.get(model_alias)
        if last is not None:
            try:
                elapsed = (
                    datetime.now(timezone.utc) - datetime.fromisoformat(last)
                ).total_seconds()
            except (ValueError, TypeError):
                elapsed = self.health_cooldown_seconds
            if elapsed < self.health_cooldown_seconds:
                # Return cached snapshot to avoid probing too frequently.
                cached = self._snapshots.get(model_alias)
                if cached is not None:
                    return cached

        self._probe_counter += 1
        start = datetime.now(timezone.utc)
        try:
            healthy = await self.gateway_client.health_check(model_alias)
            elapsed_ms = (datetime.now(timezone.utc) - start).total_seconds() * 1000.0
            snapshot = HealthSnapshot(
                model_alias=model_alias,
                healthy=healthy,
                latency_ms=round(elapsed_ms, 2),
                error_code=None,
                error_message=None,
                probed_at=now,
                retryable=True,
            )
        except ModelError as exc:
            elapsed_ms = (datetime.now(timezone.utc) - start).total_seconds() * 1000.0
            snapshot = HealthSnapshot(
                model_alias=model_alias,
                healthy=False,
                latency_ms=round(elapsed_ms, 2),
                error_code=exc.code,
                error_message=_sanitize(exc.message),
                probed_at=now,
                retryable=exc.retryable,
            )
        except Exception as exc:  # transport / unexpected
            elapsed_ms = (datetime.now(timezone.utc) - start).total_seconds() * 1000.0
            snapshot = HealthSnapshot(
                model_alias=model_alias,
                healthy=False,
                latency_ms=round(elapsed_ms, 2),
                error_code="connection_error",
                error_message=_sanitize(str(exc)),
                probed_at=now,
                retryable=True,
            )

        self._snapshots[model_alias] = snapshot
        self._last_probe[model_alias] = now
        self._health[model_alias] = (
            ProviderHealth.HEALTHY if snapshot.healthy else ProviderHealth.UNAVAILABLE
        )
        self._record_health_event(snapshot)
        return snapshot

    def get_health(self, model_alias: str) -> ProviderHealth:
        """Return the last known health state for a model."""
        return self._health.get(model_alias, ProviderHealth.UNKNOWN)

    def get_snapshot(self, model_alias: str) -> Optional[HealthSnapshot]:
        """Return the last health snapshot for a model."""
        return self._snapshots.get(model_alias)

    # ------------------------------------------------------------------
    # Request guidance
    # ------------------------------------------------------------------

    def should_retry_request(
        self,
        *,
        model_alias: str,
        error: Optional[ModelError] = None,
        retry_count: int = 0,
        max_attempts: int = 3,
    ) -> tuple[bool, float]:
        """Decide whether to retry a provider request and how long to wait.

        Returns (should_retry, backoff_seconds).

        Rules:
        - Permanent errors (auth, bad request) -> no retry.
        - Retry budget exhausted -> no retry.
        - Provider unavailable -> wait with backoff, retry if budget remains.
        - Otherwise -> retry with exponential backoff if budget remains.
        """
        if error is not None and not error.retryable:
            return False, 0.0

        if retry_count >= max_attempts:
            return False, 0.0

        health = self.get_health(model_alias)
        if health == ProviderHealth.UNAVAILABLE:
            # Provider is down: wait longer before retrying.
            backoff = min(2.0 * (2 ** retry_count), 60.0)
            return True, round(backoff, 2)

        # Transient failure: standard exponential backoff.
        backoff = min(1.0 * (2 ** retry_count), 30.0)
        return True, round(backoff, 2)

    def provider_available(self, model_alias: str) -> bool:
        """Return True if the provider is known healthy or unknown."""
        health = self.get_health(model_alias)
        return health in (ProviderHealth.HEALTHY, ProviderHealth.UNKNOWN)

    # ------------------------------------------------------------------
    # Infrastructure failure classification helper
    # ------------------------------------------------------------------

    def classify_infrastructure_error(
        self,
        *,
        component: str,
        error: BaseException,
    ) -> dict[str, Any]:
        """Classify an infrastructure error without exposing secrets.

        Returns a safe diagnostic dict suitable for observability.
        """
        component_l = component.lower()
        message = str(error)
        if "redis" in component_l or "redis" in message.lower():
            category = "redis_unavailable"
        elif "sqlite" in component_l or "database" in message.lower():
            category = "sqlite_error"
        elif "litellm" in component_l or "gateway" in component_l:
            category = "litellm_unavailable"
        else:
            category = "infrastructure_error"

        return {
            "component": component,
            "category": category,
            "message": _sanitize(message),
            "retryable": True,
            "severity": "critical",
        }

    # ------------------------------------------------------------------
    # Observability
    # ------------------------------------------------------------------

    def _record_health_event(self, snapshot: HealthSnapshot) -> None:
        if self._event_recorder is None:
            return
        try:
            self._event_recorder.record(
                orchestration_event(
                    "infrastructure.health_probed",
                    correlation_id="",
                    metadata=snapshot.to_dict(),
                )
            )
        except Exception:  # pragma: no cover - observability must not break
            pass

    def get_health_summary(self) -> dict[str, Any]:
        """Return a summary of provider health for observability/UI."""
        return {
            "models": {
                alias: {
                    "health": self._health.get(alias, ProviderHealth.UNKNOWN).value,
                    "last_probe": self._last_probe.get(alias),
                    "snapshot": self._snapshots.get(alias, {}).to_dict()
                    if alias in self._snapshots
                    else None,
                }
                for alias in self._health
            },
            "cooldown_seconds": self.health_cooldown_seconds,
        }


def _sanitize(message: str) -> str:
    """Redact potential secrets from diagnostic messages."""
    import re

    patterns = [
        re.compile(r"nvapi_[A-Za-z0-9_-]+"),
        re.compile(r"rc_live_[A-Za-z0-9_-]+"),
        re.compile(r"sk-[A-Za-z0-9_-]+"),
        re.compile(r"AIza[A-Za-z0-9_-]+"),
        re.compile(r"Bearer\s+[A-Za-z0-9._-]+"),
    ]
    for pattern in patterns:
        message = pattern.sub("[REDACTED]", message)
    return message[:2000]
