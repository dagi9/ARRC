"""MCP Runtime State Model for ARRC Desktop M7.8.

Defines MCP integration states and the associated data model.
These states describe the MCP integration lifecycle from configuration
through active client connection.

States:
- NOT_CONFIGURED: No usable ARRC MCP configuration exists
- CONFIGURED: Kilo configuration contains an ARRC entry
- VALIDATING: Diagnostic verification is running
- READY: Standalone MCP initialization and tool discovery succeeded
- CLIENT_NOT_CONNECTED: MCP is ready, but no active Kilo connection confirmed
- CONNECTED: Active KIO connection positively confirmed
- DEGRADED: Integration exists but one or more health checks fail
- ERROR: Critical integration failure occurred
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class McpState(str, Enum):
    """MCP integration lifecycle states.

    Each state represents a distinct point in the MCP integration
    lifecycle. Transitions between states are driven by the
    MCPVerificationEngine and the agent-side connection status.
    """

    NOT_CONFIGURED = "not_configured"
    CONFIGURED = "configured"
    VALIDATING = "validating"
    READY = "ready"
    CLIENT_NOT_CONNECTED = "client_not_connected"
    CONNECTED = "connected"
    DEGRADED = "degraded"
    ERROR = "error"

    def is_terminal_failure(self) -> bool:
        """Return True if this is a terminal failure state."""
        return self == McpState.ERROR

    def is_active(self) -> bool:
        """Return True if the service is considered running/available."""
        return self in (
            McpState.READY,
            McpState.CLIENT_NOT_CONNECTED,
            McpState.CONNECTED,
            McpState.DEGRADED,
        )

    def is_transient(self) -> bool:
        """Return True if the state is transient (will change)."""
        return self in (
            McpState.VALIDATING,
        )


@dataclass
class McpInfo:
    """Information about MCP integration state.

    Attributes:
        name: Service identifier (e.g. "arrc").
        state: Current lifecycle state.
        healthy: Whether the service passed its last health check.
        pid: Process ID, when applicable (diagnostic subprocess).
        endpoint: Connection endpoint (e.g. "stdio").
        owned: Whether Desktop owns this process (always False for MCP;
            Kilo owns the MCP process).
        last_health_check: ISO timestamp of last successful health check.
        last_error: Last error message, if any.
        start_attempts: Number of start attempts made.
        max_start_attempts: Maximum start attempts before giving up.
        last_verification_time: ISO timestamp of last successful verification.
        last_verification_error: Last verification error message, if any.
        tools_discovered: List of discovered tool names.
        tool_count: Number of tools discovered.
        client_connected: Whether Kilo client connection is confirmed.
        configuration_valid: Whether the MCP configuration is valid.
        executable_valid: Whether the MCP executable is valid.
        initialization_valid: Whether MCP initialization handshake succeeded.
    """

    name: str
    state: McpState = McpState.NOT_CONFIGURED
    healthy: bool = False
    pid: int | None = None
    endpoint: str = ""
    owned: bool = False
    last_health_check: str = ""
    last_error: str = ""
    start_attempts: int = 0
    max_start_attempts: int = 3
    last_verification_time: str = ""
    last_verification_error: str = ""
    tools_discovered: list[str] = field(default_factory=list)
    tool_count: int = 0
    client_connected: bool = False
    configuration_valid: bool = False
    executable_valid: bool = False
    initialization_valid: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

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
            "last_verification_time": self.last_verification_time,
            "last_verification_error": self.last_verification_error,
            "tools_discovered": self.tools_discovered,
            "tool_count": self.tool_count,
            "client_connected": self.client_connected,
            "configuration_valid": self.configuration_valid,
            "executable_valid": self.executable_valid,
            "initialization_valid": self.initialization_valid,
            "metadata": self.metadata,
            "is_active": self.state.is_active(),
            "is_terminal_failure": self.state.is_terminal_failure(),
            "is_transient": self.state.is_transient(),
        }

    def mark_healthy(
        self,
        pid: int | None = None,
        endpoint: str = "",
    ) -> None:
        """Mark the service as healthy with optional pid/endpoint updates."""
        self.state = McpState.READY if self.owned else McpState.CLIENT_NOT_CONNECTED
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
        self.state = McpState.ERROR
        if error:
            self.last_error = error
        self.last_health_check = _now_iso()

    def mark_external(self, pid: int | None = None, endpoint: str = "") -> None:
        """Mark the service as externally owned and running."""
        self.state = McpState.CLIENT_NOT_CONNECTED
        self.healthy = True
        self.owned = False
        self.last_error = ""
        self.last_health_check = _now_iso()
        if pid is not None:
            self.pid = pid
        if endpoint:
            self.endpoint = endpoint

    def mark_configuration_valid(self) -> None:
        """Mark configuration as valid."""
        self.configuration_valid = True

    def mark_executable_valid(self) -> None:
        """Mark executable as valid."""
        self.executable_valid = True

    def mark_initialization_valid(self) -> None:
        """Mark initialization handshake as valid."""
        self.initialization_valid = True

    def mark_client_connected(self) -> None:
        """Mark client connection as confirmed."""
        self.client_connected = True
        self.state = McpState.CONNECTED
        self.healthy = True
        self.last_error = ""
        self.last_health_check = _now_iso()

    def mark_client_disconnected(self) -> None:
        """Mark client connection as disconnected."""
        self.client_connected = False
        if self.state == McpState.CONNECTED:
            self.state = McpState.CLIENT_NOT_CONNECTED


def _now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()