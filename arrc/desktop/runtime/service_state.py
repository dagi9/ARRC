"""Service state definitions for the ARRC Desktop Runtime Supervisor.

Defines the lifecycle states that each managed service can be in,
along with a data class for tracking service information.

States:
- STOPPED: Service is not running and not being managed
- DETECTING: Currently checking whether the service is available
- STARTING: Service is in the process of being started
- RUNNING: Service is running and healthy
- DEGRADED: Service is running but not fully healthy
- FAILED: Service failed to start or crashed
- STOPPING: Service is in the process of being stopped
- EXTERNAL: Service is running but was started externally (not owned)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ServiceState(str, Enum):
    """Observable service lifecycle states."""

    STOPPED = "stopped"
    DETECTING = "detecting"
    STARTING = "starting"
    RUNNING = "running"
    DEGRADED = "degraded"
    FAILED = "failed"
    STOPPING = "stopping"
    EXTERNAL = "external"

    @property
    def is_active(self) -> bool:
        """Return True if the service is considered running/available."""
        return self in (
            ServiceState.RUNNING,
            ServiceState.DEGRADED,
            ServiceState.EXTERNAL,
        )

    @property
    def is_terminal_failure(self) -> bool:
        """Return True if the service is in a terminal failure state."""
        return self == ServiceState.FAILED

    @property
    def is_transient(self) -> bool:
        """Return True if the state is transient (will change)."""
        return self in (
            ServiceState.DETECTING,
            ServiceState.STARTING,
            ServiceState.STOPPING,
        )


@dataclass
class ServiceInfo:
    """Information about a managed service.

    Attributes:
        name: Service identifier (e.g. "redis", "litellm", "arrc-backend")
        state: Current lifecycle state
        healthy: Whether the service passed its last health check
        pid: Process ID, when applicable and known
        endpoint: Connection endpoint (e.g. "localhost:6379")
        owned: Whether ARRC Desktop started and owns this process
        last_health_check: ISO timestamp of last successful health check
        last_error: Last error message, if any
        start_attempts: Number of start attempts made
        max_start_attempts: Maximum start attempts before giving up
    """

    name: str
    state: ServiceState = ServiceState.STOPPED
    healthy: bool = False
    pid: int | None = None
    endpoint: str = ""
    owned: bool = False
    last_health_check: str = ""
    last_error: str = ""
    start_attempts: int = 0
    max_start_attempts: int = 3
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        """Return True if the service is considered running/available."""
        return self.state.is_active

    @property
    def is_terminal_failure(self) -> bool:
        """Return True if the service is in a terminal failure state."""
        return self.state.is_terminal_failure

    @property
    def is_transient(self) -> bool:
        """Return True if the state is transient (will change)."""
        return self.state.is_transient

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation."""
        return {
            "name": self.name,
            "state": self.state.value,
            "healthy": self.healthy,
            "pid": self.pid,
            "endpoint": self.endpoint,
            "owned": self.owned,
            "last_health_check": self.last_health_check,
            "last_error": self.last_error,
            "start_attempts": self.start_attempts,
            "max_start_attempts": self.max_start_attempts,
            "metadata": self.metadata,
            "is_active": self.state.is_active,
            "is_terminal_failure": self.state.is_terminal_failure,
            "is_transient": self.state.is_transient,
        }

    def mark_healthy(self, pid: int | None = None, endpoint: str = "") -> None:
        """Mark the service as healthy with optional pid/endpoint updates."""
        self.state = ServiceState.RUNNING if self.owned else ServiceState.EXTERNAL
        self.healthy = True
        self.last_error = ""
        self.last_health_check = _now_iso()
        if pid is not None:
            self.pid = pid
        if endpoint:
            self.endpoint = endpoint

    def mark_unhealthy(self, error: str = "") -> None:
        """Mark the service as unhealthy with an optional error message."""
        self.healthy = False
        self.state = ServiceState.FAILED
        if error:
            self.last_error = error
        self.last_health_check = _now_iso()

    def mark_external(self, pid: int | None = None, endpoint: str = "") -> None:
        """Mark the service as externally owned and running."""
        self.state = ServiceState.EXTERNAL
        self.healthy = True
        self.owned = False
        self.last_error = ""
        self.last_health_check = _now_iso()
        if pid is not None:
            self.pid = pid
        if endpoint:
            self.endpoint = endpoint


def _now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat()
