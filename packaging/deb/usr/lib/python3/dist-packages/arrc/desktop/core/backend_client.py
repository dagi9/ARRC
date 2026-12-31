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
import sqlite3
import threading
from typing import Any, Optional

from PySide6.QtCore import QObject

from arrc.core.agent_registry import AgentRegistry, AgentRole, AgentStatus
from arrc.core.config import ARRCConfig, load_config
from arrc.core.logging import logger
from arrc.core.orchestrator import Orchestrator, TaskPriority, TaskStatus
from arrc.persistence.database import Database, init_db
from arrc.bash_exec.executor import BashExecutor
from pathlib import Path
import os

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent.parent.parent),
)

from arrc.desktop.core.backend_adapter import (
    adapt_agent_detail,
    adapt_agents,
    adapt_artifacts,
    adapt_audit_events,
    adapt_config_values,
    adapt_metrics,
    adapt_overview,
    adapt_resources,
    adapt_system_events,
    adapt_task_detail,
    adapt_task_events,
    adapt_tasks,
    extract_error_message,
)
from arrc.desktop.core.backend_adapter import (
    adapt_cefs_plans,
    adapt_cefs_evidence,
    adapt_cefs_failures,
    adapt_elrs_timeline,
    adapt_elrs_checkpoints,
    adapt_authorization_requests,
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
        self._task_bridge = None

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
            # Additive task context columns (run regardless of schema version).
            for column_sql in (
                "ALTER TABLE tasks ADD COLUMN project_id TEXT",
                "ALTER TABLE tasks ADD COLUMN workspace_root TEXT",
            ):
                try:
                    self.db.execute(column_sql)
                    self.db.commit()
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc).lower():
                        pass

            self.orchestrator = Orchestrator(config=self.config, db=self.db)
            self.registry = self.orchestrator.registry

            # Create and set bash executor for CEFS verification
            bash_executor = BashExecutor(agent_id="arrc-desktop", workspace=_DEFAULT_WORKSPACE_ROOT)
            self.orchestrator.set_bash_executor(bash_executor)

            # Start the orchestrator
            asyncio.run(self._start_orchestrator())

            self._initialized = True
            self._start_task_bridge()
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

    def _start_task_bridge(self) -> None:
        """Start the localhost bridge used by the ARRC Kilo MCP tool."""
        try:
            from arrc.desktop.runtime.task_bridge import LocalTaskBridge

            self._task_bridge = LocalTaskBridge(
                submit_handler=self._submit_task_from_bridge,
                status_handler=self._get_task_from_bridge,
            )
            self._task_bridge.start()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Task bridge unavailable",
                         extra={"component": "desktop_backend_client", "error": str(exc)})

    def _submit_task_from_bridge(self, payload: dict[str, Any]) -> dict[str, Any]:
        description = str(payload.get("description") or payload.get("prompt") or "").strip()
        title = str(payload.get("title") or description[:80] or "Kilo task").strip()
        if not description:
            raise ValueError("description is required")
        priority = int(payload.get("priority", 50))
        role_required = payload.get("role_required") or payload.get("role")
        model_assigned = payload.get("model_assigned") or payload.get("model")
        workspace = str(payload.get("workspace") or "").strip()
        project_id = payload.get("project_id")
        project_info: dict[str, Any] = {}
        if workspace and self.db is not None:
            try:
                from arrc.desktop.runtime.project_service import ProjectService

                service = ProjectService(db=self.db)
                project = service.find_by_path(workspace)
                if project is None:
                    project = service.create_local_project(
                        Path(workspace).name, workspace, source="kilo"
                    )
                project_id = project.get("project_id") or project_id
                project_info = {
                    "project_id": project_id,
                    "name": project.get("name", ""),
                    "path": project.get("path", workspace),
                }
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"Failed to register project workspace: {exc}") from exc
        task = self._run_coro_sync(
            self._create_task_coro(
                title=title,
                description=description,
                priority=priority,
                role_required=role_required,
                model_assigned=model_assigned,
                project_id=project_id,
                workspace_root=workspace or None,
            )
        )
        result: dict[str, Any] = {"task": task, "task_id": task.get("task_id")}
        if project_info:
            result["project"] = project_info
        return result

    def _get_task_from_bridge(self, task_id: str) -> dict[str, Any]:
        async def _get():
            if self.orchestrator is None:
                raise RuntimeError("Orchestrator not available")
            task = await self.orchestrator.get_task(task_id)
            if task is None:
                raise ValueError(f"Task not found: {task_id}")
            return task.to_dict()

        return self._run_coro_sync(_get())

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

    def _run_coro(self, coro, callback=None) -> None:
        """Run a coroutine on the background loop asynchronously.
        
        If callback is provided, it will be called with (result, error) when
        the coroutine completes. If no callback is provided, the coroutine
        runs fire-and-forget.
        """
        loop = self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        
        if callback is not None:
            def done_callback(fut):
                try:
                    result = fut.result()
                    callback(result, None)
                except Exception as exc:
                    callback(None, exc)
            future.add_done_callback(done_callback)

    def _run_coro_sync(self, coro) -> Any:
        """Run a coroutine on the background loop and return its result.
        
        Blocks the calling thread until the coroutine completes.
        Use for operations that need to return a result to the caller.
        """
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

        def _on_refresh_done(result, error):
            with self._refresh_lock:
                self._refreshing = False
            self.signals.refresh_completed.emit()
            if error:
                error_msg = extract_error_message(error)
                logger.error("Desktop backend refresh failed",
                             extra={"component": "desktop_backend_client", "error": error_msg})
                self.signals.connection_error.emit(error_msg)

        try:
            self._run_coro(self._refresh_all(), callback=_on_refresh_done)
        except Exception as exc:  # noqa: BLE001
            error_msg = extract_error_message(exc)
            logger.error("Desktop backend refresh failed",
                         extra={"component": "desktop_backend_client", "error": error_msg})
            self.signals.connection_error.emit(error_msg)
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

        # Fetch observability metrics
        try:
            metrics = await self._get_metrics()
            self.signals.metrics_loaded.emit(adapt_metrics(metrics))
        except Exception as exc:  # noqa: BLE001
            self.signals.metrics_error.emit(extract_error_message(exc))

        # Fetch recent task lifecycle events
        try:
            task_events = await self._get_task_events()
            self.signals.task_events_loaded.emit(adapt_task_events(task_events))
        except Exception as exc:  # noqa: BLE001
            self.signals.task_events_error.emit(extract_error_message(exc))

        # Fetch config
        try:
            config = await self._get_config()
            self.signals.config_loaded.emit(adapt_config_values(config))
        except Exception as exc:  # noqa: BLE001
            self.signals.config_error.emit(extract_error_message(exc))

        # Fetch CEFS verification data
        try:
            plans = await self._get_cefs_plans()
            self.signals.cefs_plans_loaded.emit(adapt_cefs_plans(plans))
        except Exception as exc:  # noqa: BLE001
            self.signals.cefs_plans_error.emit(extract_error_message(exc))

        try:
            evidence = await self._get_cefs_evidence()
            self.signals.cefs_evidence_loaded.emit(adapt_cefs_evidence(evidence))
        except Exception as exc:  # noqa: BLE001
            self.signals.cefs_evidence_error.emit(extract_error_message(exc))

        try:
            failures = await self._get_cefs_failures()
            self.signals.cefs_failures_loaded.emit(adapt_cefs_failures(failures))
        except Exception as exc:  # noqa: BLE001
            self.signals.cefs_failures_error.emit(extract_error_message(exc))

        # Fetch ELRS execution history
        try:
            timeline = await self._get_elrs_timeline()
            self.signals.elrs_timeline_loaded.emit(adapt_elrs_timeline(timeline))
        except Exception as exc:  # noqa: BLE001
            self.signals.elrs_timeline_error.emit(extract_error_message(exc))

        try:
            checkpoints = await self._get_elrs_checkpoints()
            self.signals.elrs_checkpoints_loaded.emit(adapt_elrs_checkpoints(checkpoints))
        except Exception as exc:  # noqa: BLE001
            self.signals.elrs_checkpoints_error.emit(extract_error_message(exc))

        # Fetch authorization requests
        try:
            auth_requests = await self._get_authorization_requests()
            self.signals.authorization_requests_loaded.emit(
                adapt_authorization_requests(auth_requests)
            )
        except Exception as exc:  # noqa: BLE001
            self.signals.authorization_requests_error.emit(extract_error_message(exc))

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

    async def _get_metrics(self) -> dict[str, Any]:
        """Get aggregated observability metrics."""
        from arrc.core.metrics import MetricsAggregator

        if self.db is None:
            raise RuntimeError("Database not available")
        aggregator = MetricsAggregator(self.db)
        return aggregator.get_all_metrics()

    async def _get_task_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get recent observability lifecycle events."""
        if self.db is None:
            raise RuntimeError("Database not available")
        rows = self.db.fetchall(
            """SELECT * FROM observability_events
               ORDER BY timestamp DESC LIMIT ?""",
            (limit,),
        )
        return [dict(row) for row in rows]

    async def _get_task_history(self, task_id: str) -> list[dict[str, Any]]:
        """Get the full lifecycle event history for a single task."""
        if self.db is None:
            raise RuntimeError("Database not available")
        rows = self.db.fetchall(
            """SELECT * FROM observability_events
               WHERE task_id=? ORDER BY timestamp ASC""",
            (task_id,),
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
    # CEFS verification data
    # ------------------------------------------------------------------

    async def _get_cefs_plans(self) -> list[dict[str, Any]]:
        """List CEFS verification plans from CEFStore."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            from arrc.cefs.store import CEFStore
            store = CEFStore(self.db)
            return store.list_plans(limit=50)
        except Exception:
            return []

    async def _get_cefs_evidence(self) -> list[dict[str, Any]]:
        """List CEFS verification evidence from CEFStore."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            from arrc.cefs.store import CEFStore
            store = CEFStore(self.db)
            return store.list_evidence(limit=50)
        except Exception:
            return []

    async def _get_cefs_failures(self) -> list[dict[str, Any]]:
        """List CEFS classified failures from CEFStore."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            from arrc.cefs.store import CEFStore
            store = CEFStore(self.db)
            return store.list_failures(limit=50)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # ELRS execution history data
    # ------------------------------------------------------------------

    async def _get_elrs_timeline(self) -> list[dict[str, Any]]:
        """Get ELRS execution timeline events."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            from arrc.elrs.store import ELRSStore
            store = ELRSStore(self.db)
            return store.list_events(limit=100)
        except Exception:
            return []

    async def _get_elrs_checkpoints(self) -> list[dict[str, Any]]:
        """List ELRS checkpoints."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            from arrc.elrs.store import ELRSStore
            store = ELRSStore(self.db)
            return store.list_checkpoints(limit=50)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Authorization requests
    # ------------------------------------------------------------------

    async def _get_authorization_requests(self) -> list[dict[str, Any]]:
        """Get pending authorization requests from authorization log."""
        if self.db is None:
            raise RuntimeError("Database not available")
        try:
            rows = self.db.fetchall(
                """SELECT * FROM authorization_requests
                   WHERE status = 'pending'
                   ORDER BY created_at DESC LIMIT 50"""
            )
            return [dict(r) for r in rows]
        except Exception:
            # Table may not exist yet; return empty
            return []

    def approve_authorization(self, request_id: str) -> None:
        """Approve an authorization request."""
        if self.db is None:
            self.signals.authorization_decision_error.emit("Database not available")
            return
        try:
            self.db.execute(
                """UPDATE authorization_requests
                   SET status = 'approved', decided_at = datetime('now')
                   WHERE request_id = ?""",
                (request_id,),
            )
            self.db.commit()
            self.signals.authorization_decided.emit({
                "request_id": request_id,
                "decision": "approved",
            })
        except Exception as exc:  # noqa: BLE001
            self.signals.authorization_decision_error.emit(extract_error_message(exc))

    def reject_authorization(self, request_id: str) -> None:
        """Reject an authorization request."""
        if self.db is None:
            self.signals.authorization_decision_error.emit("Database not available")
            return
        try:
            self.db.execute(
                """UPDATE authorization_requests
                   SET status = 'rejected', decided_at = datetime('now')
                   WHERE request_id = ?""",
                (request_id,),
            )
            self.db.commit()
            self.signals.authorization_decided.emit({
                "request_id": request_id,
                "decision": "rejected",
            })
        except Exception as exc:  # noqa: BLE001
            self.signals.authorization_decision_error.emit(extract_error_message(exc))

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
            result = self._run_coro_sync(self._spawn_agent_coro(agent_id, role, model))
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
            result = self._run_coro_sync(self._stop_agent_coro(agent_id))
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
        project_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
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
            result = self._run_coro_sync(
                self._create_task_coro(
                    title=title,
                    description=description,
                    priority=priority,
                    role_required=role_required,
                    model_assigned=model_assigned,
                    dependencies=dependencies,
                    parent_task_id=parent_task_id,
                    acceptance_criteria=acceptance_criteria,
                    project_id=project_id,
                    workspace_root=workspace_root,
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
        project_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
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
            project_id=project_id,
            workspace_root=workspace_root,
        )
        return task.to_dict()

    # ------------------------------------------------------------------
    # Detail retrieval (on-demand, not part of full refresh)
    # ------------------------------------------------------------------

    def get_agent_detail(self, agent_id: str) -> None:
        """Fetch detail for a single agent (on-demand)."""
        try:
            result = self._run_coro_sync(self._get_agent_detail(agent_id))
            self.signals.agent_detail_loaded.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_detail_error.emit(extract_error_message(exc))

    def get_task_detail(self, task_id: str) -> None:
        """Fetch detail for a single task (on-demand)."""
        try:
            result = self._run_coro_sync(self._get_task_detail(task_id))
            self.signals.task_detail_loaded.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.signals.task_detail_error.emit(extract_error_message(exc))

    def get_metrics(self) -> None:
        """Fetch observability metrics (on-demand)."""
        try:
            result = self._run_coro_sync(self._get_metrics())
            self.signals.metrics_loaded.emit(adapt_metrics(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.metrics_error.emit(extract_error_message(exc))

    def get_task_history(self, task_id: str) -> None:
        """Fetch the full lifecycle event history for a task (on-demand)."""
        try:
            result = self._run_coro_sync(self._get_task_history(task_id))
            self.signals.task_history_loaded.emit(adapt_task_events(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.task_history_error.emit(extract_error_message(exc))

    # ------------------------------------------------------------------
    # Public compatibility wrappers (added for UI view contracts)
    # ------------------------------------------------------------------

    def get_system_health(self) -> None:
        """Fetch overall system health from the backend overview."""
        try:
            result = self._run_coro_sync(self._get_overview())
            self.signals.overview_loaded.emit(adapt_overview(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.overview_error.emit(extract_error_message(exc))

    def list_objectives(self) -> None:
        """Fetch active objectives from the backend overview."""
        try:
            result = self._run_coro_sync(self._get_overview())
            self.signals.overview_loaded.emit(adapt_overview(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.overview_error.emit(extract_error_message(exc))

    def get_resources(self) -> None:
        """Fetch current resource state (public wrapper)."""
        try:
            result = self._run_coro_sync(self._get_resources())
            self.signals.resources_loaded.emit(adapt_resources(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.resources_error.emit(extract_error_message(exc))

    def pause_agent(self, agent_id: str) -> None:
        """Pause an agent (maps to registry set_status PAUSED)."""
        try:
            if self.registry is None or self._loop is None:
                raise RuntimeError("Agent registry not initialized")
            future = asyncio.run_coroutine_threadsafe(
                self.registry.set_status(agent_id, AgentStatus.PAUSED),
                self._loop,
            )
            future.result(timeout=10.0)
            self.signals.agent_stopped.emit(agent_id)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_stop_error.emit(extract_error_message(exc))

    def resume_agent(self, agent_id: str) -> None:
        """Resume an agent (maps to registry set_status IDLE)."""
        try:
            if self.registry is None or self._loop is None:
                raise RuntimeError("Agent registry not initialized")
            future = asyncio.run_coroutine_threadsafe(
                self.registry.set_status(agent_id, AgentStatus.IDLE),
                self._loop,
            )
            future.result(timeout=10.0)
            self.signals.agent_spawned.emit({"agent_id": agent_id})
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_spawn_error.emit(extract_error_message(exc))

    def cancel_agent_task(self, agent_id: str) -> None:
        """Cancel an agent's current task (maps to registry stop)."""
        try:
            if self.registry is None or self._loop is None:
                raise RuntimeError("Agent registry not initialized")
            future = asyncio.run_coroutine_threadsafe(
                self.registry.stop(agent_id),
                self._loop,
            )
            future.result(timeout=10.0)
            self.signals.agent_stopped.emit(agent_id)
        except Exception as exc:  # noqa: BLE001
            self.signals.agent_stop_error.emit(extract_error_message(exc))

    def get_authorization_requests(self) -> None:
        """Fetch pending authorization requests (public wrapper)."""
        try:
            result = self._run_coro_sync(self._get_authorization_requests())
            self.signals.authorization_requests_loaded.emit(
                adapt_authorization_requests(result)
            )
        except Exception as exc:  # noqa: BLE001
            self.signals.authorization_requests_error.emit(
                extract_error_message(exc)
            )

    def get_authorization_history(self) -> None:
        """Fetch authorization history from audit events."""
        try:
            result = self._run_coro_sync(self._get_audit_events())
            self.signals.audit_loaded.emit(adapt_audit_events(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.audit_error.emit(extract_error_message(exc))

    def list_models(self) -> None:
        """List available models from config (public wrapper)."""
        try:
            result = self._run_coro_sync(self._get_config())
            self.signals.config_loaded.emit(adapt_config_values(result))
        except Exception as exc:  # noqa: BLE001
            self.signals.config_error.emit(extract_error_message(exc))

    def get_safe_config(self) -> dict[str, Any]:
        """Return safe (non-secret) configuration synchronously."""
        if self.config is None:
            return {}
        return {
            "redis": {
                "host": self.config.redis.host,
                "port": self.config.redis.port,
                "db": self.config.redis.db,
            },
            "litellm": {
                "base_url": self.config.litellm.base_url,
                "timeout": self.config.litellm.timeout,
                "max_retries": self.config.litellm.max_retries,
            },
            "nim": {
                "base_url": self.config.nim.base_url,
                "api_key_configured": bool(self.config.nim.api_key),
            },
            "resources": {
                "max_agents": self.config.resources.max_agents,
                "max_model_requests": self.config.resources.max_model_requests,
                "max_mcp_executions": self.config.resources.max_mcp_executions,
                "safety_margin": self.config.resources.safety_margin,
                "max_queue_length": self.config.resources.max_queue_length,
            },
            "model_routing": {
                "default_model": self.config.model_routing.default_model,
                "require_independent_qa_model": self.config.model_routing.require_independent_qa_model,
                "fallback_max_attempts": self.config.model_routing.fallback_max_attempts,
                "routing_timeout": self.config.model_routing.routing_timeout,
            },
            "sqlite_path": self.config.sqlite_path,
            "log_level": self.config.log_level,
            "environment": self.config.environment,
            "debug": self.config.debug,
        }

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def shutdown(self) -> None:
        """Shut down the backend client and release resources."""
        try:
            if self._task_bridge is not None:
                self._task_bridge.stop()
                self._task_bridge = None
        except Exception:  # noqa: BLE001
            pass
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
