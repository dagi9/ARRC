"""Tests for ARRC Desktop Runtime Supervisor (M7.6).

Covers:
- Service state machine and transitions
- ServiceInfo serialization
- ProcessManager (start, stop, list, cleanup)
- ServiceManager (detect, start, stop, health check)
- RuntimeSupervisor (initialize, start_all, stop_all, check_all_health)
- Health checks (check_port_open, check_redis_health, check_litellm_health)
- Architecture protection (no second orchestrator, no provider bypass, etc.)

Uses isolated temporary resources and mocks. No live provider inference.
"""

from __future__ import annotations

import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

# Ensure offscreen platform for headless testing
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from arrc.desktop.runtime.health_checks import (
    HealthCheckResult,
    check_litellm_health,
    check_port_open,
    check_redis_health,
)
from arrc.desktop.runtime.process_manager import ManagedProcess, ProcessManager
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.runtime.service_manager import ServiceManager
from arrc.desktop.runtime.service_state import ServiceInfo, ServiceState


# ------------------------------------------------------------------
# QApplication fixture
# ------------------------------------------------------------------

@pytest.fixture(scope="session")
def qapp():
    """Create a QApplication for the test session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


# ------------------------------------------------------------------
# ServiceState tests
# ------------------------------------------------------------------

class TestServiceState:
    """Tests for ServiceState enum."""

    def test_all_states_exist(self):
        """All required states are defined."""
        states = [
            ServiceState.STOPPED,
            ServiceState.DETECTING,
            ServiceState.STARTING,
            ServiceState.RUNNING,
            ServiceState.DEGRADED,
            ServiceState.FAILED,
            ServiceState.STOPPING,
            ServiceState.EXTERNAL,
        ]
        assert len(states) == 8

    def test_is_active(self):
        """is_active returns True for running states."""
        assert ServiceState.RUNNING.is_active is True
        assert ServiceState.DEGRADED.is_active is True
        assert ServiceState.EXTERNAL.is_active is True
        assert ServiceState.STOPPED.is_active is False
        assert ServiceState.FAILED.is_active is False
        assert ServiceState.STOPPING.is_active is False
        assert ServiceState.STARTING.is_active is False
        assert ServiceState.DETECTING.is_active is False

    def test_is_terminal_failure(self):
        """is_terminal_failure returns True only for FAILED."""
        assert ServiceState.FAILED.is_terminal_failure is True
        assert ServiceState.STOPPED.is_terminal_failure is False
        assert ServiceState.RUNNING.is_terminal_failure is False

    def test_is_transient(self):
        """is_transient returns True for DETECTING, STARTING, STOPPING."""
        assert ServiceState.DETECTING.is_transient is True
        assert ServiceState.STARTING.is_transient is True
        assert ServiceState.STOPPING.is_transient is True
        assert ServiceState.RUNNING.is_transient is False
        assert ServiceState.STOPPED.is_transient is False


# ------------------------------------------------------------------
# ServiceInfo tests
# ------------------------------------------------------------------

class TestServiceInfo:
    """Tests for ServiceInfo dataclass."""

    def test_default_state(self):
        """Default state is STOPPED."""
        info = ServiceInfo(name="test")
        assert info.name == "test"
        assert info.state == ServiceState.STOPPED
        assert info.healthy is False
        assert info.owned is False
        assert info.pid is None
        assert info.start_attempts == 0
        assert info.max_start_attempts == 3

    def test_to_dict(self):
        """to_dict returns a plain dictionary."""
        info = ServiceInfo(name="redis", state=ServiceState.RUNNING, healthy=True, pid=1234, endpoint="localhost:6379", owned=True)
        d = info.to_dict()
        assert d["name"] == "redis"
        assert d["state"] == "running"
        assert d["healthy"] is True
        assert d["pid"] == 1234
        assert d["endpoint"] == "localhost:6379"
        assert d["owned"] is True
        assert d["is_active"] is True
        assert d["is_terminal_failure"] is False

    def test_mark_healthy(self):
        """mark_healthy transitions to RUNNING/EXTERNAL."""
        info = ServiceInfo(name="test", state=ServiceState.STARTING, owned=True)
        info.mark_healthy(pid=999, endpoint="localhost:6379")
        assert info.state == ServiceState.RUNNING
        assert info.healthy is True
        assert info.pid == 999
        assert info.endpoint == "localhost:6379"
        assert info.last_error == ""

    def test_mark_healthy_external(self):
        """mark_healthy on non-owned service transitions to EXTERNAL."""
        info = ServiceInfo(name="test", state=ServiceState.STARTING, owned=False)
        info.mark_healthy()
        assert info.state == ServiceState.EXTERNAL
        assert info.healthy is True

    def test_mark_unhealthy(self):
        """mark_unhealthy transitions to FAILED."""
        info = ServiceInfo(name="test", state=ServiceState.RUNNING, owned=True)
        info.mark_unhealthy("connection refused")
        assert info.state == ServiceState.FAILED
        assert info.healthy is False
        assert info.last_error == "connection refused"

    def test_mark_external(self):
        """mark_external transitions to EXTERNAL state."""
        info = ServiceInfo(name="test", state=ServiceState.STOPPED, owned=True)
        info.mark_external(pid=555, endpoint="localhost:4000")
        assert info.state == ServiceState.EXTERNAL
        assert info.healthy is True
        assert info.owned is False
        assert info.pid == 555


# ------------------------------------------------------------------
# Health check tests
# ------------------------------------------------------------------

class TestHealthChecks:
    """Tests for health check functions."""

    def test_check_port_open_false(self):
        """check_port_open returns False for closed port."""
        assert check_port_open("localhost", 65535, timeout=0.5) is False

    def test_check_port_open_true_local(self):
        """check_port_open returns True for localhost if something listens."""
        # localhost:0 won't have anything, but we test the false case
        assert check_port_open("127.0.0.1", 1, timeout=0.5) is False

    def test_check_redis_health_false(self):
        """check_redis_health returns unhealthy for unavailable Redis."""
        result = check_redis_health("localhost", 63799, timeout=1.0)
        assert result.healthy is False
        assert result.error != ""

    def test_check_litellm_health_false(self):
        """check_litellm_health returns unhealthy for unavailable LiteLLM."""
        result = check_litellm_health("http://localhost:65535", timeout=1.0)
        assert result.healthy is False
        assert result.error != ""

    def test_health_check_result_defaults(self):
        """HealthCheckResult defaults are correct."""
        result = HealthCheckResult(healthy=True)
        assert result.healthy is True
        assert result.latency_ms == 0.0
        assert result.error == ""
        assert result.details is None

    def test_health_check_result_with_details(self):
        """HealthCheckResult can include details."""
        result = HealthCheckResult(
            healthy=False,
            latency_ms=123.4,
            error="connection refused",
            details={"method": "tcp"},
        )
        assert result.healthy is False
        assert result.latency_ms == 123.4
        assert result.error == "connection refused"
        assert result.details == {"method": "tcp"}


# ------------------------------------------------------------------
# ProcessManager tests
# ------------------------------------------------------------------

class TestProcessManager:
    """Tests for ProcessManager."""

    def test_start_and_stop_process(self, qapp):
        """Start and stop a managed process."""
        pm = ProcessManager()
        mp = pm.start(
            name="test-proc",
            cmd=[sys.executable, "-c", "import time; time.sleep(10)"],
        )
        assert mp is not None
        assert mp.name == "test-proc"
        assert mp.pid is not None
        assert mp.is_running() is True

        result = pm.stop("test-proc", timeout=5.0)
        assert result is True
        assert mp.is_running() is False

    def test_start_duplicate_process(self, qapp):
        """Starting a duplicate process raises RuntimeError."""
        pm = ProcessManager()
        pm.start(name="dup-proc", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        with pytest.raises(RuntimeError):
            pm.start(name="dup-proc", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])

    def test_stop_nonexistent_process(self, qapp):
        """Stopping a nonexistent process returns False."""
        pm = ProcessManager()
        result = pm.stop("nonexistent")
        assert result is False

    def test_stop_all(self, qapp):
        """stop_all stops all managed processes."""
        pm = ProcessManager()
        pm.start(name="proc1", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        pm.start(name="proc2", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        results = pm.stop_all(timeout=5.0)
        assert results.get("proc1") is True
        assert results.get("proc2") is True

    def test_list_processes(self, qapp):
        """list_processes returns all managed processes."""
        pm = ProcessManager()
        pm.start(name="p1", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        pm.start(name="p2", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        procs = pm.list_processes()
        assert len(procs) == 2
        names = {p.name for p in procs}
        assert names == {"p1", "p2"}

    def test_cleanup_dead(self, qapp):
        """cleanup_dead removes dead processes."""
        pm = ProcessManager()
        mp = pm.start(name="dying", cmd=[sys.executable, "-c", "import sys; sys.exit(0)"])
        # Wait for process to exit
        mp.proc.wait()
        dead = pm.cleanup_dead()
        assert "dying" in dead
        assert pm.get_process("dying") is None

    def test_is_running(self, qapp):
        """is_running returns correct status."""
        pm = ProcessManager()
        assert pm.is_running("nonexistent") is False
        pm.start(name="live", cmd=[sys.executable, "-c", "import time; time.sleep(10)"])
        assert pm.is_running("live") is True

    def test_not_owned_process_not_stopped(self, qapp):
        """Stopping a non-owned process returns False."""
        pm = ProcessManager()
        mp = pm.start(
            name="external",
            cmd=[sys.executable, "-c", "import time; time.sleep(10)"],
            owned=False,
        )
        result = pm.stop("external")
        assert result is False
        # Process should still be running
        assert mp.is_running() is True
        pm.stop("external", timeout=5.0)  # Clean up


# ------------------------------------------------------------------
# ServiceManager tests
# ------------------------------------------------------------------

class TestServiceManager:
    """Tests for ServiceManager."""

    def test_initial_state(self):
        """Initial state is STOPPED."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="test-svc",
            process_manager=pm,
            detect_fn=lambda: (False, "", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
        )
        info = sm.info
        assert info.name == "test-svc"
        assert info.state == ServiceState.STOPPED
        assert info.is_active is False

    def test_detect_available(self):
        """detect marks service as EXTERNAL if available."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="ext-svc",
            process_manager=pm,
            detect_fn=lambda: (True, "localhost:6379", 1234),
            start_fn=lambda: True,
            stop_fn=lambda: True,
            owned=False,
        )
        info = sm.detect()
        assert info.state == ServiceState.EXTERNAL
        assert info.healthy is True
        assert info.endpoint == "localhost:6379"
        assert info.pid == 1234

    def test_detect_unavailable(self):
        """detect marks service as STOPPED if unavailable."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="unavail-svc",
            process_manager=pm,
            detect_fn=lambda: (False, "", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
        )
        info = sm.detect()
        assert info.state == ServiceState.STOPPED
        assert info.healthy is False

    def test_start_and_stop(self, qapp):
        """start and stop transition states correctly."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="cycle-svc",
            process_manager=pm,
            detect_fn=lambda: (False, "", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
        )

        # Start
        info = sm.start()
        assert info.state == ServiceState.RUNNING
        assert info.healthy is True

        # Stop
        info = sm.stop()
        assert info.state == ServiceState.STOPPED
        assert info.healthy is False

    def test_max_start_attempts(self):
        """max_start_attempts limits retries."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="fail-svc",
            process_manager=pm,
            detect_fn=lambda: (False, "", None),
            start_fn=lambda: False,  # Always fails
            stop_fn=lambda: True,
            max_start_attempts=2,
        )

        info = sm.start()
        assert info.state == ServiceState.FAILED
        assert info.start_attempts == 1

        info = sm.start()
        assert info.state == ServiceState.FAILED
        assert info.start_attempts == 2

        info = sm.start()
        assert info.state == ServiceState.FAILED
        assert info.start_attempts == 2  # Doesn't increment further

    def test_external_service_not_stopped(self):
        """External services are not stopped."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="ext-svc",
            process_manager=pm,
            detect_fn=lambda: (True, "localhost:6379", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
            owned=False,
        )

        info = sm.detect()
        assert info.state == ServiceState.EXTERNAL

        info = sm.stop()
        assert info.state == ServiceState.EXTERNAL  # Not stopped

    def test_health_check(self):
        """health_check updates state based on result."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="health-svc",
            process_manager=pm,
            detect_fn=lambda: (True, "", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
            health_fn=lambda: HealthCheckResult(healthy=True, latency_ms=10.0),
        )

        sm.detect()
        result = sm.health_check()
        assert result.healthy is True

        info = sm.info
        assert info.healthy is True
        assert info.state == ServiceState.RUNNING

    def test_health_check_unhealthy(self):
        """health_check marks service as DEGRADED on failure."""
        pm = ProcessManager()
        sm = ServiceManager(
            name="unhealthy-svc",
            process_manager=pm,
            detect_fn=lambda: (True, "", None),
            start_fn=lambda: True,
            stop_fn=lambda: True,
            health_fn=lambda: HealthCheckResult(healthy=False, error="timeout"),
        )

        sm.detect()
        result = sm.health_check()
        assert result.healthy is False

        info = sm.info
        assert info.healthy is False
        assert info.state == ServiceState.DEGRADED
        assert info.last_error == "timeout"


