"""Runtime Supervisor for ARRC Desktop Command Center.

Coordinates the lifecycle of infrastructure services required by ARRC:
Redis, LiteLLM proxy, ARRC Backend (Orchestrator), and MCP servers.

The Runtime Supervisor is a client-facing infrastructure manager — it
starts, monitors, and stops services but does not become another
orchestration engine. All agent orchestration remains in ARRC Core.

Architecture:
    Desktop -> Runtime Supervisor -> Redis / LiteLLM -> ARRC Backend

Key design principles:
- Exactly one active ARRC Orchestrator instance per Desktop session
- No duplicate LiteLLM or Redis processes
- Never terminate externally-owned services
- All long-running operations execute outside the Qt GUI thread
- Strict $0 inference policy preserved
"""

from __future__ import annotations

import os
import shutil
import socket
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Signal

from arrc.core.config import ARRCConfig, load_config
from arrc.core.logging import logger
from arrc.desktop.runtime.dependency_manager import (
    DependencyManager,
    DependencyHealth,
    DependencyStatus,
    DependencyCategory,
    DistributionType,
    detect_distribution,
)
from arrc.desktop.runtime.health_checks import (
    HealthCheckResult,
    check_litellm_health,
    check_port_open,
    check_redis_health,
)
from arrc.desktop.runtime.process_manager import ProcessManager
from arrc.desktop.runtime.service_manager import ServiceManager
from arrc.desktop.runtime.service_state import ServiceInfo, ServiceState


