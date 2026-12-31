"""Health check functions for ARRC Desktop Runtime Supervisor.

Performs lightweight health checks against Redis and LiteLLM services.
All functions are synchronous and return quickly — they are designed to
be called from a background thread, never from the Qt GUI thread.
"""

from __future__ import annotations

import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class HealthCheckResult:
    """Result of a health check.

    Attributes:
        healthy: Whether the service responded successfully
        latency_ms: Response latency in milliseconds
        error: Error message, if any
        details: Additional diagnostic details
    """

    healthy: bool
    latency_ms: float = 0.0
    error: str = ""
    details: dict[str, Any] = None  # type: ignore[assignment]


def _now_ms() -> float:
    """Return current time in milliseconds."""
    return time.time() * 1000.0


def check_port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    """Check whether a TCP port is accepting connections.

    Args:
        host: Hostname or IP address
        port: TCP port number
        timeout: Connection timeout in seconds

    Returns:
        True if the port is open, False otherwise
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, socket.timeout):
        return False


def check_redis_health(
    host: str = "localhost",
    port: int = 6379,
    timeout: float = 5.0,
) -> HealthCheckResult:
    """Check whether Redis is reachable and responding to PING.

    Uses the redis-cli command if available, otherwise falls back to a
    raw TCP connection check.

    Args:
        host: Redis host
        port: Redis port
        timeout: Timeout in seconds

    Returns:
        HealthCheckResult with health status and latency
    """
    start = _now_ms()

    # Try redis-cli PING first (more authoritative)
    try:
        result = subprocess.run(
            ["redis-cli", "-h", host, "-p", str(port), "ping"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        latency = _now_ms() - start
        if result.returncode == 0 and "PONG" in result.stdout:
            return HealthCheckResult(
                healthy=True,
                latency_ms=latency,
                details={"method": "redis-cli-ping", "stdout": result.stdout.strip()},
            )
    except (OSError, subprocess.TimeoutExpired):
        pass

    # Fall back to TCP port check
    try:
        with socket.create_connection((host, port), timeout=timeout):
            latency = _now_ms() - start
            return HealthCheckResult(
                healthy=True,
                latency_ms=latency,
                details={"method": "tcp-port"},
            )
    except (OSError, socket.timeout) as exc:
        latency = _now_ms() - start
        return HealthCheckResult(
            healthy=False,
            latency_ms=latency,
            error=str(exc),
            details={"method": "tcp-port-failed"},
        )


def check_litellm_health(
    base_url: str = "http://localhost:4000",
    timeout: float = 5.0,
) -> HealthCheckResult:
    """Check whether the LiteLLM proxy is reachable.

    Attempts a GET request to the LiteLLM health endpoint
    (/health). Falls back to a TCP port check if HTTP fails.

    Args:
        base_url: LiteLLM base URL (e.g. http://localhost:4000)
        timeout: Timeout in seconds

    Returns:
        HealthCheckResult with health status and latency
    """
    start = _now_ms()

    # Try HTTP health check first
    try:
        import urllib.request
        import urllib.error
        import os

        token = os.getenv("LITELLM_MASTER_KEY", "")
        secrets_path = os.path.expanduser("~/.config/arrc/secrets.env")
        if not token and os.path.exists(secrets_path):
            try:
                with open(secrets_path, encoding="utf-8") as secrets_file:
                    for line in secrets_file:
                        if line.startswith("LITELLM_MASTER_KEY="):
                            token = line.split("=", 1)[1].strip()
                            break
            except OSError:
                token = ""
        headers = {"Authorization": f"Bearer {token}"} if token else {}

        health_url = base_url.rstrip("/") + "/health"
        req = urllib.request.Request(health_url, method="GET", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latency = _now_ms() - start
            if resp.status == 200:
                return HealthCheckResult(
                    healthy=True,
                    latency_ms=latency,
                    details={"method": "http-health", "status": resp.status},
                )
            else:
                return HealthCheckResult(
                    healthy=False,
                    latency_ms=latency,
                    error=f"HTTP {resp.status}",
                    details={"method": "http-health", "status": resp.status},
                )
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return HealthCheckResult(
                healthy=True,
                latency_ms=_now_ms() - start,
                details={
                    "method": "http-health",
                    "status": exc.code,
                    "note": "reachable (authentication required)",
                },
            )
    except (OSError, urllib.error.URLError, TimeoutError):
        pass

    # Fall back to TCP port check
    try:
        from urllib.parse import urlparse

        parsed = urlparse(base_url)
        host = parsed.hostname or "localhost"
        port = parsed.port or 4000
        with socket.create_connection((host, port), timeout=timeout):
            latency = _now_ms() - start
            return HealthCheckResult(
                healthy=True,
                latency_ms=latency,
                details={"method": "tcp-port"},
            )
    except (OSError, socket.timeout) as exc:
        latency = _now_ms() - start
        return HealthCheckResult(
            healthy=False,
            latency_ms=latency,
            error=str(exc),
            details={"method": "tcp-port-failed"},
        )


def check_port_open_with_timeout(
    host: str, port: int, timeout: float = 2.0
) -> HealthCheckResult:
    """Check whether a TCP port is open, returning a HealthCheckResult.

    Convenience wrapper around check_port_open that returns a full
    HealthCheckResult object.

    Args:
        host: Hostname or IP address
        port: TCP port number
        timeout: Connection timeout in seconds

    Returns:
        HealthCheckResult
    """
    start = _now_ms()
    healthy = check_port_open(host, port, timeout)
    latency = _now_ms() - start
    return HealthCheckResult(
        healthy=healthy,
        latency_ms=latency,
        error="" if healthy else "port not reachable",
        details={"method": "tcp-port"},
    )
