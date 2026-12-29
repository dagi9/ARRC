"""Backend client for ARRC Desktop Command Center.

Provides a read-mostly integration layer between the PySide6 desktop UI
and the existing ARRC backend. All backend access goes through existing
ARRC interfaces - no second orchestrator, no duplicate registries,
no direct provider calls, no independent quota accounting.

The client runs backend operations on a background asyncio loop
and delivers results to the UI thread via Qt signals.

Read operations:
  - overview, agents, agent detail, tasks, task detail,
    resources, artifacts, audit events, system events, config

Write operations (carefully controlled, existing backend interfaces only):
  - spawn agent, stop agent, create task
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Optional

from PySide6.QtCore import QObject

from arrc.core.agent_registry import AgentRegistry, AgentRole
from arrc.core.config import ARRCConfig, load_config
from arrc.core.logging import logger
from arrc.core.orchestrator import Orchestrator, TaskPriority, TaskStatus
from arrc.persistence.database import Database, init_db

from arrc.desktop.core.backend_adapter import (
    adapt_agent_detail,
    adapt_agents,
    adapt_artifacts,
    adapt_audit_events,
    adapt_config_values,
    adapt_overview,
    adapt_resources,
    adapt_system_events,
    adapt_task_detail,
    adapt_tasks,
    extract_error_message,
)
from arrc.desktop.core.signals import BackendSignals


class BackendClient(QObject):
    """Backend integration client for ARRC Desktop Command Center.

    Initializes or connects to the existing ARRC backend and exposes
    its state and controlled operations to the desktop UI through Qt
    signals. All retrieval happens on a background asyncio loop;
    results are delivered via signals to the GUI thread.

    Mutations (spawn agent, stop agent, create task) go through
    existing ARRC backend interfaces only.
    """

    def __init__(self, signals: BackendSignals, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.signals = signals

        # Backend references (set after initialization)
        self.config: Optional[ARRCConfig] = None
        self.db: Optional[Database] = None
        self.orchestrator: Optional[Orchestrator] = None
        self.registry: Optional[AgentRegistry] = None

        # Runtime state
        self._initialized = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._refresh_lock = threading.Lock()
        self._refreshing = False
        self._mutation_lock = threading.Lock()
        self._mutating = False

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    def initialize(self) -> bool:
        """Initialize the backend connection.

        Loads config, initializes the database, creates and starts
        the orchestrator. Returns True on success, False on failure.
        Runs synchronously on the calling thread (GUI thread at startup).
        """
        try:
            self.config = load_config()
            self.db = init_db(self.config.sqlite_path)

            self.orchestrator = Orchestrator(config=self.config, db=self.db)
            self.registry = self.orchestrator.registry

            # Start the orchestrator
            asyncio.run(self._start_orchestrator())

            self._initialized = True
            self.signals.backend_initialized.emit(True)
            logger.info("Desktop backend client initialized",
                        extra={"component": "desktop_backend_client"})
            return True

        except Exception as exc:  # noqa: BLE001 - report all init failures
            error_msg = extract_error_message(exc)
            logger.error("Desktop backend initialization failed",
                         extra={"component": "desktop_backend_client", "error": error_msg})
            self.signals.backend_initialized.emit(False)
            self.signals.connection_error.emit(error_msg)
            return False

    async def _start_orchestrator(self) -> None:
        """Start the orchestrator on the asyncio loop."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not created")
        await self.orchestrator.start()

    # ------------------------------------------------------------------
    # Background loop management
    # ------------------------------------------------------------------

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        """Ensure a background asyncio loop is running."""
        if self._loop is None or self._loop.is_closed():
            self._loop = asyncio.new_event_loop()
            self._loop_thread = threading.Thread(
                target=self._loop.run_forever,
                daemon=True,
                name="desktop-backend-loop",
            )
            self._loop_thread.start()
        return self._loop

    def _run_coro(self, coro) -> Any:
        """Run a coroutine on the background loop and return its result."""
        loop = self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        return future.result(timeout=30.0)

    # ------------------------------------------------------------------
    # Read: Data retrieval (called from UI thread, delegates to background loop)
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Trigger a full data refresh from the backend.

        Runs all retrieval operations on the background loop and emits
        signals with results. Safe to call repeatedly - overlapping
        refreshes are blocked by the refresh lock.
        """
        with self._refresh_lock:
            if self._refreshing:
                return
            self._refreshing = True

        self.signals.refresh_started.emit()

        try:
            self._run_coro(self._refresh_all())
        except Exception as exc:  # noqa: BLE001
            error_msg = extract_error_message(exc)
            logger.error("Desktop backend refresh failed",
                         extra={"component": "desktop_backend_client", "error": error_msg})
            self.signals.connection_error.emit(error_msg)
        finally:
            with self._refresh_lock:
                self._refreshing = False
            self.signals.refresh_completed.emit()

    async def _refresh_all(self) -> None:
        """Refresh all data from the backend."""
        if not self._initialized or self.orchestrator is None:
            self.signals.connection_state_changed.emit("disconnected")
            self.signals.connection_error.emit("Backend not initialized")
            return

        self.signals.connection_state_changed.emit("connected")

        # Fetch overview
        try:
            overview = await self._get_overview()
            self.signals.overview_loaded.emit(adapt_overview(overview))
        except Exception as exc:  # noqa: BLE001
            self.signals.overview_error.emit(extract_error_message(exc))

        # Fetch agents
        try:
            agents = await self._get_agents()
            self.signals.agents_loaded.emit(adapt_agents(agents))
        except Exception as exc:  # noqa: BLE001
            self.signals.agents_error.emit(extract_error_message(exc))

        # Fetch tasks
        try:
            tasks = await self._get_tasks()
            self.signals.tasks_loaded.emit(adapt_tasks(tasks))
        except Exception as exc:  # noqa: BLE001
            self.signals.tasks_error.emit(extract_error_message(exc))

        # Fetch resources
        try:
            resources = await self._get_resources()
            self.signals.resources_loaded.emit(adapt_resources(resources))
        except Exception as exc:  # noqa: BLE001
            self.signals.resources_error.emit(extract_error_message(exc))

        # Fetch artifacts
        try:
            artifacts = await self._get_artifacts()
            self.signals.artifacts_loaded.emit(adapt_artifacts(artifacts))
        except Exception as exc:  # noqa: BLE001
            self.signals.artifacts_error.emit(extract_error_message(exc))

        # Fetch audit events
        try:
            audit = await self._get_audit_events()
            self.signals.audit_loaded.emit(adapt_audit_events(audit))
        except Exception as exc:  # noqa: BLE001
            self.signals.audit_error.emit(extract_error_message(exc))

        # Fetch system events
        try:
            events = await self._get_system_events()
            self.signals.system_events_loaded.emit(adapt_system_events(events))
        except Exception as exc:  # noqa: BLE001
            self.signals.system_events_error.emit(extract_error_message(exc))

        # Fetch config
        try:
            config = await self._get_config()
            self.signals.config_loaded.emit(adapt_config_values(config))
        except Exception as exc:  # noqa: BLE001
            self.signals.config_error.emit(extract_error_message(exc))

    # ------------------------------------------------------------------
    # Individual retrieval methods (async, run on background loop)
    # ------------------------------------------------------------------

    async def _get_overview(self) -> dict[str, Any]:
        """Get system overview from orchestrator."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")

        agents = await self.orchestrator.registry.list_agents()
        tasks = await self.orchestrator.list_tasks()

        active_agents = len([a for a in agents if a.status.value in ("idle", "running")])
        running_agents = len([a for a in agents if a.status.value == "running"])
        pending_tasks = len([t for t in tasks if t.status.value == "pending"])
        completed_tasks = len([t for t in tasks if t.status.value == "completed"])
        failed_tasks = len([t for t in tasks if t.status.value == "failed"])

        redis_healthy = False
        if self.db:
            try:
                self.db.fetchone("SELECT 1")
                redis_healthy = True
            except Exception:
                redis_healthy = False

        return {
            "active_agents": active_agents,
            "running_agents": running_agents,
            "max_agents": 7,
            "available_slots": max(0, 7 - len(agents)),
            "pending_tasks": pending_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "redis_healthy": redis_healthy,
            "recent_activity": [],
        }

    async def _get_agents(self) -> list[dict[str, Any]]:
        """Get agent list from registry."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")
        agents = await self.orchestrator.registry.list_agents()
        return [a.to_dict() for a in agents]

    async def _get_agent_detail(self, agent_id: str) -> dict[str, Any]:
        """Get detail for a single agent."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")
        agent = await self.orchestrator.registry.get(agent_id)
        if agent is None:
            raise ValueError(f"Agent {agent_id} not found")
        return agent.to_dict()

    async def _get_tasks(self) -> list[dict[str, Any]]:
        """Get task list from orchestrator."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")
        tasks = await self.orchestrator.list_tasks()
        return [t.to_dict() for t in tasks]

    async def _get_task_detail(self, task_id: str) -> dict[str, Any]:
        """Get detail for a single task."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")
        task = await self.orchestrator.get_task(task_id)
        if task is None:
            raise ValueError(f"Task {task_id} not found")
        return task.to_dict()

    async def _get_resources(self) -> dict[str, Any]:
        """Get resource data from resource governor."""
        if self.orchestrator is None or self.orchestrator.resource_governor is None:
            raise RuntimeError("ResourceGovernor not available")
        stats = await self.orchestrator.resource_governor.get_stats()
        agents = await self.orchestrator.registry.list_agents()
        running = len([a for a in agents if a.status.value == "running"])
        return {
            "agent_concurrency": len(agents),
            "max_agents": 7,
            "model_request_concurrency": running,
            "max_model_requests": 7,
            "redis_healthy": True,
            "available_agent_slots": max(0, 7 - len(agents)),
            "agents": [a.to_dict() for a in agents],
            "stats": stats if isinstance(stats, dict) else {},
        }

    async def _get_artifacts(self) -> list[dict[str, Any]]:
        """Get artifacts from database."""
        if self.db is None:
            raise RuntimeError("Database not available")
        rows = self.db.fetchall(
            "SELECT * FROM artifacts ORDER BY created_at DESC LIMIT 50"
        )
        return [dict(row) for row in rows]

    async def _get_audit_events(self) -> list[dict[str, Any]]:
        """Get audit events from database."""
        if self.db is None:
            raise RuntimeError("Database not available")
        rows = self.db.fetchall(
            """SELECT * FROM audit_logs
               ORDER BY timestamp DESC LIMIT 100"""
        )
        return [dict(row) for row in rows]

    async def _get_system_events(self) -> list[dict[str, Any]]:
        """Get system events from database."""
        if self.db is None:
            raise RuntimeError("Database not available")
        rows = self.db.fetchall(
            """SELECT * FROM system_events
               ORDER BY timestamp DESC LIMIT 100"""
        )
        return [dict(row) for row in rows]

    async def _get_config(self) -> dict[str, Any]:
        """Get safe (non-secret) configuration values."""
        if self.config is None:
            raise RuntimeError("Config not available")
        return {
            "sqlite_path": getattr(self.config, "sqlite_path", "unknown"),
            "workspace_root": getattr(self.config, "workspace_root", "unknown"),
            "litellm_base_url": getattr(self.config.litellm, "base_url", "unknown"),
            "max_agents": getattr(self.config.resources, "max_agents", 7),
            "max_model_requests": getattr(self.config.resources, "max_model_requests", 7),
            "max_tool_executions": getattr(self.config.resources, "max_tool_executions", 5),
            "max_rpm": getattr(self.config.resources, "max_rpm", 100),
            "safety_margin": getattr(self.config.resources, "safety_margin", 0.9),
            "max_queue_length": getattr(self.config.resources, "max_queue_length", 100),
            "lease_ttl_seconds": getattr(self.config.resources, "lease_ttl_seconds", 300.0),
            "heartbeat_interval_seconds": getattr(self.config.resources, "heartbeat_interval_seconds", 30.0),
        }

    # ------------------------------------------------------------------
    # Write: Controlled mutation operations
    # ------------------------------------------------------------------

    def spawn_agent(
        self,
        agent_id: str,
        role: str,
        model: str,
    ) -> None:
        """Spawn a new agent through the existing AgentRegistry.

        Runs on the background loop. Emits agent_spawned or
        agent_spawn_error on completion.
        """
        with self._mutation_lock:
            if self._mutating:
                self.signals.agent_spawn_error.emit("Another operation is in progress")
                return
            self._mutating = True

        try:
            result = self._run_coro(self._spawn_agent_coro(agent_id, role, model))
            self.signals.agent_spawned.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_spawn_error.emit(extract_error_message(exc))
        finally:
            with self._mutation_lock:
                self._mutating = False

    async def _spawn_agent_coro(
        self, agent_id: str, role: str, model: str
    ) -> dict[str, Any]:
        """Async coroutine to spawn an agent."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")

        # Validate role
        try:
            agent_role = AgentRole(role)
        except ValueError:
            raise ValueError(f"Invalid agent role: {role}")

        # Check capacity
        if not await self.orchestrator.registry.can_spawn():
            stats = await self.orchestrator.registry.stats()
            raise RuntimeError(
                f"Agent cap reached: {stats['total']}/{stats['max']}"
            )

        agent = await self.orchestrator.registry.spawn(
            agent_id=agent_id,
            role=agent_role,
            model=model,
        )
        return agent.to_dict()

    def stop_agent(self, agent_id: str) -> None:
        """Stop an agent through the existing AgentRegistry.

        Runs on the background loop. Emits agent_stopped or
        agent_stop_error on completion.
        """
        with self._mutation_lock:
            if self._mutating:
                self.signals.agent_stop_error.emit("Another operation is in progress")
                return
            self._mutating = True

        try:
            result = self._run_coro(self._stop_agent_coro(agent_id))
            self.signals.agent_stopped.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_stop_error.emit(extract_error_message(exc))
        finally:
            with self._mutation_lock:
                self._mutating = False

    async def _stop_agent_coro(self, agent_id: str) -> str:
        """Async coroutine to stop an agent."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")

        agent = await self.orchestrator.registry.get(agent_id)
        if agent is None:
            raise ValueError(f"Agent {agent_id} not found")

        await self.orchestrator.registry.stop(agent_id)
        return agent_id

    def create_task(
        self,
        title: str,
        description: str = "",
        priority: int = 50,
        role_required: Optional[str] = None,
        model_assigned: Optional[str] = None,
        dependencies: Optional[list[str]] = None,
        parent_task_id: Optional[str] = None,
        acceptance_criteria: Optional[list[str]] = None,
    ) -> None:
        """Create a new task through the existing Orchestrator.

        Runs on the background loop. Emits task_created or
        task_create_error on completion.
        """
        with self._mutation_lock:
            if self._mutating:
                self.signals.task_create_error.emit("Another operation is in progress")
                return
            self._mutating = True

        try:
            result = self._run_coro(
                self._create_task_coro(
                    title=title,
                    description=description,
                    priority=priority,
                    role_required=role_required,
                    model_assigned=model_assigned,
                    dependencies=dependencies,
                    parent_task_id=parent_task_id,
                    acceptance_criteria=acceptance_criteria,
                )
            )
            self.signals.task_created.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.task_create_error.emit(extract_error_message(exc))
        finally:
            with self._mutation_lock:
                self._mutating = False

    async def _create_task_coro(
        self,
        title: str,
        description: str = "",
        priority: int = 50,
        role_required: Optional[str] = None,
        model_assigned: Optional[str] = None,
        dependencies: Optional[list[str]] = None,
        parent_task_id: Optional[str] = None,
        acceptance_criteria: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Async coroutine to create a task."""
        if self.orchestrator is None:
            raise RuntimeError("Orchestrator not available")

        if not title or not title.strip():
            raise ValueError("Task title is required")

        task = await self.orchestrator.create_task(
            title=title.strip(),
            description=description,
            priority=priority,
            role_required=role_required,
            model_assigned=model_assigned,
            dependencies=dependencies,
            parent_task_id=parent_task_id,
            acceptance_criteria=acceptance_criteria,
        )
        return task.to_dict()

    # ------------------------------------------------------------------
    # Detail retrieval (on-demand, not part of full refresh)
    # ------------------------------------------------------------------

    def get_agent_detail(self, agent_id: str) -> None:
        """Fetch detail for a single agent (on-demand)."""
        try:
            result = self._run_coro(self._get_agent_detail(agent_id))
            self.signals.agent_detail_loaded.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_detail_error.emit(extract_error_message(exc))

    def get_task_detail(self, task_id: str) -> None:
        """Fetch detail for a single task (on-demand)."""
        try:
            result = self._run_coro(self._get_task_detail(task_id))
            self.signals.task_detail_loaded.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.task_detail_error.emit(extract_error_message(exc))

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def shutdown(self) -> None:
        """Shut down the backend client and release resources."""
        try:
            if self._loop and not self._loop.is_closed():
                if self.orchestrator is not None:
                    asyncio.run_coroutine_threadsafe(
                        self.orchestrator.stop(), self._loop
                    ).result(timeout=10.0)
                self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:  # noqa: BLE001
            logger.debug("Desktop backend shutdown cleanup",
                         extra={"component": "desktop_backend_client"})
        finally:
            self.signals.backend_shutdown.emit()