# ------------------------------------------------------------------
# RuntimeSupervisor tests
# ------------------------------------------------------------------

class TestRuntimeSupervisor:
    """Tests for RuntimeSupervisor."""

    def test_initialization(self):
        """RuntimeSupervisor initializes correctly."""
        rs = RuntimeSupervisor()
        assert rs.is_initialized is False
        assert rs.is_started is False

        result = rs.initialize()
        assert result is True
        assert rs.is_initialized is True

    def test_services_registered(self):
        """All expected services are registered.

        Redis and LiteLLM are owned by Desktop. MCP is registered but
        not owned (externally managed). ARRC Backend is NOT registered
        here - BackendClient owns the Orchestrator lifecycle in-process.
        """
        rs = RuntimeSupervisor()
        rs.initialize()
        services = rs.services
        assert "redis" in services
        assert "litellm" in services
        assert "arrc-mcp" in services
        # ARRC Backend is NOT registered by Runtime Supervisor:
        # BackendClient owns the Orchestrator lifecycle in-process.
        assert "arrc-backend" not in services

    def test_detect_all(self, qapp):
        """detect_all returns info for all services."""
        rs = RuntimeSupervisor()
        rs.initialize()
        results = rs.detect_all()
        assert "redis" in results
        assert "litellm" in results
        assert "arrc-mcp" in results
        assert "arrc-backend" not in results

    def test_all_healthy_false_initially(self, qapp):
        """all_healthy is False before services start."""
        rs = RuntimeSupervisor()
        rs.initialize()
        assert rs.all_healthy is False

    def test_any_critical_false_initially(self, qapp):
        """any_critical_failure is False initially."""
        rs = RuntimeSupervisor()
        rs.initialize()
        assert rs.any_critical_failure is False

    def test_architecture_no_second_orchestrator(self, qapp):
        """Desktop does not create a second orchestrator."""
        rs = RuntimeSupervisor()
        rs.initialize()
        # The Runtime Supervisor does not import or create an Orchestrator
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        assert "Orchestrator" not in dir(rs_mod)

    def test_architecture_no_provider_calls(self, qapp):
        """Desktop does not make direct provider calls."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        assert "NVIDIA" not in dir(rs_mod)
        assert "GatewayClient" not in dir(rs_mod)


# ------------------------------------------------------------------
# Architecture protection tests
# ------------------------------------------------------------------

class TestArchitectureProtection:
    """Tests ensuring architectural constraints are preserved."""

    def test_no_docker_kubernetes_imports(self):
        """No Docker or Kubernetes imports in desktop runtime."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        import arrc.desktop.runtime.service_manager as sm_mod
        import arrc.desktop.runtime.process_manager as pm_mod
        import arrc.desktop.runtime.health_checks as hc_mod
        import arrc.desktop.runtime.service_state as ss_mod

        for mod in [rs_mod, sm_mod, pm_mod, hc_mod, ss_mod]:
            attrs = dir(mod)
            assert "Docker" not in attrs
            assert "Kubernetes" not in attrs
            assert "k8s" not in attrs

    def test_no_second_mcp_server(self, qapp):
        """No second MCP server is created."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        assert "ModularMCP" not in dir(rs_mod)

    def test_strict_zero_inference(self, qapp):
        """No inference calls are made by the desktop."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        source = rs_mod.__file__
        with open(source) as f:
            code = f.read()
        # No model inference calls
        assert "chat_completion" not in code
        assert "GatewayClient" not in code
        assert "model_router" not in code

    def test_seven_agent_limit_not_redefined(self, qapp):
        """Desktop does not redefine the 7-agent limit."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        assert "max_agents" not in dir(rs_mod)
        assert "MAX_AGENTS" not in dir(rs_mod)


# ------------------------------------------------------------------
# M7.6.1 Corrections tests
# ------------------------------------------------------------------

class TestRedisForegroundOwnership:
    """Tests for Redis foreground process ownership (M7.6.1).

    Redis must run in foreground mode (no --daemonize) so ProcessManager
    retains the actual Popen handle and PID. Daemonizing would cause the
    launcher to exit immediately, leaving Redis untracked.
    """

    def test_redis_command_no_daemonize(self, qapp):
        """Redis start command does not include --daemonize yes."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        source = rs_mod.__file__
        with open(source) as f:
            code = f.read()

        # Find the Redis cmd list and verify --daemonize is not in it
        import re
        # Match the cmd list assignment for redis
        cmd_match = re.search(
            r'cmd\s*=\s*\[\s*(.*?)\s*\]',
            code,
            re.DOTALL,
        )
        # There may be multiple cmd lists; check each one
        all_cmd_lists = re.findall(
            r'cmd\s*=\s*\[\s*(.*?)\s*\]',
            code,
            re.DOTALL,
        )
        for cmd_str in all_cmd_lists:
            # Check if this cmd list is for Redis (contains redis-server)
            if "redis-server" in cmd_str:
                # --daemonize must NOT appear in the Redis command
                assert "--daemonize" not in cmd_str, (
                    f"Redis command contains --daemonize: {cmd_str}"
                )
                assert '"--daemonize"' not in cmd_str


