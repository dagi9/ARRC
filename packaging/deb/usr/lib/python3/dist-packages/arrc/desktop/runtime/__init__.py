"""Runtime Supervisor package for ARRC Desktop Command Center.

Manages the lifecycle of infrastructure services required by ARRC:
Redis, LiteLLM proxy, ARRC Backend (Orchestrator), and MCP servers.

The Runtime Supervisor is a client-facing infrastructure manager — it
starts, monitors, and stops services but does not become another
orchestration engine. All agent orchestration remains in ARRC Core.
"""

from arrc.desktop.runtime.service_state import ServiceState, ServiceInfo
from arrc.desktop.runtime.health_checks import (
    check_redis_health,
    check_litellm_health,
    check_port_open,
)
from arrc.desktop.runtime.process_manager import ProcessManager
from arrc.desktop.runtime.service_manager import ServiceManager
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor

__all__ = [
    "ServiceState",
    "ServiceInfo",
    "check_redis_health",
    "check_litellm_health",
    "check_port_open",
    "ProcessManager",
    "ServiceManager",
    "RuntimeSupervisor",
]
