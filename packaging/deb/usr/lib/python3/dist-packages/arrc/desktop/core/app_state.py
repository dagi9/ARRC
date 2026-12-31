"""Application state for ARRC Desktop Command Center.

Holds the current state of the desktop application, including
backend connection status and retrieved data. All state is read
by UI components on the GUI thread.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ConnectionState:
    """Describes the current backend connection state."""

    connected: bool = False
    connecting: bool = False
    status: str = "disconnected"  # connected, connecting, disconnected, degraded, error
    message: str = ""
    last_error: str | None = None


@dataclass
class AppState:
    """Application-wide state."""

    connection: ConnectionState = field(default_factory=ConnectionState)

    # Backend data
    overview: dict[str, Any] = field(default_factory=dict)
    agents: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    resources: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    # Refresh tracking
    refreshing: bool = False
    last_refresh: float | None = None

    # Backend reference (set after initialization)
    backend_available: bool = False
    initialization_error: str | None = None

    def mark_refresh_started(self) -> None:
        self.refreshing = True

    def mark_refresh_completed(self) -> None:
        self.refreshing = False
        import time

        self.last_refresh = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "connection": {
                "connected": self.connection.connected,
                "connecting": self.connection.connecting,
                "status": self.connection.status,
                "message": self.connection.message,
                "last_error": self.connection.last_error,
            },
            "overview": self.overview,
            "agents": self.agents,
            "tasks": self.tasks,
            "resources": self.resources,
            "artifacts": self.artifacts,
            "refreshing": self.refreshing,
            "last_refresh": self.last_refresh,
            "backend_available": self.backend_available,
            "initialization_error": self.initialization_error,
        }