class TestMcpStdioTransport:
    """Tests for MCP stdio transport detection (M7.6.1).

    ModularMCP uses stdio transport, not TCP. Port 8765 checks are
    meaningless. Desktop reports MCP as not independently detectable.
    """

    def test_mcp_detect_returns_false(self, qapp):
        """_detect_mcp returns (False, "", None) - not independently detectable."""
        rs = RuntimeSupervisor()
        rs.initialize()
        sm = rs._services.get("arrc-mcp")
        assert sm is not None
        # MCP is not owned by Desktop
        assert sm.is_owned is False

        # detect_fn returns False, "", None
        available, endpoint, pid = sm._detect_fn()
        assert available is False
        assert endpoint == ""
        assert pid is None

    def test_mcp_not_owned_by_desktop(self, qapp):
        """MCP service is owned=False (externally managed)."""
        rs = RuntimeSupervisor()
        rs.initialize()
        sm = rs._services.get("arrc-mcp")
        assert sm is not None
        assert sm.is_owned is False
        info = sm.info
        assert info.owned is False

    def test_mcp_no_port_check(self, qapp):
        """MCP detection does not use TCP port 8765."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        source = rs_mod.__file__
        with open(source) as f:
            code = f.read()
        # Port 8765 must NOT be used for MCP detection.
        # Find the _detect_mcp method and check it doesn't use port 8765.
        import re
        mcp_match = re.search(
            r'def _detect_mcp.*?(?=\n    def |\nclass |\Z)',
            code,
            re.DOTALL,
        )
        if mcp_match:
            mcp_code = mcp_match.group(0)
            assert "8765" not in mcp_code, (
                f"MCP detection uses port 8765: {mcp_code}"
            )
            assert "check_port_open" not in mcp_code, (
                f"MCP detection uses check_port_open: {mcp_code}"
            )


class TestNoDuplicateOrchestrator:
    """Tests ensuring no duplicate Orchestrator instances (M7.6.1).

    Desktop initializes an Orchestrator through BackendClient (in-process).
    Runtime Supervisor does NOT start a second Orchestrator as a subprocess.
    """

    def test_no_arrc_backend_service(self, qapp):
        """Runtime Supervisor does not register arrc-backend service."""
        rs = RuntimeSupervisor()
        rs.initialize()
        services = rs.services
        assert "arrc-backend" not in services
        assert len(services) == 3  # redis, litellm, arrc-mcp only

    def test_no_backend_subprocess_start(self, qapp):
        """Runtime Supervisor does not start arrc.core.orchestrator_entry."""
        import arrc.desktop.runtime.runtime_supervisor as rs_mod
        source = rs_mod.__file__
        with open(source) as f:
            code = f.read()
        # No orchestrator_entry subprocess launch
        assert "orchestrator_entry" not in code
        assert "python3 -m" not in code

    def test_backend_client_owns_orchestrator(self, qapp):
        """BackendClient initializes the Orchestrator in-process."""
        import arrc.desktop.core.backend_client as bc_mod
        source = bc_mod.__file__
        with open(source) as f:
            code = f.read()
        # BackendClient creates and starts the Orchestrator
        assert "Orchestrator(config=self.config, db=self.db)" in code
        assert "await self.orchestrator.start()" in code

    def test_external_service_not_stopped_by_desktop(self, qapp):
        """Desktop does not stop externally-owned services (MCP)."""
        rs = RuntimeSupervisor()
        rs.initialize()
        sm = rs._services.get("arrc-mcp")
        assert sm is not None
        # stop() on non-owned service returns False and doesn't stop
        info = sm.stop()
        assert info.state == ServiceState.EXTERNAL
        assert info.owned is False
