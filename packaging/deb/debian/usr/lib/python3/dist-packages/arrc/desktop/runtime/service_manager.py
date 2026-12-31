"""Service manager for the ARRC Desktop Runtime Supervisor.

Coordinates the lifecycle of a single infrastructure service
(Redis, LiteLLM, ARRC Backend, MCP). Each service has its own
detection, start, stop, and health-check logic.

All methods are synchronous and designed to be called from a
background thread — never from the Qt GUI thread.
"""

from __future__ import annotations

import threading
from dataclasses import asdict
from typing import Any, Callable

from arrc.desktop.runtime.health_checks import HealthCheckResult
from arrc.desktop.runtime.process_manager import ProcessManager
from arrc.desktop.runtime.service_state import ServiceInfo, ServiceState


class ServiceManager:
    """Manages the lifecycle of a single infrastructure service.

    Each ServiceManager instance handles one service (e.g. Redis,
    LiteLLM, ARRC Backend). It provides detection, start, stop,
    and health-check operations.

    All methods are thread-safe and designed to be called from a
    background thread.
    """

    def __init__(
        self,
        name: str,
        process_manager: ProcessManager,
        detect_fn: Callable[[], tuple[bool, str, int | None]],
        start_fn: Callable[[], bool],
        stop_fn: Callable[[], bool],
        health_fn: Callable[[], HealthCheckResult] | None = None,
        owned: bool = True,
        max_start_attempts: int = 3,
    ) -> None:
        """Initialize a ServiceManager.

        Args:
            name: Service identifier (e.g. "redis", "litellm")
            process_manager: Shared ProcessManager instance
            detect_fn: Detect if service is already available.
                Returns (is_available, endpoint, pid_or_none).
            start_fn: Start the service. Returns True on success.
            stop_fn: Stop the service. Returns True on success.
            health_fn: Optional health check. Returns HealthCheckResult.
            owned: Whether Desktop owns/starts this process
            max_start_attempts: Maximum start attempts before giving up
        """
        self.name = name
        self.process_manager = process_manager
        self._detect_fn = detect_fn
        self._start_fn = start_fn
        self._stop_fn = stop_fn
        self._health_fn = health_fn
        self._owned = owned
        self._max_start_attempts = max_start_attempts

        self._service_info = ServiceInfo(
            name=name,
            state=ServiceState.STOPPED,
            owned=owned,
            max_start_attempts=max_start_attempts,
        )
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def info(self) -> ServiceInfo:
        """Return current service info (thread-safe)."""
        with self._lock:
            return ServiceInfo(**asdict(self._service_info))

    @property
    def is_running(self) -> bool:
        """Return True if the service is in an active state."""
        with self._lock:
            return self._service_info.state.is_active

    @property
    def is_healthy(self) -> bool:
        """Return True if the service passed its last health check."""
        with self._lock:
            return self._service_info.healthy

    @property
    def is_external(self) -> bool:
        """Return True if the service is externally owned."""
        with self._lock:
            return self._service_info.state == ServiceState.EXTERNAL

    @property
    def is_owned(self) -> bool:
        """Return True if Desktop owns this service process."""
        return self._owned

    def _info_locked(self) -> ServiceInfo:
        """Return current service info (caller must hold _lock)."""
        return ServiceInfo(**asdict(self._service_info))

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def detect(self) -> ServiceInfo:
        """Detect whether the service is already available.

        Updates service state to DETECTING, then either EXTERNAL
        (if available and not owned), STOPPED (if not available),
        or FAILED (if detection errored).
        """
        with self._lock:
            self._service_info.state = ServiceState.DETECTING
            self._service_info.last_error = ""

        try:
            is_available, endpoint, pid = self._detect_fn()
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._service_info.state = ServiceState.FAILED
                self._service_info.last_error = str(exc)
            return self._info_locked()

        with self._lock:
            if is_available:
                self._service_info.state = (
                    ServiceState.RUNNING if self._owned else ServiceState.EXTERNAL
                )
            else:
                self._service_info.state = ServiceState.STOPPED
            self._service_info.healthy = is_available
            self._service_info.owned = self._owned and is_available
            if endpoint:
                self._service_info.endpoint = endpoint
            if pid is not None:
                self._service_info.pid = pid
            self._service_info.last_health_check = _now_iso()
            if not is_available:
                self._service_info.last_error = "Service not available"
            else:
                self._service_info.last_error = ""
            return self._info_locked()

    # ------------------------------------------------------------------
    # Start
    # ------------------------------------------------------------------

    def start(self) -> ServiceInfo:
        """Start the service.

        Returns updated ServiceInfo. If already running (owned or external),
        returns current state without attempting to start.
        """
        with self._lock:
            if self._service_info.state.is_active:
                return self._info_locked()
            if self._service_info.start_attempts >= self._max_start_attempts:
                self._service_info.state = ServiceState.FAILED
                self._service_info.last_error = "Max start attempts reached"
                return self._info_locked()
            self._service_info.state = ServiceState.STARTING
            self._service_info.start_attempts += 1

        try:
            success = self._start_fn()
        except Exception as exc:  # noqa: BLE001
            success = False
            error = str(exc)
        else:
            error = ""

        with self._lock:
            if success:
                # Start succeeded - service is running. Try to detect
                # PID/endpoint, but start success means RUNNING regardless.
                try:
                    _, endpoint, pid = self._detect_fn()
                except Exception:
                    endpoint, pid = "", None

                self._service_info.state = (
                    ServiceState.EXTERNAL if not self._owned else ServiceState.RUNNING
                )
                self._service_info.healthy = True
                self._service_info.owned = self._owned
                self._service_info.last_error = ""
                if endpoint:
                    self._service_info.endpoint = endpoint
                if pid is not None:
                    self._service_info.pid = pid
            else:
                self._service_info.state = ServiceState.FAILED
                self._service_info.healthy = False
                self._service_info.last_error = error or "Start failed"

            self._service_info.last_health_check = _now_iso()
            return self._info_locked()

    # ------------------------------------------------------------------
    # Stop
    # ------------------------------------------------------------------

    def stop(self) -> ServiceInfo:
        """Stop the service.

        Only stops services owned by Desktop. External services are
        left running and their state is set to EXTERNAL.

        Returns updated ServiceInfo.
        """
        with self._lock:
            if not self._owned:
                self._service_info.state = ServiceState.EXTERNAL
                return self._info_locked()
            if self._service_info.state in (
                ServiceState.STOPPED,
                ServiceState.FAILED,
            ):
                return self._info_locked()
            self._service_info.state = ServiceState.STOPPING

        try:
            success = self._stop_fn()
        except Exception as exc:  # noqa: BLE001
            success = False
            error = str(exc)
        else:
            error = ""

        with self._lock:
            if success:
                self._service_info.state = ServiceState.STOPPED
                self._service_info.healthy = False
                self._service_info.last_error = ""
                self._service_info.pid = None
            else:
                self._service_info.state = ServiceState.FAILED
                self._service_info.healthy = False
                self._service_info.last_error = error or "Stop failed"

            self._service_info.last_health_check = _now_iso()
            return self._info_locked()

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------

    def health_check(self) -> HealthCheckResult | None:
        """Run a health check and update service state accordingly.

        Returns the HealthCheckResult, or None if no health check
        function is configured.
        """
        if self._health_fn is None:
            return None

        try:
            result = self._health_fn()
        except Exception as exc:  # noqa: BLE001
            result = HealthCheckResult(
                healthy=False,
                error=str(exc),
                details={"method": "exception"},
            )

        with self._lock:
            self._service_info.last_health_check = _now_iso()
            self._service_info.healthy = result.healthy

            if result.healthy:
                if self._service_info.state not in (
                    ServiceState.RUNNING,
                    ServiceState.EXTERNAL,
                ):
                    self._service_info.state = (
                        ServiceState.EXTERNAL if not self._owned else ServiceState.RUNNING
                    )
                self._service_info.last_error = ""
            else:
                self._service_info.state = ServiceState.DEGRADED
                self._service_info.last_error = result.error or "Health check failed"

            return result

    # ------------------------------------------------------------------
    # Reset
    # ------------------------------------------------------------------

    def reset(self) -> None:
        """Reset service state to STOPPED (for testing)."""
        with self._lock:
            self._service_info = ServiceInfo(
                name=self.name,
                state=ServiceState.STOPPED,
                owned=self._owned,
                max_start_attempts=self._max_start_attempts,
            )


def _now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