class RuntimeSupervisor(QObject):
    """Coordinates infrastructure service lifecycle for ARRC Desktop.

    Manages Redis, LiteLLM, ARRC Backend, and MCP servers. All
    operations run on background threads; results are delivered to
    the Qt GUI thread via signals.

    Signals:
        service_state_changed: Emitted when any service changes state
        service_healthy: Emitted when a service passes health check
        service_unhealthy: Emitted when a service fails health check
        supervisor_started: Emitted when initialization completes
        supervisor_stopped: Emitted when shutdown completes
        supervisor_error: Emitted on critical errors
        bootstrap_progress: Emitted during bootstrap (step_name, progress_0_100)
        bootstrap_completed: Emitted when bootstrap completes (success, report)
        dependency_health_changed: Emitted when dependency health changes
        service_starting: Emitted when a service starts
        service_started: Emitted when a service finishes starting
        service_failed: Emitted when a service fails to start
        """

    service_state_changed = Signal(str)  # service name
    service_healthy = Signal(str)        # service name
    service_unhealthy = Signal(str)      # service name
    supervisor_started = Signal()
    supervisor_stopped = Signal()
    supervisor_error = Signal(str)       # error message
    bootstrap_progress = Signal(str, int)  # step_name, progress
    bootstrap_completed = Signal(bool, dict)  # success, report
    dependency_health_changed = Signal(str, dict)  # name, health_dict
    service_starting = Signal(str)       # service name
    service_started = Signal(str, bool)  # name, success
    service_failed = Signal(str, str)    # name, error_message

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

        self._process_manager = ProcessManager()
        self._services: dict[str, ServiceManager] = {}
        self._lock = threading.Lock()
        self._config: ARRCConfig | None = None
        self._initialized = False
        self._started = False

        # Dependency manager for automated installation/bootstrap
        self._dep_manager = DependencyManager(detect_distribution())

        # Health check interval (seconds)
        self._health_check_interval = 15.0
        self._health_timer: threading.Thread | None = None
        self._health_stop = threading.Event()

        # Bootstrap thread
        self._bootstrap_thread: threading.Thread | None = None
        self._bootstrap_stop = threading.Event()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def is_initialized(self) -> bool:
        """Return True if the supervisor has been initialized."""
        return self._initialized

    @property
    def is_started(self) -> bool:
        """Return True if start() has been called."""
        return self._started

    @property
    def services(self) -> dict[str, ServiceInfo]:
        """Return current info for all services (thread-safe)."""
        with self._lock:
            return {name: sm.info for name, sm in self._services.items()}

    @property
    def service_info(self, name: str) -> ServiceInfo | None:
        """Return info for a specific service."""
        with self._lock:
            sm = self._services.get(name)
            if sm is None:
                return None
            return sm.info

    @property
    def all_healthy(self) -> bool:
        """Return True if all owned services are healthy."""
        with self._lock:
            return all(sm.is_healthy for sm in self._services.values())

    @property
    def any_critical_failure(self) -> bool:
        """Return True if any owned service has terminally failed."""
        with self._lock:
            return any(
                sm.info.state.is_terminal_failure and sm.is_owned
                for sm in self._services.values()
            )

    @property
    def dependency_manager(self) -> DependencyManager:
        """Return the dependency manager instance."""
        return self._dep_manager

    @property
    def distribution(self) -> DistributionType:
        """Return the detected distribution type."""
        return self._dep_manager.distribution

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    def initialize(self, config: ARRCConfig | None = None) -> bool:
        """Initialize the Runtime Supervisor.

        Loads configuration, registers all services, and performs
        initial detection. Does not start any services.

        Args:
            config: ARRC configuration (loaded if not provided)

        Returns:
            True on success
        """
        try:
            if config is None:
                config = load_config()
            self._config = config

            self._register_services()
            self._initialized = True

            # Perform initial detection
            self.detect_all()

            logger.info(
                "Runtime Supervisor initialized",
                extra={
                    "component": "runtime_supervisor",
                    "services": list(self._services.keys()),
                    "distribution": self._dep_manager.distribution.value,
                },
            )
            self.supervisor_started.emit()
            return True

        except Exception as exc:  # noqa: BLE001
            error_msg = str(exc)
            logger.error(
                "Runtime Supervisor initialization failed",
                extra={"component": "runtime_supervisor", "error": error_msg},
            )
            self.supervisor_error.emit(error_msg)
            return False

    def _register_services(self) -> None:
        """Register all infrastructure services."""
        config = self._config
        if config is None:
            raise RuntimeError("Configuration not loaded")

        # --- Redis ---
        redis_config = config.redis
        self._register_service(
            name="redis",
            detect_fn=lambda: self._detect_redis(
                redis_config.host, redis_config.port
            ),
            start_fn=lambda: self._start_redis(redis_config),
            stop_fn=self._stop_redis,
            health_fn=lambda: check_redis_health(
                redis_config.host, redis_config.port, timeout=3.0
            ),
            owned=True,
        )

        # --- LiteLLM ---
        litellm_config = config.litellm
        self._register_service(
            name="litellm",
            detect_fn=lambda: self._detect_litellm(litellm_config),
            start_fn=lambda: self._start_litellm(litellm_config),
            stop_fn=self._stop_litellm,
            health_fn=lambda: check_litellm_health(
                litellm_config.base_url, timeout=5.0
            ),
            owned=True,
        )

        # --- ARRC Backend (Orchestrator) ---
        # NOT managed by Runtime Supervisor. BackendClient owns the
        # Orchestrator lifecycle in-process (see backend_client.py).
        # Registering it here would create a second orchestrator
        # instance (subprocess + in-process), violating the single
        # orchestration rule.

        # --- MCP Server ---
        # Not auto-started or owned by Desktop. MCP is managed externally
        # (by Kilo or the user). Full MCP onboarding remains M7.7.
        self._register_service(
            name="arrc-mcp",
            detect_fn=self._detect_mcp,
            start_fn=self._start_mcp,
            stop_fn=self._stop_mcp,
            health_fn=None,
            owned=False,
        )

    def _register_service(
        self,
        name: str,
        detect_fn: Callable[[], tuple[bool, str, int | None]],
        start_fn: Callable[[], bool],
        stop_fn: Callable[[], bool],
        health_fn: Callable[[], HealthCheckResult] | None = None,
        owned: bool = True,
        max_start_attempts: int = 3,
    ) -> None:
        """Register a service with the supervisor."""
        sm = ServiceManager(
            name=name,
            process_manager=self._process_manager,
            detect_fn=detect_fn,
            start_fn=start_fn,
            stop_fn=stop_fn,
            health_fn=health_fn,
            owned=owned,
            max_start_attempts=max_start_attempts,
        )
        with self._lock:
            self._services[name] = sm

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def detect_all(self) -> dict[str, ServiceInfo]:
        """Detect the state of all registered services.

        Returns a dictionary mapping service name to ServiceInfo.
        """
        results: dict[str, ServiceInfo] = {}
        with self._lock:
            services = list(self._services.items())

        for name, sm in services:
            info = sm.detect()
            results[name] = info
            self._emit_state_changed(name)

        return results

    def detect_service(self, name: str) -> ServiceInfo | None:
        """Detect the state of a specific service."""
        with self._lock:
            sm = self._services.get(name)
            if sm is None:
                return None
        info = sm.detect()
        self._emit_state_changed(name)
        return info

    # ------------------------------------------------------------------
    # Start / Stop
    # ------------------------------------------------------------------

    def start_all(self) -> None:
        """Start all services in dependency order asynchronously.

        Order: Redis -> LiteLLM -> ARRC Backend -> MCP

        This method returns immediately; results are delivered via signals:
        - service_starting(name): service is starting
        - service_started(name, success): service started (or failed)
        - service_failed(name, error): service failed to start
        """
        if not self._initialized:
            raise RuntimeError("Runtime Supervisor not initialized")

        with self._lock:
            self._started = True

        # Dependency order: Redis first, then LiteLLM, then Backend, then MCP
        start_order = ["redis", "litellm", "arrc-backend", "arrc-mcp"]

        # Start services sequentially in background thread
        thread = threading.Thread(target=self._start_services_sequential, args=(start_order,), daemon=True)
        thread.start()

    def _start_services_sequential(self, start_order: list[str]) -> None:
        """Start services sequentially in a background thread."""
        for name in start_order:
            sm = self._services.get(name)
            if sm is None:
                continue

            # Skip if already running or externally owned and available
            with self._lock:
                info = sm.info
                if info.state.is_active:
                    self.service_started.emit(name, True)
                    continue

            # Emit starting signal
            self.service_starting.emit(name)

            # Start service (this will block in background thread)
            info = sm.start()

            # Emit result
            if info.state.is_active:
                self.service_started.emit(name, True)
            else:
                self.service_failed.emit(name, info.last_error or "Unknown error")
                # If a critical service failed, stop trying to start dependents
                if info.state.is_terminal_failure and self._services[name].is_owned:
                    logger.error(
                        f"Critical service '{name}' failed to start",
                        extra={"component": "runtime_supervisor", "service": name},
                    )
                    break

    def start_service(self, name: str) -> ServiceInfo | None:
        """Start a specific service asynchronously."""
        if not self._initialized:
            raise RuntimeError("Runtime Supervisor not initialized")

        with self._lock:
            sm = self._services.get(name)
            if sm is None:
                return None

        # Start in background thread
        thread = threading.Thread(target=self._start_single_service, args=(name,), daemon=True)
        thread.start()

        # Return current info immediately (will be updated when start completes)
        with self._lock:
            return self._services[name].info

    def _start_single_service(self, name: str) -> None:
        """Start a single service in background thread."""
        self.service_starting.emit(name)
        sm = self._services.get(name)
        if sm is None:
            return
        info = sm.start()
        if info.state.is_active:
            self.service_started.emit(name, True)
        else:
            self.service_failed.emit(name, info.last_error or "Unknown error")

    def stop_all(self) -> dict[str, bool]:
        """Stop all owned services in reverse dependency order.

        Returns a dictionary mapping service name to stop result.
        External services are not stopped.
        """
        with self._lock:
            self._started = False
            self._health_stop.set()

        # Reverse dependency order: MCP -> Backend -> LiteLLM -> Redis
        stop_order = ["arrc-mcp", "arrc-backend", "litellm", "redis"]

        results: dict[str, bool] = {}
        for name in stop_order:
            sm = self._services.get(name)
            if sm is None:
                continue

            info = sm.info
            if not sm.is_owned:
                results[name] = True  # External services are left running
                continue

            if info.state in (ServiceState.STOPPED, ServiceState.FAILED):
                results[name] = True
                continue

            info = sm.stop()
            results[name] = info.state == ServiceState.STOPPED
            self._emit_state_changed(name)

        return results

    def stop_service(self, name: str) -> ServiceInfo | None:
        """Stop a specific service."""
        with self._lock:
            sm = self._services.get(name)
            if sm is None:
                return None
            if not sm.is_owned:
                return sm.info

        info = sm.stop()
        self._emit_state_changed(name)
        return info

    # ------------------------------------------------------------------
    # Health monitoring
    # ------------------------------------------------------------------

    def start_health_monitoring(self) -> None:
        """Start periodic health checks in a background thread."""
        if self._health_timer is not None and self._health_timer.is_alive():
            return

        self._health_stop.clear()
        self._health_timer = threading.Thread(
            target=self._health_monitor_loop,
            daemon=True,
            name="runtime-health-monitor",
        )
        self._health_timer.start()

    def stop_health_monitoring(self) -> None:
        """Stop the health monitoring thread."""
        self._health_stop.set()
        if self._health_timer is not None:
            self._health_timer.join(timeout=5.0)
            self._health_timer = None

    def _health_monitor_loop(self) -> None:
        """Background health check loop."""
        while not self._health_stop.is_set():
            self._health_stop.wait(self._health_check_interval)
            if self._health_stop.is_set():
                break

            try:
                self.check_all_health()
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "Health monitor error",
                    extra={"component": "runtime_supervisor", "error": str(exc)},
                )

    def check_all_health(self) -> dict[str, HealthCheckResult | None]:
        """Run health checks on all services.

        Returns a dictionary mapping service name to HealthCheckResult.
        """
        results: dict[str, HealthCheckResult | None] = {}
        with self._lock:
            services = list(self._services.items())

        for name, sm in services:
            result = sm.health_check()
            results[name] = result

            if result is not None:
                if result.healthy:
                    self.service_healthy.emit(name)
                else:
                    self.service_unhealthy.emit(name)

        return results

    def check_service_health(self, name: str) -> HealthCheckResult | None:
        """Run a health check on a specific service."""
        with self._lock:
            sm = self._services.get(name)
            if sm is None:
                return None

        result = sm.health_check()
        if result is not None:
            if result.healthy:
                self.service_healthy.emit(name)
            else:
                self.service_unhealthy.emit(name)
        return result

    # ------------------------------------------------------------------
    # Dependency Management (NEW)
    # ------------------------------------------------------------------

    def check_dependency_health(self, name: str, force: bool = False) -> DependencyHealth:
        """Check health of a specific dependency."""
        health = self._dep_manager.check_dependency(name, force=force)
        self.dependency_health_changed.emit(name, health.to_dict())
        return health

    def check_all_dependencies(self) -> dict[str, DependencyHealth]:
        """Check health of all registered dependencies."""
        results = self._dep_manager.check_all_dependencies()
        for name, health in results.items():
            self.dependency_health_changed.emit(name, health.to_dict())
        return results

    def get_dependency_health_summary(self) -> dict[str, Any]:
        """Get a summary of all dependency health."""
        return self._dep_manager.get_health_summary()

    def install_mandatory_system_dependencies(
        self,
        assume_yes: bool = False,
        require_sudo: bool = True,
        progress_callback: Optional[Callable[[str, int], None]] = None
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Install all mandatory system dependencies via apt.

        Only works on Debian-based distributions. For other distributions,
        returns instructions for manual installation.
        """
        if self._dep_manager.is_debian_package or self._dep_manager.is_development:
            def wrapped_callback(step: str, progress: float):
                if progress_callback:
                    progress_callback(step, int(progress))

            success, results = self._dep_manager.install_mandatory_system_deps(
                assume_yes=assume_yes, require_sudo=require_sudo
            )
            # Refresh health after installation
            self.check_all_dependencies()
            return success, results
        else:
            # For AppImage, portable, wheel - provide instructions
            mandatory = self._dep_manager.get_dependencies_by_category(DependencyCategory.MANDATORY_SYSTEM)
            instructions = []
            for spec in mandatory:
                instructions.append({
                    "package": spec.name,
                    "install_command": spec.install_command_apt,
                    "manual": True
                })
            return False, [{
                "error": "Not a Debian-based installation",
                "distribution": self._dep_manager.distribution.value,
                "manual_instructions": instructions
            }]

    def install_litellm(self, version: str = "1.49.0") -> tuple[bool, str]:
        """Install LiteLLM in isolated virtual environment."""
        return self._dep_manager.install_litellm(version)

    def start_litellm_managed(self) -> tuple[bool, str]:
        """Start ARRC-managed LiteLLM from venv."""
        return self._dep_manager.start_litellm()

    def stop_litellm_managed(self) -> bool:
        """Stop ARRC-managed LiteLLM."""
        return self._dep_manager.stop_litellm()

    def start_redis_managed(self) -> tuple[bool, str]:
        """Start ARRC-managed Redis."""
        if self._config is None:
            return False, "Configuration not loaded"
        return self._dep_manager.start_redis(
            self._config.redis.host, self._config.redis.port, self._config.redis.password
        )

    def stop_redis_managed(self) -> bool:
        """Stop ARRC-managed Redis."""
        return self._dep_manager.stop_redis()

    def detect_existing_redis(self) -> dict[str, Any]:
        """Detect existing Redis installation."""
        return self._dep_manager.detect_existing_redis()

    # ------------------------------------------------------------------
    # First-Run Bootstrap (NEW)
    # ------------------------------------------------------------------

    def run_bootstrap(
        self,
        interactive: bool = True,
        progress_callback: Optional[Callable[[str, int], None]] = None
    ) -> None:
        """Run the first-run bootstrap sequence in a background thread.

        Emits bootstrap_progress and bootstrap_completed signals.
        """
        if self._bootstrap_thread is not None and self._bootstrap_thread.is_alive():
            logger.warning("Bootstrap already running")
            return

        self._bootstrap_stop.clear()

        def bootstrap_worker():
            try:
                def wrapped_callback(step: str, progress: float):
                    if progress_callback:
                        progress_callback(step, int(progress))
                    self.bootstrap_progress.emit(step, int(progress))

                success, report = self._dep_manager.run_first_bootstrap(
                    progress_callback=wrapped_callback,
                    interactive=interactive
                )

                self.bootstrap_completed.emit(success, report)

            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "Bootstrap failed",
                    extra={"component": "runtime_supervisor", "error": str(exc)}
                )
                self.bootstrap_completed.emit(False, {"error": str(exc)})

        self._bootstrap_thread = threading.Thread(
            target=bootstrap_worker,
            daemon=True,
            name="arrc-bootstrap",
        )
        self._bootstrap_thread.start()

    def cancel_bootstrap(self) -> None:
        """Cancel a running bootstrap."""
        self._bootstrap_stop.set()
        if self._bootstrap_thread is not None:
            self._bootstrap_thread.join(timeout=5.0)
            self._bootstrap_thread = None

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def shutdown(self) -> None:
        """Shut down the Runtime Supervisor.

        Stops health monitoring and all owned services.
        """
        self.stop_health_monitoring()
        self.cancel_bootstrap()
        self.stop_all()
        self.supervisor_stopped.emit()

    # ------------------------------------------------------------------
    # Signal helpers
    # ------------------------------------------------------------------

    def _emit_state_changed(self, name: str) -> None:
        """Emit the service_state_changed signal."""
        self.service_state_changed.emit(name)

    # ------------------------------------------------------------------
    # Service-specific detection/start/stop/health functions
    # ------------------------------------------------------------------

    # -- Redis --

    def _detect_redis(self, host: str, port: int) -> tuple[bool, str, int | None]:
        """Detect whether Redis is available."""
        result = check_redis_health(host, port, timeout=3.0)
        if result.healthy:
            pid = self._get_redis_pid()
            return True, f"{host}:{port}", pid
        return False, "", None

    def _get_redis_pid(self) -> int | None:
        """Try to get the Redis process ID."""
        try:
            import subprocess

            result = subprocess.run(
                ["redis-cli", "info", "server"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            for line in result.stdout.splitlines():
                if line.startswith("process_id:"):
                    return int(line.split(":", 1)[1].strip())
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        return None

    def _start_redis(self, config: Any) -> bool:
        """Start Redis server in foreground (no --daemonize).

        Redis runs as a managed child process so ProcessManager retains
        the actual Popen handle and PID. --daemonize is intentionally
        omitted: daemonizing would cause the launcher to exit immediately,
        leaving ProcessManager tracking a dead process while the Redis
        daemon runs untracked.
        """
        if not shutil.which("redis-server"):
            logger.error("redis-server not found in PATH")
            return False

        cmd = [
            "redis-server",
            "--port",
            str(config.port),
            "--save",
            "",
            "--appendonly",
            "no",
        ]
        if config.password:
            cmd.extend(["--requirepass", config.password])

        log_path = "/tmp/arrc_redis.log"
        try:
            mp = self._process_manager.start(
                name="redis",
                cmd=cmd,
                stdout_path=log_path,
                stderr_path=log_path,
                owned=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to start Redis",
                extra={"component": "runtime_supervisor", "error": str(exc)},
            )
            return False

        # Wait for Redis to become available
        for _ in range(30):  # 15 seconds max
            time.sleep(0.5)
            result = check_redis_health(config.host, config.port, timeout=2.0)
            if result.healthy:
                return True

        logger.error("Redis failed to become available within timeout")
        return False

    def _stop_redis(self) -> bool:
        """Stop Redis if owned by Desktop."""
        mp = self._process_manager.get_process("redis")
        if mp is None or not mp.owned:
            return False
        return self._process_manager.stop("redis")

    # -- LiteLLM --

    def _detect_litellm(self, config: Any) -> tuple[bool, str, int | None]:
        """Detect whether LiteLLM is available."""
        result = check_litellm_health(config.base_url, timeout=5.0)
        if result.healthy:
            return True, config.base_url, None
        return False, "", None

    def _start_litellm(self, config: Any) -> bool:
        """Start LiteLLM proxy."""
        if not shutil.which("litellm"):
            logger.error("litellm not found in PATH")
            return False

        cmd = [
            "litellm",
            "--config",
            str(
                Path(__file__).resolve().parent.parent.parent
                / "config"
                / "litellm_models.yaml"
            ),
            "--host",
            "127.0.0.1",
            "--port",
            "4000",
        ]

        env = dict(os.environ)
        try:
            from arrc.desktop.runtime.setup_config import load_secrets_env

            secrets = load_secrets_env()
            for key, value in secrets.items():
                if value:
                    env[key] = value
            nvidia_key = secrets.get("NVIDIA_API_KEY") or secrets.get(
                "NVIDIA_NIM_API_KEY"
            )
            if nvidia_key:
                env["NVIDIA_API_KEY"] = nvidia_key
                env["NVIDIA_NIM_API_KEY"] = nvidia_key
        except Exception:  # noqa: BLE001
            pass

        log_path = "/tmp/arrc_litellm.log"
        try:
            self._process_manager.start(
                name="litellm",
                cmd=cmd,
                cwd=os.getcwd(),
                env=env,
                stdout_path=log_path,
                stderr_path=log_path,
                owned=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to start LiteLLM",
                extra={"component": "runtime_supervisor", "error": str(exc)},
            )
            return False

        # Wait for LiteLLM to become available
        for _ in range(30):  # 15 seconds max
            time.sleep(0.5)
            result = check_litellm_health(config.base_url, timeout=2.0)
            if result.healthy:
                return True

        logger.error("LiteLLM failed to become available within timeout")
        return False

    def _stop_litellm(self) -> bool:
        """Stop LiteLLM if owned by Desktop."""
        mp = self._process_manager.get_process("litellm")
        if mp is None or not mp.owned:
            return False
        return self._process_manager.stop("litellm")

    # -- MCP --

    def _detect_mcp(self) -> tuple[bool, str, int | None]:
        """Detect whether MCP server is available.

        ModularMCP uses stdio transport, not TCP. Port-based checks are
        meaningless for this transport. Desktop does not independently
        detect or manage MCP; full MCP onboarding remains M7.7.
        """
        return False, "", None

    def _start_mcp(self) -> bool:
        """Start Modular MCP server.

        Desktop does not start MCP. MCP is managed externally (by Kilo
        or the user). Returns False to indicate Desktop does not own
        MCP startup.
        """
        return False

    def _stop_mcp(self) -> bool:
        """Stop MCP server if owned by Desktop.

        Desktop does not own MCP processes. Returns False.
        """
        return False