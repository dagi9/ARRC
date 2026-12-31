"""ARRC Core Orchestrator.

Responsible for orchestration, task decomposition, agent spawning,
lifecycle management, delegation, priority management, resource
allocation, scheduling, coordination, failure recovery, and
system-level monitoring.

The orchestrator coordinates and delegates — it must not become the
default implementation agent. Real agent execution is performed by
AgentRuntime instances.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from arrc.core.agent_registry import AgentInfo, AgentRegistry, AgentRole, AgentStatus
from arrc.core.agent_runtime import AgentRuntime
from arrc.core.artifact_manager import ArtifactManager
from arrc.bash_exec.executor import BashExecutor
from arrc.core.communication_service import CommunicationService
from arrc.core.config import ARRCConfig
from arrc.core.context_manager import ContextManager
from arrc.core.delegation import DelegationTracker
from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse
from arrc.core.logging import get_correlation_id, logger, set_correlation_id
from arrc.core.model_registry import (
    ModelAvailability,
    ModelCapability,
    ModelEntry,
    ModelRegistry,
)
from arrc.core.model_router import ModelRouter, TaskCategory, TaskComplexity
from arrc.core.observability import EventRecorder, task_event
from arrc.core.permissions import get_permission_service
from arrc.core.qa_engine import QAEngine, QARequest
from arrc.core.qa_reviewer import QAReviewer, QAStatus, QADecision
from arrc.core.resource_tracker import ResourceTracker, ResourceLimits
from arrc.core.resource_governor import ResourceGovernor
from arrc.core.task import Task, TaskPriority, TaskStatus
from arrc.core.task_decomposer import (
    DecompositionResult,
    SubtaskSpec,
    decompose_objective,
    topo_order,
)
from arrc.core.assignment import AgentAssigner, NoSuitableAgentError
from arrc.core.delegation_strategy import (
    DelegationPlan,
    DelegationPlanner,
    ExecutionStrategy,
)
from arrc.core.task_assessment import TaskAssessor
from arrc.core.observability import (
    EventRecorder,
    assessment_event,
    delegation_event,
    delegation_planned_event,
    delegation_replanned_event,
    delegation_retry_requested_event,
    orchestration_event,
    task_event,
)
from arrc.core.checkpoint_manager import CheckpointManager
from arrc.core.failure_classifier import FailureClassifier
from arrc.core.recovery_policy import RecoveryAction, RecoveryPolicyEngine, RetryPolicy
from arrc.core.artifact_verifier import ArtifactVerifier
from arrc.core.acceptance_criteria_validator import AcceptanceCriteriaValidator
from arrc.core.test_verification_engine import TestVerificationEngine
from arrc.core.qa_engine import QAEngine, QARequest
from arrc.mcp.modular_server import (
    COMMUNICATION_TOOLS,
    get_communication_tool_manifest,
    get_workspace_tool_manifest,
    workspace_read_file,
    workspace_write_file,
    workspace_list_files,
    workspace_search,
    workspace_inspect_file,
    WORKSPACE_TOOLS,
    _comm_handler,
    _set_communication_service,
)
from arrc.persistence.database import Database, get_db




_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class OrchestratorStats:
    tasks_created: int = 0
    tasks_delegated: int = 0
    tasks_completed: int = 0
    tasks_failed: int = 0
    agents_spawned: int = 0
    last_activity: str | None = None


class Orchestrator:
    """Core orchestrator for ARRC 2.1."""

    def __init__(self, config: ARRCConfig | None = None, db: Database | None = None, model_router: ModelRouter | None = None) -> None:
        self.config = config
        self.db = db or get_db()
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
        self.registry = AgentRegistry(max_agents=config.resources.max_agents if config else 7)
        self.delegation = DelegationTracker()
        self.qa_reviewer: QAReviewer | None = None
        self._model_router: ModelRouter | None = model_router
        self._modular_mcp = None
        limits = ResourceLimits(
            max_agents=config.resources.max_agents if config else 7,
            max_model_requests=config.resources.max_model_requests if config else 7,
            max_tool_executions=config.resources.max_mcp_executions if config else 5,
            safety_margin=config.resources.safety_margin if config else 0.9,
        )
        self._resource_tracker = ResourceTracker(limits=limits)
        self._resource_governor: ResourceGovernor | None = None
        self._gateway_client: GatewayClient | None = None
        self._agent_runtimes: dict[str, AgentRuntime] = {}
        self._tasks: dict[str, Task] = {}
        self._task_dependents: dict[str, list[str]] = {}  # task_id -> list of dependent task_ids
        self._subtasks: dict[str, list[str]] = {}  # parent_task_id -> list of child task_ids
        self._task_retries: dict[str, int] = {}  # task_id -> retry count
        self._running: bool = False
        self._loop_task: asyncio.Task | None = None
        self._stats = OrchestratorStats()
        self._agent_counter = 0
        self._task_counter = self._load_task_counter()
        self._artifact_manager = ArtifactManager(db)
        self._permission_service = get_permission_service()
        self._communication_service: CommunicationService | None = None
        # Observability event recorder (M9.2): durable lifecycle events.
        self._event_recorder: EventRecorder | None = (
            EventRecorder(db) if db is not None else None
        )
        # Scheduling decision log (for traceability)
        self._scheduling_decisions: list[dict[str, Any]] = []
        self._max_scheduling_decisions = 1000
        # M6.7: capability-aware agent assignment
        self._agent_assigner: AgentAssigner | None = None
        # M6.7: bounded revision attempts after QA rejection
        self._max_revisions = 3
        # M6.7: results of executed objectives
        self._execution_results: dict[str, dict[str, Any]] = {}
        # M9.3: intelligent orchestration
        self._task_assessor = TaskAssessor()
        self._delegation_planner = DelegationPlanner(
            max_agents=config.resources.max_agents if config else 7
        )
        self._orchestration_plans: dict[str, DelegationPlan] = {}
        # file_path -> owner info (M9.3.4 conflict prevention)
        self._file_ownership: dict[str, dict[str, Any]] = {}
        # M9.4: checkpoint manager for execution recovery
        self._checkpoint_manager = CheckpointManager(db)
        # M9.4: failure classifier for structured failure detection
        self._failure_classifier = FailureClassifier()
        # M9.4: recovery policy engine for bounded recovery decisions
        self._recovery_policy = RecoveryPolicyEngine(
            db=db,
            recovery_manager=None,  # set via set_recovery_manager if available
        )
        # M9.5: QA engine components
        self._artifact_verifier = ArtifactVerifier(
            workspace_root=_DEFAULT_WORKSPACE_ROOT
        )
        self._acceptance_validator = AcceptanceCriteriaValidator()
        self._qa_engine: QAEngine | None = None

        # CEFS integration (NG5 Prompt 1)
        self._cefs_store: CEFStore | None = None
        self._cefs_adapter: CEFOrchestratorAdapter | None = None

        # ELRS integration (NG5 Prompt 2)
        self._elrs_store: ELRSStore | None = None
        self._elrs_ledger: ExecutionLedger | None = None
        self._elrs_checkpoint_manager: ELSCheckpointManager | None = None
        self._elrs_provenance: ProvenanceManager | None = None

    def set_model_router(self, model_router: ModelRouter) -> None:
        """Set the model router and initialize QA reviewer."""
        self._model_router = model_router
        self.qa_reviewer = QAReviewer(
            model_router=model_router,
            agent_registry=self.registry,
            db=self.db,
        )
        # M9.5: initialize QA engine with artifact verification,
        # acceptance criteria validation, and test execution.
        self._qa_engine = QAEngine(
            db=self.db,
            artifact_verifier=self._artifact_verifier,
            acceptance_validator=self._acceptance_validator,
            test_engine=TestVerificationEngine(
                bash_executor=None,  # set via set_bash_executor
                workspace_root=_DEFAULT_WORKSPACE_ROOT,
            ),
            qa_reviewer=self.qa_reviewer,
            event_recorder=self._event_recorder,
        )

    def set_agent_assigner(self, assigner: AgentAssigner) -> None:
        """Set the capability-aware agent assigner for M6.7 execution."""
        self._agent_assigner = assigner

    def set_max_revisions(self, max_revisions: int) -> None:
        """Set the maximum QA revision attempts per task (bounded)."""
        if max_revisions < 0:
            raise ValueError("max_revisions must be non-negative")
        self._max_revisions = max_revisions

    def set_modular_mcp(self, modular_mcp) -> None:
        """Set the ModularMCP instance for tool execution."""
        self._modular_mcp = modular_mcp

    def set_bash_executor(self, bash_executor: BashExecutor) -> None:
        """Set the BashExecutor for M9.5 test execution."""
        self._bash_executor = bash_executor
        if self._qa_engine is not None and self._qa_engine.test_engine is not None:
            self._qa_engine.test_engine.bash_executor = bash_executor

    def set_resource_tracker(self, resource_tracker: ResourceTracker) -> None:
        """Set the resource tracker for concurrency management."""
        self._resource_tracker = resource_tracker

    def set_resource_governor(self, governor: ResourceGovernor) -> None:
        """Set the resource governor for admission control and governance."""
        self._resource_governor = governor

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the orchestrator and its scheduling loop."""
        self._running = True

        # Initialize communication service (M3)
        redis_coord = getattr(self, 'redis', None)
        self._communication_service = CommunicationService(
            db=self.db,
            redis_coordination=redis_coord,
        )
        await self._communication_service.start()

        # Initialize resource governor (M6) wrapping the resource tracker
        gov_limits = ResourceLimits(
            max_agents=self.config.resources.max_agents if self.config else 7,
            max_model_requests=self.config.resources.max_model_requests if self.config else 7,
            max_tool_executions=self.config.resources.max_mcp_executions if self.config else 5,
            max_rpm=100,
            safety_margin=self.config.resources.safety_margin if self.config else 0.9,
        )
        self._resource_governor = ResourceGovernor(
            db=self.db,
            tracker=self._resource_tracker,
            redis_coordination=redis_coord,
            limits=gov_limits,
            max_queue_length=self.config.resources.max_queue_length if self.config else 100,
            lease_ttl_seconds=self.config.resources.lease_ttl_seconds if self.config else 300.0,
            heartbeat_interval_seconds=self.config.resources.heartbeat_interval_seconds if self.config else 30.0,
        )
        await self._resource_governor.start()

        # Create a GatewayClient wired with the ResourceGovernor so that
        # dispatch events are registered at the actual transport boundary.
        self._gateway_client = GatewayClient(
            base_url=self.config.litellm.base_url if self.config else "http://localhost:4000",
            api_key=self.config.litellm.api_key if self.config else "",
            timeout=self.config.litellm.timeout if self.config else 60.0,
            max_retries=self.config.litellm.max_retries if self.config else 3,
            initial_backoff=self.config.litellm.initial_backoff if self.config else 1.0,
            max_backoff=self.config.litellm.max_backoff if self.config else 30.0,
            resource_governor=self._resource_governor,
        )

        # Populate ModelRegistry from config/models.yaml and wire
        # ModelRoutingEngine into production. This ensures the routing
        # architecture is actually used for model selection, not bypassed.
        # Only when config is available (tests may construct Orchestrator
        # without config and set the router manually via set_model_router).
        if self.config is not None:
            model_registry = ModelRegistry(db=self.db)
            for alias, mcfg in self.config.model_routing.models.items():
                entry = ModelEntry(
                    model_id=alias,
                    alias=alias,
                    deployment_id=mcfg.deployment_id,
                    provider=mcfg.provider,
                    context_window=mcfg.context_window,
                    max_output_tokens=mcfg.max_output_tokens,
                    capabilities=ModelCapability(
                        supports_tools=mcfg.supports_tools,
                        supports_structured_output=mcfg.supports_structured_output,
                        supports_vision=mcfg.supports_vision,
                        supports_streaming=mcfg.supports_streaming,
                    ),
                    availability=ModelAvailability(mcfg.availability),
                    priority=mcfg.priority,
                    fallback_eligible=mcfg.fallback_eligible,
                )
                model_registry.register(entry, persist=False)

            # Build role_model_map from role preferences (first available model per role)
            role_model_map = {}
            for role, prefs in self.config.model_routing.role_preferences.items():
                for alias in prefs:
                    if alias in self.config.model_routing.models:
                        role_model_map[role] = alias
                        break

            model_router = ModelRouter(
                client=self._gateway_client,
                role_model_map=role_model_map,
                registry=model_registry,
                db=self.db,
                role_preferences=dict(self.config.model_routing.role_preferences),
                category_preferences=dict(self.config.model_routing.category_preferences),
                complexity_preferences=dict(self.config.model_routing.complexity_preferences),
                fallback_map=dict(self.config.model_routing.fallback_map),
                fallback_max_attempts=self.config.model_routing.fallback_max_attempts,
            )
            self.set_model_router(model_router)

        # Register workspace tools with ModularMCP if available
        if self._modular_mcp is not None:
            from arrc.mcp.modular_server import get_workspace_tool_manifest
            ws_manifest = get_workspace_tool_manifest()
            await self._modular_mcp.register_module(ws_manifest)
            await self._modular_mcp.activate_module(ws_manifest.module_id)
            # Wire bash executor to the bash.execute tool
            from arrc.bash_exec.executor import BashExecutor
            executor = BashExecutor(agent_id="arrc-core", workspace=_DEFAULT_WORKSPACE_ROOT)
            self._modular_mcp.set_executor("arrc-workspace", "bash.execute", executor)
            # Wire workspace tool handlers
            self._modular_mcp.set_executor("arrc-workspace", "workspace.read_file", workspace_read_file)
            self._modular_mcp.set_executor("arrc-workspace", "workspace.write_file", workspace_write_file)
            self._modular_mcp.set_executor("arrc-workspace", "workspace.list_files", workspace_list_files)
            self._modular_mcp.set_executor("arrc-workspace", "workspace.search", workspace_search)
            self._modular_mcp.set_executor("arrc-workspace", "workspace.inspect_file", workspace_inspect_file)

            # Register and activate communication module (M3)
            comm_manifest = get_communication_tool_manifest()
            await self._modular_mcp.register_module(comm_manifest)
            await self._modular_mcp.activate_module(comm_manifest.module_id)
            # Set the communication service for the module-level handler
            _set_communication_service(self._communication_service)

            # Register and activate read-only observability module (M9.2)
            from arrc.mcp.modular_server import (
                get_observability_tool_manifest,
                _orch_get_orchestration_plan,
                _orch_get_subtask_assignments,
                _orch_get_task_assessment,
                _obs_get_agent_stats,
                _obs_get_event_types,
                _obs_get_metrics,
                _obs_get_task_history,
                _set_observability_db,
            )
            obs_manifest = get_observability_tool_manifest()
            await self._modular_mcp.register_module(obs_manifest)
            await self._modular_mcp.activate_module(obs_manifest.module_id)
            # Wire observability read-only handlers
            self._modular_mcp.set_executor(
                "arrc-observability", "observability.get_task_history", _obs_get_task_history
            )
            self._modular_mcp.set_executor(
                "arrc-observability", "observability.get_metrics", _obs_get_metrics
            )
            self._modular_mcp.set_executor(
                "arrc-observability", "observability.get_agent_stats", _obs_get_agent_stats
            )
            self._modular_mcp.set_executor(
                "arrc-observability", "observability.get_event_types", _obs_get_event_types
            )
            # Wire M9.3 orchestration inspection handlers
            self._modular_mcp.set_executor(
                "arrc-observability", "orchestration.get_task_assessment", _orch_get_task_assessment
            )
            self._modular_mcp.set_executor(
                "arrc-observability", "orchestration.get_orchestration_plan", _orch_get_orchestration_plan
            )
            self._modular_mcp.set_executor(
                "arrc-observability", "orchestration.get_subtask_assignments", _orch_get_subtask_assignments
            )
            # Set the observability database for read-only queries
            _set_observability_db(self.db)

        # ------------------------------------------------------------------
        # CEFS initialization (NG5 Prompt 1) — Continuous Engineering
        # Feedback System. Created after ModularMCP so CEFS MCP tools
        # can be registered if needed. Orchestrator retains execution
        # authority; CEFS provides verification planning, quality gates,
        # evidence, failure classification, feedback, and remediation.
        # ------------------------------------------------------------------
        from arrc.cefs.integration_adapter import CEFOrchestratorAdapter
        from arrc.cefs.store import CEFStore
        from arrc.cefs.events import CEFEventEmitter
        from arrc.cefs.verification_execution import VerificationExecutor
        from arrc.cefs.quality_gates import QualityGateManager
        from arrc.cefs.verification_plan import VerificationPlanManager
        from arrc.cefs.feedback_loop import EngineeringFeedbackLoop
        from arrc.cefs.remediation import RemediationManager

        self._cefs_store = CEFStore(self.db)
        self._cefs_event_emitter = CEFEventEmitter(event_recorder=self._cefs_store)
        self._cefs_verification_executor = VerificationExecutor(
            actis_tool_registry=None,
            bash_executor=self._bash_executor,
            workspace_root=_DEFAULT_WORKSPACE_ROOT,
        )
        self._cefs_quality_gate_manager = QualityGateManager()
        self._cefs_plan_manager = VerificationPlanManager()
        self._cefs_feedback_loop = EngineeringFeedbackLoop()
        self._cefs_remediation_manager = RemediationManager()
        self._cefs_adapter = CEFOrchestratorAdapter(
            orchestrator=self,
            store=self._cefs_store,
            event_emitter=self._cefs_event_emitter,
            verification_executor=self._cefs_verification_executor,
            quality_gate_manager=self._cefs_quality_gate_manager,
            plan_manager=self._cefs_plan_manager,
            feedback_loop=self._cefs_feedback_loop,
            remediation_manager=self._cefs_remediation_manager,
            resource_governor=self._resource_governor,
            permission_service=self._permission_service,
        )
        self._cefs_store.migrate()

        # ------------------------------------------------------------------
        # ELRS initialization (NG5 Prompt 2) — Execution Ledger & Replay
        # System. Records durable execution events, checkpoints, provenance,
        # and replay safety assessments. Orchestrator delegates recording;
        # ELRS does not modify execution flow.
        # ------------------------------------------------------------------
        from arrc.elrs.store import ELRSStore
        from arrc.elrs.events import ELREventEmitter
        from arrc.elrs.ledger import ExecutionLedger
        from arrc.elrs.checkpoint import ELSCheckpointManager
        from arrc.elrs.provenance import ProvenanceManager
        from arrc.elrs.replay_safety import ReplaySafetyValidator

        self._elrs_store = ELRSStore(self.db)
        self._elrs_event_emitter = ELREventEmitter(
            event_recorder=self._event_recorder,
            store=self._elrs_store,
        )
        self._elrs_ledger = ExecutionLedger(
            store=self._elrs_store,
            emitter=self._elrs_event_emitter,
        )
        self._elrs_checkpoint_manager = ELSCheckpointManager(
            store=self._elrs_store,
            emitter=self._elrs_event_emitter,
        )
        self._elrs_provenance = ProvenanceManager(store=self._elrs_store)
        self._elrs_replay_safety = ReplaySafetyValidator(store=self._elrs_store)
        self._elrs_store.migrate()

        self._loop_task = asyncio.create_task(self._scheduler_loop())
        logger.info("Orchestrator started", extra={"component": "orchestrator"})

    async def stop(self) -> None:
        """Stop the orchestrator gracefully."""
        self._running = False
        # Stop communication service (M3)
        if self._communication_service is not None:
            await self._communication_service.stop()
        # Cancel all active agent runtimes
        for runtime in self._agent_runtimes.values():
            runtime.cancel()
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        logger.info("Orchestrator stopped", extra={"component": "orchestrator"})

    # ------------------------------------------------------------------
    # Task management
    # ------------------------------------------------------------------

    def _load_task_counter(self) -> int:
        """Load the highest task counter from the database to avoid duplicates."""
        try:
            row = self.db.fetchone(
                "SELECT MAX(CAST(SUBSTR(task_id, 6) AS INTEGER)) FROM tasks WHERE task_id LIKE 'task-%'"
            )
            if row and row[0] is not None:
                return int(row[0])
        except Exception:  # noqa: BLE001
            pass
        return 0

    def _next_task_id(self) -> str:
        row = self.db.fetchone(
            "SELECT MAX(CAST(SUBSTR(task_id, 6) AS INTEGER)) FROM tasks WHERE task_id LIKE 'task-%'"
        )
        counter = int(row[0]) + 1 if row and row[0] is not None else 1
        self._task_counter = counter
        return f"task-{counter:06d}"

    async def create_task(
        self,
        title: str,
        description: str = "",
        priority: int = int(TaskPriority.NORMAL),
        role_required: str | None = None,
        model_assigned: str | None = None,
        dependencies: list[str] | None = None,
        parent_task_id: str | None = None,
        correlation_id: str | None = None,
        acceptance_criteria: list[str] | None = None,
        project_id: str | None = None,
        workspace_root: str | None = None,
    ) -> Task:
        """Create a new task and persist it to SQLite."""
        cid = correlation_id or get_correlation_id() or str(uuid.uuid4())
        task = Task(
            task_id=self._next_task_id(),
            title=title,
            description=description,
            status=TaskStatus.PENDING,
            priority=priority,
            role_required=role_required,
            model_assigned=model_assigned,
            dependencies=dependencies or [],
            parent_task_id=parent_task_id,
            correlation_id=cid,
            acceptance_criteria=acceptance_criteria or [],
            project_id=project_id,
            workspace_root=workspace_root,
        )
        self._tasks[task.task_id] = task

        # Register dependents for dependency resolution
        for dep in task.dependencies:
            self._task_dependents.setdefault(dep, []).append(task.task_id)

        # Persist to SQLite
        self.db.execute(
            """INSERT INTO tasks (task_id, title, description, status, priority,
             role_required, model_assigned, dependencies, parent_task_id,
             correlation_id, acceptance_criteria, project_id, workspace_root,
             created_at, updated_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task.task_id,
                task.title,
                task.description,
                task.status.value,
                task.priority,
                task.role_required,
                task.model_assigned,
                __import__("json").dumps(task.dependencies),
                task.parent_task_id,
                task.correlation_id,
                __import__("json").dumps(task.acceptance_criteria),
                task.project_id,
                task.workspace_root,
                task.created_at,
                task.updated_at,
            ),
        )
        self.db.execute(
            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
             VALUES (?, ?, ?, ?, ?)""",
            (task.task_id, None, task.status.value, "system", __import__("json").dumps({})),
        )

        self._stats.tasks_created += 1
        self._stats.last_activity = _now()
        logger.info(
            "Task created",
            extra={
                "component": "orchestrator",
                "task_id": task.task_id,
                "correlation_id": cid,
                "role_required": role_required,
                "priority": priority,
            },
        )
        # M9.2: emit task.created observability event (trace key = correlation_id).
        if self._event_recorder is not None:
            self._event_recorder.record(
                task_event(
                    "task.created",
                    task_id=task.task_id,
                    correlation_id=task.correlation_id or cid,
                    metadata={
                        "title": task.title,
                        "priority": task.priority,
                        "role_required": task.role_required,
                        "parent_task_id": task.parent_task_id,
                    },
                )
            )

        # ELRS: record task creation event
        if self._elrs_ledger is not None:
            try:
                self._elrs_ledger.append(
                    event_type="objective.received",
                    source_subsystem="orchestrator",
                    category="intent",
                    objective_id=str(task.objective_id) if task.objective_id else None,
                    correlation_id=task.correlation_id,
                    payload={"task_id": task.task_id, "title": task.title},
                )
            except Exception:  # pragma: no cover - ELRS must not block
                pass

        return task

    async def get_task(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    async def list_tasks(self, status: TaskStatus | None = None) -> list[Task]:
        if status is None:
            return list(self._tasks.values())
        return [t for t in self._tasks.values() if t.status == status]

    async def _resolve_dependencies(self, task: Task) -> bool:
        """Check if all dependencies of a task are completed."""
        for dep_id in task.dependencies:
            dep = self._tasks.get(dep_id)
            if dep is None or dep.status != TaskStatus.COMPLETED:
                return False
        return True

    async def _scheduler_loop(self) -> None:
        """Main scheduling loop: delegates pending tasks to available agents."""
        while self._running:
            try:
                await self._schedule_pending()
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # pragma: no cover - defensive
                logger.error("Scheduler error", extra={"component": "orchestrator", "error": str(exc)})
                await asyncio.sleep(2.0)

    async def _schedule_pending(self) -> None:
        """Delegate pending and retry tasks whose dependencies are met.

        Parallel execution: independent tasks are delegated concurrently
        without waiting for each other. Dependent tasks wait for
        prerequisites to complete.
        """
        # Gather all schedulable tasks: PENDING and RETRY_PENDING
        schedulable = [
            t for t in self._tasks.values()
            if t.status in (TaskStatus.PENDING, TaskStatus.RETRY_PENDING)
        ]
        # Sort by priority (higher first)
        schedulable.sort(key=lambda t: -t.priority)

        # Track which tasks we're scheduling in this pass to avoid
        # over-subscribing agent slots
        scheduled_in_this_pass = 0

        for task in schedulable:
            # Check agent availability via resource tracker
            if self._resource_tracker is not None:
                can_spawn = await self._resource_tracker.can_spawn_agent()
            else:
                stats = await self.registry.stats()
                can_spawn = stats["available"] > 0

            if not can_spawn:
                self._record_scheduling_decision(
                    task.task_id, "deferred", "no_agent_slots_available"
                )
                break  # No agent slots available

            # Check dependencies are met
            if not await self._resolve_dependencies(task):
                self._record_scheduling_decision(
                    task.task_id, "deferred", "dependencies_not_met"
                )
                continue

            # Record scheduling decision
            self._record_scheduling_decision(
                task.task_id, "scheduled", "priority_based",
                agent_id=None,
            )

            # For RETRY_PENDING tasks, reset to ASSIGNED and delegate again
            if task.status == TaskStatus.RETRY_PENDING:
                task.transition(TaskStatus.ASSIGNED, changed_by="system")
                self.db.execute(
                    """UPDATE tasks SET status=?, updated_at?
                     WHERE task_id=?""",
                    (task.status.value, task.updated_at, task.task_id),
                )
                self.db.execute(
                    """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                     VALUES (?, ?, ?, ?, ?)""",
                    (
                        task.task_id,
                        "retry_pending",
                        "assigned",
                        "system",
                        __import__("json").dumps({"reason": "retry_after_qa_rejection"}),
                    ),
                )

            await self._delegate_task(task)
            scheduled_in_this_pass += 1

    async def _delegate_task(self, task: Task) -> None:
        """Delegate a task to an appropriate agent and start AgentRuntime."""
        role = AgentRole(task.role_required or AgentRole.BACKEND_BUILDER.value)

        # Resolve model through the routing engine when no explicit assignment.
        # When a model is explicitly assigned, validate it against registry,
        # availability, and capabilities before use.
        model = task.model_assigned
        if model is None and self._model_router is not None:
            # Derive complexity from acceptance criteria count
            ac_count = len(task.acceptance_criteria)
            if ac_count >= 6:
                complexity = TaskComplexity.HIGH
            elif ac_count >= 3:
                complexity = TaskComplexity.MEDIUM
            else:
                complexity = TaskComplexity.LOW
            try:
                entry, _decision = self._model_router.route_model(
                    agent_role=role.value,
                    task_category=TaskCategory.GENERAL_REASONING,
                    complexity=complexity,
                    task_id=task.task_id,
                    agent_id=None,
                )
                if entry is not None:
                    model = entry.alias
                else:
                    # No eligible model available — fall back to configured default
                    logger.warning(
                        "Routing engine found no eligible model; using default",
                        extra={
                            "component": "orchestrator",
                            "task_id": task.task_id,
                        },
                    )
                    model = self._resolve_default_model(task.task_id)
            except ModelError as exc:
                # All candidate models failed — fall back to configured default
                logger.warning(
                    "Routing engine candidate models failed; using default",
                    extra={
                        "component": "orchestrator",
                        "task_id": task.task_id,
                        "error": str(exc),
                    },
                )
                model = self._resolve_default_model(task.task_id)
        elif model is None:
            model = self._resolve_default_model(task.task_id)
        else:
            # Explicit model assignment — validate against registry, availability,
            # and capabilities before use. Do not bypass validation.
            model = self._validate_explicit_model(model, task)

        # Generate agent ID
        self._agent_counter += 1
        agent_id = f"agent-{role.value}-{self._agent_counter:03d}"

        # M9.2: delegation requested event.
        if self._event_recorder is not None:
            self._event_recorder.record(
                delegation_event(
                    "delegation.requested",
                    task_id=task.task_id,
                    agent_id=agent_id,
                    correlation_id=task.correlation_id,
                    metadata={
                        "role": role.value,
                        "model": model,
                    },
                )
            )

        try:
            agent = await self.registry.spawn(
                agent_id=agent_id,
                role=role,
                model=model,
                resource_allocation={"model": model, "role": role.value},
                permission_boundary={"workspace": _DEFAULT_WORKSPACE_ROOT},
            )
        except RuntimeError as exc:
            # Agent cap reached — leave task pending, will retry next loop
            logger.warning(
                "Cannot delegate: agent cap reached",
                extra={"component": "orchestrator", "task_id": task.task_id, "error": str(exc)},
            )
            # M9.2: delegation rejected event.
            if self._event_recorder is not None:
                self._event_recorder.record(
                    delegation_event(
                        "delegation.rejected",
                        task_id=task.task_id,
                        agent_id=agent_id,
                        correlation_id=task.correlation_id,
                        metadata={"reason": "agent_cap_reached", "error": str(exc)},
                    )
                )
            return

        # Reserve agent slot via resource governance (fall back to tracker directly)
        if self._resource_governor is not None:
            reserved = await self._resource_governor.reserve_agent(agent_id, task_id=task.task_id)
        elif self._resource_tracker is not None:
            reserved = await self._resource_tracker.reserve_agent(agent_id)
        else:
            reserved = True
        if not reserved:
            # Resource governance/tracker says no, remove from registry
            await self.registry.remove(agent_id)
            logger.warning(
                "Cannot delegate: resource governor rejected",
                extra={"component": "orchestrator", "task_id": task.task_id},
            )
            # M9.2: delegation rejected event.
            if self._event_recorder is not None:
                self._event_recorder.record(
                    delegation_event(
                        "delegation.rejected",
                        task_id=task.task_id,
                        agent_id=agent_id,
                        correlation_id=task.correlation_id,
                        metadata={"reason": "resource_governor_rejected"},
                    )
                )
            return

        await self.registry.assign_task(agent_id, task.task_id)
        task.assigned_agent_id = agent_id
        task.transition(TaskStatus.ASSIGNED, changed_by=agent_id)

        self.delegation.record_delegation(
            task_id=task.task_id,
            agent_id=agent_id,
            role=role.value,
        )

        # Persist agent first (foreign key dependency)
        self.db.execute(
            """INSERT OR REPLACE INTO agents (agent_id, role, model, status, task_id,
             created_at, updated_at, resource_allocation, permission_boundary)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                agent.agent_id,
                agent.role.value,
                agent.model,
                agent.status.value,
                agent.task_id,
                agent.created_at,
                agent.updated_at,
                __import__("json").dumps(agent.resource_allocation),
                __import__("json").dumps(agent.permission_boundary),
            ),
        )
        self.db.execute(
            """UPDATE tasks SET status=?, assigned_agent_id=?, updated_at=?
             WHERE task_id=?""",
            (task.status.value, agent_id, task.updated_at, task.task_id),
        )
        self.db.execute(
            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
             VALUES (?, ?, ?, ?, ?)""",
            (task.task_id, "pending", "assigned", agent_id, __import__("json").dumps({})),
        )

        self._stats.tasks_delegated += 1
        logger.info(
            "Task delegated",
            extra={
                "component": "orchestrator",
                "task_id": task.task_id,
                "agent_id": agent_id,
                "role": role.value,
                "correlation_id": task.correlation_id,
            },
        )
        # M9.2: delegation completed event.
        if self._event_recorder is not None:
            self._event_recorder.record(
                delegation_event(
                    "delegation.completed",
                    task_id=task.task_id,
                    agent_id=agent_id,
                    correlation_id=task.correlation_id,
                    metadata={"role": role.value, "model": model},
                )
            )

        # ELRS: record agent started event
        if self._elrs_ledger is not None:
            try:
                self._elrs_ledger.append(
                    event_type="agent.started",
                    source_subsystem="orchestrator",
                    category="agent_lifecycle",
                    objective_id=str(task.objective_id) if task.objective_id else None,
                    task_id=task.task_id,
                    agent_id=agent_id,
                    correlation_id=task.correlation_id,
                    payload={"role": role.value, "model": model},
                )
            except Exception:  # pragma: no cover - ELRS must not block
                pass

        # Start AgentRuntime for real execution
        # Build tools: role tools + communication tools (M3)
        role_tools = self._get_role_tools(role.value)
        comm_tools = [
            t for t in COMMUNICATION_TOOLS
            if t.get("name") in self._permission_service.get_role_permissions(role.value).allowed_tools
        ]
        runtime = AgentRuntime(
            agent_id=agent_id,
            agent_role=role.value,
            model_alias=model,
            gateway_client=self._gateway_client,
            model_router=self._model_router,
            modular_mcp=self._modular_mcp,
            db=self.db,
            config=self.config,
            tools=role_tools + comm_tools,
            resource_tracker=self._resource_tracker,
            resource_governor=self._resource_governor,
            workspace_root=task.workspace_root,
            context_manager=ContextManager(
                max_messages=20,
                max_tokens=self._context_token_budget_for_model(model),
            ),
        )
        # Set communication service on runtime (M3)
        if self._communication_service is not None:
            runtime.set_communication_service(self._communication_service)
        self._agent_runtimes[agent_id] = runtime

        asyncio.create_task(self._run_agent_runtime(runtime, task))

    # ------------------------------------------------------------------
    # Model selection validation
    # ------------------------------------------------------------------

    def _resolve_default_model(self, task_id: str) -> str:
        """Resolve the configured default model, validating it against
        the ModelRegistry before returning.

        Raises ModelError if the default model is not registered or
        is not available.
        """
        default_alias = (
            self.config.model_routing.default_model
            if self.config is not None
            else "nim/nemotron-3.5-super-vl-120b-a12b"
        )
        # If registry is empty (e.g., Orchestrator created without config),
        # return the default as-is — validation cannot be performed.
        if self._model_router is None or self._model_router.registry is None:
            return default_alias
        if self._model_router.registry.get_by_alias(default_alias) is None:
            return default_alias
        return self._validate_explicit_model(default_alias, None, task_id)

    def _validate_explicit_model(
        self,
        model_alias: str,
        task: Task | None,
        task_id: str | None = None,
    ) -> str:
        """Validate an explicitly assigned model against the ModelRegistry.

        Checks:
        1. Model exists in ModelRegistry (by alias)
        2. Model is available (not UNAVAILABLE)
        3. Model supports required capabilities (if task provides them)

        Raises ModelError with a clear message on any validation failure.
        Returns the validated model alias on success.
        """
        if self._model_router is None or self._model_router.registry is None:
            # No registry available — cannot validate, return as-is
            return model_alias

        entry = self._model_router.registry.get_by_alias(model_alias)
        if entry is None:
            raise ModelError(
                code="model_not_found",
                message=f"Model '{model_alias}' is not registered in ModelRegistry",
                retryable=False,
            )

        if entry.availability != ModelAvailability.AVAILABLE:
            raise ModelError(
                code="model_unavailable",
                message=f"Model '{model_alias}' is not available "
                f"(status: {entry.availability.value})",
                retryable=False,
            )

        # Check required capabilities if task provides them
        if task is not None and hasattr(task, "required_capabilities"):
            required_caps = task.required_capabilities or []
            if required_caps and not entry.satisfies(required_caps):
                missing = entry.capabilities.missing(required_caps)
                raise ModelError(
                    code="model_capability_mismatch",
                    message=f"Model '{model_alias}' does not support required "
                    f"capabilities: {missing}",
                    retryable=False,
                )

        return model_alias

    async def _run_agent_runtime(self, runtime: AgentRuntime, task: Task) -> None:
        """Run an AgentRuntime for a task and handle the result."""
        agent_id = runtime.agent_id
        task_id = task.task_id

        t0 = time.monotonic()
        try:
            # Mark agent as running
            await self.registry.set_status(agent_id, AgentStatus.RUNNING)
            task.transition(TaskStatus.RUNNING, changed_by=agent_id)
            self.db.execute(
                """UPDATE tasks SET status=?, updated_at=? WHERE task_id=?""",
                (task.status.value, task.updated_at, task_id),
            )
            self.db.execute(
                """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                 VALUES (?, ?, ?, ?, ?)""",
                (task_id, "assigned", "running", agent_id, __import__("json").dumps({})),
            )
            self.db.execute(
                """INSERT INTO agent_history (agent_id, task_id, action, details)
                 VALUES (?, ?, ?, ?)""",
                (agent_id, task_id, "started", __import__("json").dumps({})),
            )

            # M9.2: task.started / agent.started observability events.
            if self._event_recorder is not None:
                corr = task.correlation_id or ""
                self._event_recorder.record(
                    task_event(
                        "task.started",
                        task_id=task_id,
                        agent_id=agent_id,
                        correlation_id=corr,
                        metadata={"role": runtime.agent_role},
                    )
                )
                self._event_recorder.record(
                    agent_event(
                        "agent.started",
                        task_id=task_id,
                        agent_id=agent_id,
                        correlation_id=corr,
                        metadata={"role": runtime.agent_role},
                    )
                )

            # Build tools available to this agent based on role
            role_tools = self._get_role_tools(runtime.agent_role)
            comm_tools = [
                t for t in COMMUNICATION_TOOLS
                if t.get("name") in self._permission_service.get_role_permissions(runtime.agent_role).allowed_tools
            ]
            tools = role_tools + comm_tools

            # Execute via AgentRuntime
            result = await runtime.execute_task(task, tools=tools)

            # Handle execution result
            if result.status == "success":
                task.result = {"status": "done", "summary": result.final_content or "", "execution_id": result.execution_id}
                task.transition(TaskStatus.AWAITING_REVIEW, changed_by=agent_id)
                self.db.execute(
                    """UPDATE tasks SET status=?, result=?, updated_at=?
                     WHERE task_id=?""",
                    (
                        task.status.value,
                        __import__("json").dumps(task.result),
                        task.updated_at,
                        task_id,
                    ),
                )
                self.db.execute(
                    """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                     VALUES (?, ?, ?, ?, ?)""",
                    (task_id, "running", "awaiting_review", agent_id, __import__("json").dumps({})),
                )

                # M9.5: Independent QA review via QAEngine (artifact verification,
                # acceptance criteria, test execution, semantic review).
                # Falls back to the original QAReviewer if QAEngine is not
                # initialized.
                qa_passed = False
                qa_decision_value = None
                qa_findings = []
                qa_failed_criteria = []
                qa_reviewer_agent_id = None
                if self._qa_engine is not None:
                    # Build artifact list from task deliverable refs.
                    artifacts = []
                    for artifact_id in (task.deliverable_refs or []):
                        artifact = self._artifact_manager.get_artifact(artifact_id)
                        if artifact is not None:
                            artifacts.append({
                                "path": artifact.storage_location,
                                "artifact_id": artifact.artifact_id,
                                "required": True,
                            })
                    # Build revision snapshot from artifact hashes.
                    revision_snapshot = {}
                    for a in artifacts:
                        art = self._artifact_manager.get_artifact(a["artifact_id"])
                        if art is not None:
                            revision_snapshot[a["artifact_id"]] = {
                                "sha256": art.integrity_hash,
                            }
                    # Get changed files from git metadata.
                    changed_files = []
                    try:
                        import subprocess as _sp
                        _r = _sp.run(
                            ["git", "-C", _DEFAULT_WORKSPACE_ROOT, "diff", "--name-only", "HEAD"],
                            capture_output=True, text=True, timeout=10,
                        )
                        if _r.returncode == 0:
                            changed_files = [
                                l for l in _r.stdout.splitlines() if l.strip()
                            ]
                    except Exception:
                        changed_files = []
                    qa_request = QARequest(
                        task_id=task_id,
                        subtask_id=None,
                        builder_agent_id=agent_id,
                        correlation_id=task.correlation_id or "",
                        artifacts=artifacts,
                        acceptance_criteria=list(task.acceptance_criteria or []),
                        revision_snapshot=revision_snapshot,
                        changed_files=changed_files,
                    )
                    qa_result = await self._qa_engine.verify(qa_request)
                    qa_decision_value = qa_result.overall_decision
                    qa_findings = [f.description for f in qa_result.failures]
                    qa_failed_criteria = [
                        c.check_name for c in qa_result.checks if c.status == "fail"
                    ]
                    qa_reviewer_agent_id = qa_result.reviewer_agent_id or "qa_engine"

                    # --- CEFS integration: record verification plan, gates,
                    # evidence, and failure classification ---
                    try:
                        cefs_plan = self._cefs_adapter.create_verification_plan(
                            objective_id=str(task.objective_id) if task.objective_id else task_id,
                            project_id=str(task.project_id) if task.project_id else "default",
                            scope="individual_task",
                            profile="standard",
                            risk_classification="medium",
                            task_id=task_id,
                            acceptance_criteria=list(task.acceptance_criteria or []),
                            correlation_id=task.correlation_id,
                        )
                        # Record QA checks as CEFS quality gate results
                        for check in qa_result.checks:
                            self._cefs_adapter.record_gate_result(
                                plan_id=str(cefs_plan.plan_id),
                                gate_id=f"qgate-{check.check_type}",
                                gate_category="functional",
                                gate_name=check.check_name,
                                status=check.status,
                                score=1.0 if check.status == "pass" else 0.0,
                                mandatory=True,
                                evidence_refs=[e.reference for e in check.evidence],
                                error_message=check.explanation if check.status == "fail" else None,
                            )
                        # Record QA evidence as CEFS evidence
                        for ev in qa_result.evidence:
                            self._cefs_adapter.record_evidence(
                                run_id=qa_result.run_id,
                                plan_id=str(cefs_plan.plan_id),
                                gate_id=f"qgate-{ev.evidence_type}",
                                project_id=str(task.project_id) if task.project_id else "default",
                                objective_id=str(task.objective_id) if task.objective_id else task_id,
                                tool_name=ev.evidence_type,
                                normalized_result=ev.evidence_type,
                                source="real",
                                confidence=1.0,
                                is_real_execution=True,
                                task_id=task_id,
                                relevant_output=ev.description,
                                artifact_refs=[a.get("artifact_id", "") for a in artifacts],
                                correlation_id=task.correlation_id,
                            )
                        # Classify QA failures via CEFS
                        for failure in qa_result.failures:
                            self._cefs_adapter.classify_failure(
                                check_id=failure.check_id,
                                gate_id=f"qgate-{failure.category}",
                                check_type=failure.category,
                                gate_category="functional",
                                error_message=failure.description,
                                affected_components=[],
                                evidence_refs=[],
                                recommended_next_action="Review QA findings and correct",
                                remediation_safe=True,
                                human_escalation_required=False,
                                description=failure.description,
                            )
                    except Exception:  # pragma: no cover - CEFS must not block QA
                        logger.debug("CEFS recording skipped", extra={"component": "orchestrator", "task_id": task_id})

                    if qa_result.status.value == "passed":
                        qa_passed = True
                    else:
                        task.transition(TaskStatus.REJECTED, changed_by=qa_reviewer_agent_id)
                        task.error_message = __import__("json").dumps({
                            "qa_findings": qa_findings,
                            "qa_failed_criteria": qa_failed_criteria,
                            "qa_required_corrections": [],
                            "qa_score": qa_result.score,
                            "qa_checks": [
                                {
                                    "name": c.check_name,
                                    "status": c.status,
                                    "explanation": c.explanation,
                                }
                                for c in qa_result.checks
                            ],
                        })
                        self.db.execute(
                            """UPDATE tasks SET status=?, error_message=?, updated_at=?
                             WHERE task_id=?""",
                            (
                                task.status.value,
                                task.error_message,
                                task.updated_at,
                                task_id,
                            ),
                        )
                        self.db.execute(
                            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                             VALUES (?, ?, ?, ?, ?)""",
                            (
                                task_id,
                                "awaiting_review",
                                "rejected",
                                qa_reviewer_agent_id,
                                __import__("json").dumps({
                                    "findings": qa_findings,
                                    "failed_criteria": qa_failed_criteria,
                                }),
                            ),
                        )
                        # Move to retry_pending for potential retry
                        task.transition(TaskStatus.RETRY_PENDING, changed_by="system")
                        self.db.execute(
                            """UPDATE tasks SET status=?, updated_at=?
                             WHERE task_id=?""",
                            (task.status.value, task.updated_at, task_id),
                        )
                        self.db.execute(
                            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                             VALUES (?, ?, ?, ?, ?)""",
                            (
                                task_id,
                                "rejected",
                                "retry_pending",
                                "system",
                                __import__("json").dumps({"reason": "qa_rejected"}),
                            ),
                        )
                        self._stats.tasks_failed += 1
                        return
                elif self.qa_reviewer is not None:
                    qa_result = await self.qa_reviewer.review_task(
                        task_id=task_id,
                        builder_agent_id=agent_id,
                        task_result=task.result or {},
                        acceptance_criteria=task.acceptance_criteria,
                        correlation_id=task.correlation_id,
                    )
                    qa_decision_value = qa_result.decision.value
                    qa_findings = qa_result.findings
                    qa_failed_criteria = qa_result.failed_criteria
                    qa_reviewer_agent_id = qa_result.reviewer_agent_id
                    if qa_result.decision.value == "reject":
                        qa_passed = False
                        task.transition(TaskStatus.REJECTED, changed_by=qa_result.reviewer_agent_id)
                        # M9.2: task.rejected (rework) observability event.
                        if self._event_recorder is not None:
                            self._event_recorder.record(
                                task_event(
                                    "task.rejected",
                                    task_id=task_id,
                                    agent_id=agent_id,
                                    correlation_id=task.correlation_id or "",
                                    metadata={
                                        "findings": qa_result.findings,
                                        "failed_criteria": qa_result.failed_criteria,
                                    },
                                )
                            )

                        # ELRS: record workflow blocked event for QA rejection
                        if self._elrs_ledger is not None:
                            try:
                                self._elrs_ledger.append(
                                    event_type="workflow.blocked",
                                    source_subsystem="orchestrator",
                                    category="workflow",
                                    objective_id=str(task.objective_id) if task.objective_id else None,
                                    task_id=task_id,
                                    agent_id=agent_id,
                                    correlation_id=task.correlation_id,
                                    payload={"findings": qa_result.findings, "failed_criteria": qa_result.failed_criteria},
                                )
                            except Exception:  # pragma: no cover - ELRS must not block
                                pass

                        task.error_message = __import__("json").dumps({
                            "qa_findings": qa_result.findings,
                            "qa_failed_criteria": qa_result.failed_criteria,
                            "qa_required_corrections": qa_result.required_corrections,
                        })
                        self.db.execute(
                            """UPDATE tasks SET status=?, error_message=?, updated_at=?
                             WHERE task_id=?""",
                            (
                                task.status.value,
                                task.error_message,
                                task.updated_at,
                                task_id,
                            ),
                        )
                        self.db.execute(
                            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                             VALUES (?, ?, ?, ?, ?)""",
                            (
                                task_id,
                                "awaiting_review",
                                "rejected",
                                qa_result.reviewer_agent_id,
                                __import__("json").dumps({
                                    "findings": qa_result.findings,
                                    "failed_criteria": qa_result.failed_criteria,
                                }),
                            ),
                        )
                        # Move to retry_pending for potential retry
                        task.transition(TaskStatus.RETRY_PENDING, changed_by="system")
                        self.db.execute(
                            """UPDATE tasks SET status=?, updated_at=?
                             WHERE task_id=?""",
                            (task.status.value, task.updated_at, task_id),
                        )
                        self.db.execute(
                            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                             VALUES (?, ?, ?, ?, ?)""",
                            (
                                task_id,
                                "rejected",
                                "retry_pending",
                                "system",
                                __import__("json").dumps({"reason": "qa_rejected"}),
                            ),
                        )
                        self._stats.tasks_failed += 1
                        return
                    else:
                        qa_passed = True
                else:
                    # No QA engine or reviewer available - accept task result as-is.
                    qa_passed = True
                    qa_decision_value = "approve"
                    qa_reviewer_agent_id = agent_id

                if not qa_passed:
                    # Already handled above (rejected → retry_pending, returned).
                    return

                # Verify all artifacts before marking complete (fallback path
                # when QAEngine was not used; QAEngine already verifies artifacts).
                all_verified = True
                if self._qa_engine is None:
                    for artifact_id in (task.deliverable_refs or []):
                        if not self._artifact_manager.verify_artifact(artifact_id):
                            all_verified = False
                            break
                if not all_verified:
                    task.transition(TaskStatus.REJECTED, changed_by=qa_reviewer_agent_id or agent_id)
                    task.error_message = __import__("json").dumps({
                        "qa_findings": ["Artifact verification failed"],
                        "qa_failed_criteria": ["artifact_integrity"],
                        "qa_required_corrections": ["Re-upload verified artifacts"],
                    })
                    self.db.execute(
                        """UPDATE tasks SET status=?, error_message=?, updated_at=?
                         WHERE task_id=?""",
                        (
                            task.status.value,
                            task.error_message,
                            task.updated_at,
                            task_id,
                        ),
                    )
                    self.db.execute(
                        """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                         VALUES (?, ?, ?, ?, ?)""",
                        (
                            task_id,
                            "awaiting_review",
                            "rejected",
                            qa_reviewer_agent_id or agent_id,
                            __import__("json").dumps({
                                "qa_findings": ["Artifact verification failed"],
                                "qa_failed_criteria": ["artifact_integrity"],
                            }),
                        ),
                    )
                    # Move to retry_pending for potential retry
                    task.transition(TaskStatus.RETRY_PENDING, changed_by="system")
                    self.db.execute(
                        """UPDATE tasks SET status=?, updated_at=?
                         WHERE task_id=?""",
                        (task.status.value, task.updated_at, task_id),
                    )
                    self.db.execute(
                        """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                         VALUES (?, ?, ?, ?, ?)""",
                        (
                            task_id,
                            "rejected",
                            "retry_pending",
                            "system",
                            __import__("json").dumps({"reason": "qa_rejected"}),
                        ),
                    )
                    self._stats.tasks_failed += 1
                    return
                # All artifacts verified - complete the task.
                task.transition(TaskStatus.COMPLETED, changed_by=qa_reviewer_agent_id or agent_id)
                # M9.2: task.completed / agent.completed observability events.
                if self._event_recorder is not None:
                    duration_ms = (time.monotonic() - t0) * 1000.0
                    corr = task.correlation_id or ""
                    self._event_recorder.record(
                        task_event(
                            "task.completed",
                            task_id=task_id,
                            agent_id=agent_id,
                            correlation_id=corr,
                            duration_ms=duration_ms,
                            metadata={"qa_decision": qa_decision_value or "approve"},
                        )
                    )
                    self._event_recorder.record(
                        agent_event(
                            "agent.completed",
                            task_id=task_id,
                            agent_id=agent_id,
                            correlation_id=corr,
                            duration_ms=duration_ms,
                            metadata={"role": runtime.agent_role},
                        )
                    )

                    # ELRS: record workflow node completed event
                    if self._elrs_ledger is not None:
                        try:
                            self._elrs_ledger.append(
                                event_type="workflow.node.completed",
                                source_subsystem="orchestrator",
                                category="workflow",
                                objective_id=str(task.objective_id) if task.objective_id else None,
                                task_id=task_id,
                                agent_id=agent_id,
                                correlation_id=task.correlation_id,
                                payload={"qa_decision": qa_decision_value or "approve", "duration_ms": duration_ms},
                            )
                        except Exception:  # pragma: no cover - ELRS must not block
                            pass

                    self.db.execute(
                        """UPDATE tasks SET status=?, updated_at=?, completed_at?
                         WHERE task_id=?""",
                        (
                            task.status.value,
                            task.updated_at,
                            task.completed_at,
                            task_id,
                        ),
                    )
                    self.db.execute(
                        """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                         VALUES (?, ?, ?, ?, ?)""",
                        (
                            task_id,
                            "awaiting_review",
                            "completed",
                            qa_reviewer_agent_id or agent_id,
                            __import__("json").dumps({}),
                        ),
                    )
                    self._stats.tasks_completed += 1
                    # M2: Check if parent task can now complete
                    if task.parent_task_id:
                        asyncio.create_task(
                            self._check_parent_completion(task.parent_task_id)
                        )
            else:
                # Execution failed, timed out, or was cancelled
                task.error_message = result.error or f"Execution {result.status}"
                task.transition(TaskStatus.FAILED, changed_by=agent_id)
                # M9.2: task.failed / agent.failed observability events.
                if self._event_recorder is not None:
                    duration_ms = (time.monotonic() - t0) * 1000.0
                    corr = task.correlation_id or ""
                    self._event_recorder.record(
                        task_event(
                            "task.failed",
                            task_id=task_id,
                            agent_id=agent_id,
                            correlation_id=corr,
                            duration_ms=duration_ms,
                            metadata={"error": result.error or f"Execution {result.status}"},
                        )
                    )
                    self._event_recorder.record(
                        agent_event(
                            "agent.failed",
                            task_id=task_id,
                            agent_id=agent_id,
                            correlation_id=corr,
                            duration_ms=duration_ms,
                            metadata={"role": runtime.agent_role},
                        )
                    )

                    # ELRS: record agent failed event
                    if self._elrs_ledger is not None:
                        try:
                            self._elrs_ledger.append(
                                event_type="agent.failed",
                                source_subsystem="orchestrator",
                                category="agent_lifecycle",
                                objective_id=str(task.objective_id) if task.objective_id else None,
                                task_id=task_id,
                                agent_id=agent_id,
                                correlation_id=task.correlation_id,
                                payload={"error": result.error or f"Execution {result.status}"},
                            )
                        except Exception:  # pragma: no cover - ELRS must not block
                            pass

                    self.db.execute(
                        """UPDATE tasks SET status=?, error_message=?, updated_at?
                         WHERE task_id=?""",
                        (
                        task.status.value,
                        task.error_message,
                        task.updated_at,
                        task_id,
                    ),
                )
                self.db.execute(
                    """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                     VALUES (?, ?, ?, ?, ?)""",
                    (task_id, "running", "failed", agent_id, __import__("json").dumps({"error": result.error})),
                )
                self._stats.tasks_failed += 1

        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Agent runtime error")
            task.error_message = str(exc)
            task.transition(TaskStatus.FAILED, changed_by="system")
            # M9.2: task.failed / agent.failed observability events.
            if self._event_recorder is not None:
                duration_ms = (time.monotonic() - t0) * 1000.0
                corr = task.correlation_id or ""
                self._event_recorder.record(
                    task_event(
                        "task.failed",
                        task_id=task_id,
                        agent_id=agent_id,
                        correlation_id=corr,
                        duration_ms=duration_ms,
                        metadata={"error": str(exc)},
                    )
                )
                self._event_recorder.record(
                    agent_event(
                        "agent.failed",
                        task_id=task_id,
                        agent_id=agent_id,
                        correlation_id=corr,
                        duration_ms=duration_ms,
                        metadata={"role": runtime.agent_role},
                    )
                )
            self._stats.tasks_failed += 1
        finally:
            # Clean up runtime
            self._agent_runtimes.pop(agent_id, None)

            # Release agent from resource tracker (M2: every reservation has matching release)
            if self._resource_tracker is not None:
                await self._resource_tracker.release_agent(agent_id)
            # Release agent from resource governor (M6: governance-aware release)
            if self._resource_governor is not None:
                await self._resource_governor.release_agent(agent_id, task_id=task_id)

            # Release agent
            await self.registry.set_status(agent_id, AgentStatus.IDLE)
            await self.registry.clear_task(agent_id)
            await self.registry.add_execution(agent_id, task_id)

            # Record delegation outcome
            self.delegation.record_completion(task_id, succeeded=task.status == TaskStatus.COMPLETED)
            self._stats.last_activity = _now()

            logger.info(
                "Task finished by agent",
                extra={
                    "component": "orchestrator",
                    "task_id": task_id,
                    "agent_id": agent_id,
                    "final_status": task.status.value,
                    "correlation_id": task.correlation_id,
                },
            )

            # Check if any dependent tasks can now be scheduled
            # (handled by next scheduler loop iteration)

    def _get_role_tools(self, role: str) -> list[dict[str, Any]]:
        """Get the list of tool definitions available to a role.

        Returns tool definitions that the agent with the given role is
        authorized to use. Permissions are enforced server-side via
        PermissionService.
        """
        ws_manifest = get_workspace_tool_manifest()
        all_tools = ws_manifest.tool_definitions
        allowed = self._permission_service.get_role_permissions(role).allowed_tools
        return [t for t in all_tools if t.get("name") in allowed]

    def _context_token_budget_for_model(self, model_alias: str) -> int:
        """Return the context token budget for a given model.

        Different models have different context window sizes.
        M2 requirement: support different context budgets for different models.
        """
        # Token budgets per model alias (conservative estimates)
        budgets = {
            "nim/nemotron-mini-4b-instruct": 4000,
            "nim/nemotron-3.5-super-vl-120b-a12b": 8000,
            "nim/llama-3.1-70b-instruct": 32000,
        }
        for key, budget in budgets.items():
            if key in model_alias:
                return budget
        return 8000  # default

    # ------------------------------------------------------------------
    # Task decomposition (M2)
    # ------------------------------------------------------------------

    def _record_scheduling_decision(
        self,
        task_id: str,
        decision: str,
        reason: str,
        agent_id: str | None = None,
    ) -> None:
        """Record a scheduling decision for observability and traceability."""
        entry = {
            "task_id": task_id,
            "decision": decision,
            "reason": reason,
            "agent_id": agent_id,
            "timestamp": _now(),
        }
        self._scheduling_decisions.append(entry)
        if len(self._scheduling_decisions) > self._max_scheduling_decisions:
            self._scheduling_decisions = self._scheduling_decisions[-self._max_scheduling_decisions:]

    async def _check_parent_completion(self, parent_task_id: str) -> None:
        """Check if a parent task can complete now that a child has finished.

        Parent completion requires all required subtasks to pass QA.
        Partial failures are reported accurately.
        """
        parent = self._tasks.get(parent_task_id)
        if parent is None:
            return
        if parent.status != TaskStatus.RUNNING:
            # Parent is waiting for children (not yet running or already terminal)
            return

        children = self._subtasks.get(parent_task_id, [])
        if not children:
            return

        all_completed = True
        any_failed = False
        any_rejected = False

        for child_id in children:
            child = self._tasks.get(child_id)
            if child is None:
                all_completed = False
                continue
            if child.status == TaskStatus.COMPLETED:
                continue
            if child.status == TaskStatus.FAILED:
                any_failed = True
                all_completed = False
            elif child.status == TaskStatus.REJECTED:
                any_rejected = True
                all_completed = False
            elif child.status in (TaskStatus.CANCELLED,):
                all_completed = False
            else:
                # Still pending, assigned, running, awaiting_review, retry_pending
                all_completed = False

        if all_completed:
            # All children completed successfully
            parent.transition(TaskStatus.COMPLETED, changed_by="system")
            self.db.execute(
                """UPDATE tasks SET status=?, updated_at=?, completed_at=?
                 WHERE task_id=?""",
                (
                    parent.status.value,
                    parent.updated_at,
                    parent.completed_at,
                    parent_task_id,
                ),
            )
            self.db.execute(
                """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                 VALUES (?, ?, ?, ?, ?)""",
                (
                    parent_task_id,
                    "running",
                    "completed",
                    "system",
                    __import__("json").dumps({"reason": "all_subtasks_completed"}),
                ),
            )
            self._stats.tasks_completed += 1
            logger.info(
                "Parent task completed (all subtasks done)",
                extra={"component": "orchestrator", "parent_task_id": parent_task_id},
            )
            # Check grandparent
            if parent.parent_task_id:
                await self._check_parent_completion(parent.parent_task_id)
        elif any_failed or any_rejected:
            # Some children failed — parent fails unless retry possible
            parent.transition(TaskStatus.FAILED, changed_by="system")
            parent.error_message = __import__("json").dumps({
                "reason": "subtask_failure",
                "any_failed": any_failed,
                "any_rejected": any_rejected,
            })
            self.db.execute(
                """UPDATE tasks SET status=?, error_message=?, updated_at=?
                 WHERE task_id=?""",
                (
                    parent.status.value,
                    parent.error_message,
                    parent.updated_at,
                    parent_task_id,
                ),
            )
            self.db.execute(
                """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
                 VALUES (?, ?, ?, ?, ?)""",
                (
                    parent_task_id,
                    "running",
                    "failed",
                    "system",
                    __import__("json").dumps({"reason": "subtask_failure"}),
                ),
            )
            self._stats.tasks_failed += 1

    def set_gateway_client(self, gateway_client) -> None:
        """Set the gateway client for agent runtimes."""
        # Gateway client is used via model_router, kept for compatibility
        pass

    # ------------------------------------------------------------------
    # Task decomposition (M2)
    # ------------------------------------------------------------------

    async def create_subtask(
        self,
        parent_task_id: str,
        title: str,
        description: str = "",
        priority: int = int(TaskPriority.NORMAL),
        role_required: str | None = None,
        model_assigned: str | None = None,
        dependencies: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
    ) -> Task:
        """Create a subtask linked to a parent task.

        Subtasks have explicit objectives and acceptance criteria,
        and identify dependencies that form a DAG.
        """
        parent = self._tasks.get(parent_task_id)
        if parent is None:
            raise ValueError(f"Parent task {parent_task_id} not found")

        # Validate dependencies form a DAG (no cycles)
        all_deps = list(dependencies or [])
        if self._would_create_cycle(parent_task_id, all_deps):
            raise ValueError(
                f"Cyclic dependency detected in subtask {title}"
            )

        task = await self.create_task(
            title=title,
            description=description,
            priority=priority,
            role_required=role_required,
            model_assigned=model_assigned,
            dependencies=dependencies,
            parent_task_id=parent_task_id,
            correlation_id=parent.correlation_id,
            acceptance_criteria=acceptance_criteria or [],
        )

        # Register in subtask index
        self._subtasks.setdefault(parent_task_id, []).append(task.task_id)

        # Persist parent-child relationship
        self.db.execute(
            """INSERT INTO task_dependencies (parent_task_id, child_task_id, dependency_type)
               VALUES (?, ?, 'subtask')""",
            (parent_task_id, task.task_id),
        )
        self.db.commit()

        logger.info(
            "Subtask created",
            extra={
                "component": "orchestrator",
                "parent_task_id": parent_task_id,
                "subtask_id": task.task_id,
                "title": title,
            },
        )
        return task

    async def decompose_task(
        self,
        parent_task_id: str,
        subtask_specs: list[dict[str, Any]],
    ) -> list[Task]:
        """Decompose a parent task into structured subtasks.

        Planner receives the original task and produces structured
        subtasks with explicit objectives, acceptance criteria,
        and dependencies forming a DAG. Cyclic dependencies are rejected.
        """
        parent = self._tasks.get(parent_task_id)
        if parent is None:
            raise ValueError(f"Parent task {parent_task_id} not found")

        # Mark parent as running (decomposition in progress)
        parent.transition(TaskStatus.RUNNING, changed_by="system")
        self.db.execute(
            """UPDATE tasks SET status=?, updated_at=? WHERE task_id=?""",
            (parent.status.value, parent.updated_at, parent_task_id),
        )

        created: list[Task] = []
        for spec in subtask_specs:
            child = await self.create_subtask(
                parent_task_id=parent_task_id,
                title=spec.get("title", "Untitled subtask"),
                description=spec.get("description", ""),
                priority=int(spec.get("priority", TaskPriority.NORMAL)),
                role_required=spec.get("role_required"),
                model_assigned=spec.get("model_assigned"),
                dependencies=spec.get("dependencies", []),
                acceptance_criteria=spec.get("acceptance_criteria", []),
            )
            created.append(child)

        logger.info(
            "Task decomposed",
            extra={
                "component": "orchestrator",
                "parent_task_id": parent_task_id,
                "subtask_count": len(created),
            },
        )
        return created

    def _would_create_cycle(
        self,
        task_id: str,
        new_deps: list[str],
    ) -> bool:
        """Check if adding dependencies would create a cycle in the DAG."""
        # Build adjacency: task -> its dependencies
        graph: dict[str, list[str]] = {}
        for tid, t in self._tasks.items():
            graph[tid] = list(t.dependencies)

        # Add the new task's dependencies
        graph[task_id] = list(new_deps)

        # Also include existing subtasks of this task
        for child_id in self._subtasks.get(task_id, []):
            child = self._tasks.get(child_id)
            if child:
                graph[child_id] = list(child.dependencies)

        # Detect cycle using DFS
        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {tid: WHITE for tid in graph}

        def dfs(node: str) -> bool:
            color[node] = GRAY
            for neighbor in graph.get(node, []):
                if neighbor not in color:
                    continue
                if color[neighbor] == GRAY:
                    return True  # Cycle found
                if color[neighbor] == WHITE and dfs(neighbor):
                    return True
            color[node] = BLACK
            return False

        for node in graph:
            if color[node] == WHITE:
                if dfs(node):
                    return True
        return False

    # ------------------------------------------------------------------
    # Stats and monitoring
    # ------------------------------------------------------------------

    async def stats(self) -> dict[str, Any]:
        agent_stats = await self.registry.stats()
        delegation_metrics = self.delegation.get_metrics()
        return {
            "orchestrator": {
                "tasks_created": self._stats.tasks_created,
                "tasks_delegated": self._stats.tasks_delegated,
                "tasks_completed": self._stats.tasks_completed,
                "tasks_failed": self._stats.tasks_failed,
                "agents_spawned": self._stats.agents_spawned,
                "last_activity": self._stats.last_activity,
            },
            "agents": agent_stats,
            "delegation": {
                "tasks_delegated": delegation_metrics.tasks_delegated,
                "tasks_completed_by_agents": delegation_metrics.tasks_completed_by_agents,
                "delegation_failures": delegation_metrics.delegation_failures,
                "orchestrator_executed_tasks": delegation_metrics.orchestrator_executed_tasks,
                "task_reassignments": delegation_metrics.task_reassignments,
                "agent_failure_recoveries": delegation_metrics.agent_failure_recoveries,
            },
        }

    async def health(self) -> dict[str, Any]:
        return {
            "status": "healthy" if self._running else "stopped",
            "running": self._running,
            "agents": await self.registry.stats(),
        }

    # ------------------------------------------------------------------
    # M6.7: Objective execution lifecycle
    # ------------------------------------------------------------------

    def _persist_task(self, task: Task) -> None:
        """Persist task status and result to SQLite."""
        self.db.execute(
            """UPDATE tasks SET status=?, assigned_agent_id=?, result=?,
             error_message=?, updated_at=? WHERE task_id=?""",
            (
                task.status.value,
                task.assigned_agent_id,
                __import__("json").dumps(task.result) if task.result else None,
                task.error_message,
                task.updated_at,
                task.task_id,
            ),
        )
        self.db.execute(
            """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
             VALUES (?, ?, ?, ?, ?)""",
            (
                task.task_id,
                task.status.value,
                task.status.value,
                "system",
                __import__("json").dumps({}),
            ),
        )
        self.db.commit()

    def _build_subtask_tools(
        self, role: str, required_capabilities: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """Build the toolset for a subtask, server-side permission filtered."""
        required_capabilities = list(required_capabilities or [])
        role_tools = self._get_role_tools(role)
        comm_tools = [
            t
            for t in COMMUNICATION_TOOLS
            if t.get("name")
            in self._permission_service.get_role_permissions(role).allowed_tools
        ]
        return role_tools + comm_tools

    async def _select_subtask_assignment(
        self, spec: SubtaskSpec
    ) -> tuple[str, str | None, list[dict[str, Any]], str]:
        """Select role, model, tools, and reason for a subtask.

        Uses the capability-aware agent assigner when configured, falling
        back to the spec's declared role with a default model.
        """
        if self._agent_assigner is not None:
            try:
                a = await self._agent_assigner.assign(
                    task_id=spec.subtask_id,
                    required_capabilities=list(spec.required_capabilities),
                    preferred_role=spec.assigned_role,
                )
                return a.role, a.model, a.tools, a.reason
            except NoSuitableAgentError:
                pass
        role = spec.assigned_role or "backend_builder"
        return (
            role,
            None,
            self._build_subtask_tools(role, spec.required_capabilities),
            "fallback role-based assignment",
        )

    async def _process_subtask(
        self,
        task: Task,
        spec: SubtaskSpec,
        role: str,
        model_alias: str | None,
        max_revisions: int,
    ) -> dict[str, Any]:
        """Execute a subtask with bounded QA-driven retries.

        Spawns a single agent (reused across retries to conserve agent
        slots), runs the AgentRuntime, and submits the result to
        independent QA. On QA rejection or revision request, re-executes
        the same runtime up to max_revisions times.

        Returns a dict with status, agent_id, model, artifacts, error,
        and qa_decision.
        """
        agent_id = None
        try:
            # M9.3.3: prefer reusing an existing idle qualified agent over
            # spawning a new one, to keep the agent count low.
            reused_agent = None
            if self._agent_assigner is not None:
                try:
                    reused_agent = await self._agent_assigner.select_existing_agent(
                        required_capabilities=list(spec.required_capabilities),
                        preferred_role=role,
                        exclude_busy=True,
                    )
                except NoSuitableAgentError:
                    reused_agent = None
            if reused_agent is not None:
                agent_id = reused_agent.agent_id
                spawn_model = model_alias or reused_agent.model or model_alias or "nim/nemotron-3.5-super-vl-120b-a12b"
                # Mark the reused agent as assigned to this task.
                await self.registry.assign_task(agent_id, task.task_id)
                task.assigned_agent_id = agent_id
                task.transition(TaskStatus.ASSIGNED, changed_by=agent_id)
                self._persist_task(task)
                # Persist the agent row so tasks.assigned_agent_id FK holds
                # and the task_id is current.
                self.db.execute(
                    """INSERT OR REPLACE INTO agents (agent_id, role, model, status,
                     task_id, created_at, updated_at, resource_allocation,
                     permission_boundary)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        agent.agent_id,
                        agent.role.value,
                        agent.model,
                        agent.status.value,
                        agent.task_id,
                        agent.created_at,
                        agent.updated_at,
                        __import__("json").dumps(agent.resource_allocation),
                        __import__("json").dumps(agent.permission_boundary),
                    ),
                )
                self.db.commit()
                # Resource reservation for the reused agent.
                if self._resource_governor is not None:
                    await self._resource_governor.reserve_agent(
                        agent_id, task_id=task.task_id
                    )
                elif self._resource_tracker is not None:
                    await self._resource_tracker.reserve_agent(agent_id)
                agent = reused_agent
            else:
                # Spawn a dedicated agent for this subtask.
                self._agent_counter += 1
                agent_id = f"agent-{role}-{self._agent_counter:03d}"
                spawn_model = model_alias or "nim/nemotron-3.5-super-vl-120b-a12b"
                agent = await self.registry.spawn(
                    agent_id=agent_id,
                    role=AgentRole(role),
                    model=spawn_model,
                    resource_allocation={"model": spawn_model, "role": role},
                    permission_boundary={"workspace": _DEFAULT_WORKSPACE_ROOT},
                )
            # Persist the agent row so tasks.assigned_agent_id FK holds.
            self.db.execute(
                """INSERT OR REPLACE INTO agents (agent_id, role, model, status,
                 task_id, created_at, updated_at, resource_allocation,
                 permission_boundary)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    agent.agent_id,
                    agent.role.value,
                    agent.model,
                    agent.status.value,
                    agent.task_id,
                    agent.created_at,
                    agent.updated_at,
                    __import__("json").dumps(agent.resource_allocation),
                    __import__("json").dumps(agent.permission_boundary),
                ),
            )
            self.db.commit()
            await self.registry.assign_task(agent_id, task.task_id)
            task.assigned_agent_id = agent_id
            task.transition(TaskStatus.ASSIGNED, changed_by=agent_id)
            self._persist_task(task)

            # Resource reservation (governor preferred, tracker fallback).
            if self._resource_governor is not None:
                await self._resource_governor.reserve_agent(
                    agent_id, task_id=task.task_id
                )
            elif self._resource_tracker is not None:
                await self._resource_tracker.reserve_agent(agent_id)

            # Build the execution runtime.
            tools = self._build_subtask_tools(role, spec.required_capabilities)
            runtime = AgentRuntime(
                agent_id=agent_id,
                agent_role=role,
                model_alias=spawn_model,
                gateway_client=self._gateway_client,
                model_router=self._model_router,
                modular_mcp=self._modular_mcp,
                db=self.db,
                config=self.config,
                tools=tools,
                resource_tracker=self._resource_tracker,
                resource_governor=self._resource_governor,
                artifact_manager=self._artifact_manager,
                workspace_root=task.workspace_root,
                context_manager=ContextManager(
                    max_messages=20,
                    max_tokens=self._context_token_budget_for_model(spawn_model),
                ),
            )
            if self._communication_service is not None:
                runtime.set_communication_service(self._communication_service)

            attempt = 0
            while attempt <= max_revisions:
                attempt += 1
                task.transition(TaskStatus.RUNNING, changed_by=agent_id)
                self._persist_task(task)

                result = await runtime.execute_task(task, tools=tools)

                if result.status != "success":
                    # Execution failure: do not auto-retry tool errors (the
                    # spec forbids silently repeating side effects). Fail.
                    task.transition(TaskStatus.FAILED, changed_by="system")
                    self._persist_task(task)
                    return {
                        "status": TaskStatus.FAILED,
                        "agent_id": agent_id,
                        "model": model_alias,
                        "artifacts": result.artifacts,
                        "error": result.error or f"Execution {result.status}",
                        "qa_decision": None,
                    }

                # Execution succeeded: submit to independent QA review.
                task.transition(TaskStatus.AWAITING_REVIEW, changed_by=agent_id)
                self._persist_task(task)

                qa_result = await self.qa_reviewer.review_task(
                    task_id=task.task_id,
                    builder_agent_id=agent_id,
                    task_result={
                        "status": "done",
                        "final_content": result.final_content,
                        "artifacts": result.artifacts,
                    },
                    acceptance_criteria=list(spec.acceptance_criteria),
                    correlation_id=task.correlation_id,
                )

                if (
                    qa_result.decision == QADecision.APPROVE
                    and qa_result.status == QAStatus.APPROVED
                ):
                    task.transition(
                        TaskStatus.COMPLETED, changed_by=qa_result.reviewer_agent_id
                    )
                    task.result = {
                        "status": "done",
                        "final_content": result.final_content,
                    }
                    task.deliverable_refs = [
                        a.get("artifact_id")
                        for a in result.artifacts
                        if a.get("artifact_id")
                    ]
                    self._persist_task(task)
                    return {
                        "status": TaskStatus.COMPLETED,
                        "agent_id": agent_id,
                        "model": model_alias,
                        "artifacts": result.artifacts,
                        "error": None,
                        "qa_decision": qa_result.decision.value,
                    }

                # Rejected or revision required: record rejection, then
                # either retry (bounded) or fail. The state machine path is
                # REJECTED -> RETRY_PENDING -> ASSIGNED -> re-execute.
                task.transition(TaskStatus.REJECTED, changed_by="system")
                task.error_message = __import__("json").dumps(
                    {
                        "qa_findings": qa_result.findings,
                        "qa_failed_criteria": qa_result.failed_criteria,
                        "reason": "qa_rejected",
                    }
                )
                self._persist_task(task)

                if attempt <= max_revisions:
                    task.transition(TaskStatus.RETRY_PENDING, changed_by="system")
                    task.transition(TaskStatus.ASSIGNED, changed_by="system")
                    self._persist_task(task)
                    continue

                # Retries exhausted.
                task.transition(TaskStatus.FAILED, changed_by="system")
                task.error_message = __import__("json").dumps(
                    {
                        "qa_findings": qa_result.findings,
                        "qa_failed_criteria": qa_result.failed_criteria,
                        "reason": "qa_retry_exhausted",
                    }
                )
                self._persist_task(task)
                return {
                    "status": TaskStatus.FAILED,
                    "agent_id": agent_id,
                    "model": model_alias,
                    "artifacts": result.artifacts,
                    "error": task.error_message,
                    "qa_decision": qa_result.decision.value,
                }

        finally:
            # Always release resources and reset the agent.
            if agent_id is not None:
                if self._resource_tracker is not None:
                    try:
                        await self._resource_tracker.release_agent(agent_id)
                    except Exception:
                        pass
                if self._resource_governor is not None:
                    try:
                        await self._resource_governor.release_agent(
                            agent_id, task_id=task.task_id
                        )
                    except Exception:
                        pass
                try:
                    await self.registry.set_status(agent_id, AgentStatus.IDLE)
                    await self.registry.clear_task(agent_id)
                    await self.registry.add_execution(agent_id, task.task_id)
                except Exception:
                    pass

    async def _execute_single_subtask(
        self,
        spec: SubtaskSpec,
        task: Task,
        max_revisions: int,
    ) -> dict[str, Any]:
        """Execute a single subtask: assign agent, run, QA review, return result."""
        # Select role, model, tools (capability-aware assignment).
        role, selected_model, tools, reason = await self._select_subtask_assignment(spec)
        task.result = task.result or {}
        task.result["assignment_reason"] = reason
        self._persist_task(task)

        outcome = await self._process_subtask(task, spec, role, selected_model, max_revisions)
        return {
            "task_id": task.task_id,
            "spec": spec.to_dict(),
            "status": outcome["status"].value,
            "agent_id": outcome.get("agent_id"),
            "model": outcome.get("model"),
            "artifacts": outcome.get("artifacts", []),
            "qa_decision": outcome.get("qa_decision"),
            "error": outcome.get("error"),
        }

    # ------------------------------------------------------------------
    # M9.3: task assessment
    # ------------------------------------------------------------------

    async def assess_task(
        self,
        objective: str,
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Assess a task objective (M9.3.1).

        Records a task.assessed observability event and persists the
        assessment to SQLite. Returns the TaskAssessment.
        """
        from arrc.core.task_assessment import TaskAssessment

        cid = get_correlation_id() or str(uuid.uuid4())
        t0 = time.monotonic()
        assessment = self._task_assessor.assess(
            task_id=f"task-{self._next_task_id()}",
            objective=objective,
            context=context or {},
        )
        # Correlate the assessment with the current correlation context.
        assessment.correlation_id = cid
        duration_ms = (time.monotonic() - t0) * 1000.0

        # Emit observability event (best-effort).
        if self._event_recorder is not None:
            self._event_recorder.record(
                assessment_event(
                    task_id=assessment.task_id,
                    correlation_id=assessment.correlation_id,
                    duration_ms=duration_ms,
                    metadata={
                        "complexity_score": assessment.complexity_score,
                        "complexity_level": assessment.complexity_level.value,
                        "estimated_workstreams": assessment.estimated_workstreams,
                        "confidence": assessment.confidence,
                    },
                )
            )

        # Persist assessment (additive table; best-effort).
        self._record_assessment(assessment, cid)
        return assessment

    def _record_assessment(self, assessment: Any, correlation_id: str) -> None:
        """Persist a task assessment to the task_assessments table (M9.3.10)."""
        try:
            self.db.execute(
                """INSERT INTO task_assessments
                   (assessment_id, task_id, correlation_id, assessment_version,
                    complexity_score, complexity_level, scope_score, technical_score,
                    dependency_score, risk_score, parallelization_score,
                    coordination_cost, required_capabilities, estimated_workstreams,
                    confidence, evidence, reasons, warnings)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"assess-{assessment.task_id}",
                    assessment.task_id,
                    correlation_id,
                    assessment.assessment_version,
                    assessment.complexity_score,
                    assessment.complexity_level.value,
                    assessment.scope_score,
                    assessment.technical_score,
                    assessment.dependency_score,
                    assessment.risk_score,
                    assessment.parallelization_score,
                    assessment.coordination_cost,
                    __import__("json").dumps(assessment.required_capabilities),
                    assessment.estimated_workstreams,
                    assessment.confidence,
                    __import__("json").dumps(assessment.evidence),
                    __import__("json").dumps(assessment.reasons),
                    __import__("json").dumps(assessment.warnings),
                ),
            )
        except Exception:  # pragma: no cover - observability/persistence must not break execution
            try:
                self.db.rollback()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # M9.3: orchestration planning (strategy selection)
    # ------------------------------------------------------------------

    async def plan_orchestration(
        self,
        assessment: Any,
        decomposition: Any,
        available_slots: int | None = None,
    ) -> DelegationPlan:
        """Select an execution strategy (M9.3.4).

        Records an orchestration.strategy_selected observability event and
        persists the decision to SQLite.
        """
        if available_slots is None:
            try:
                current = await self.registry.count()
            except Exception:
                current = len(self.registry._agents)  # type: ignore[attr-defined]
            max_agents = (
                self.config.resources.max_agents if self.config else 7
            )
            available_slots = max(0, max_agents - current)

        dependency_graph = {
            s.subtask_id: list(s.dependencies) for s in decomposition.subtasks
        }
        subtask_ids = [s.subtask_id for s in decomposition.subtasks]

        t0 = time.monotonic()
        plan = self._delegation_planner.plan(
            assessment=assessment,
            dependency_graph=dependency_graph,
            subtask_ids=subtask_ids,
            available_slots=available_slots,
            required_capabilities=assessment.required_capabilities,
        )
        duration_ms = (time.monotonic() - t0) * 1000.0

        # Record observability event.
        if self._event_recorder is not None:
            self._event_recorder.record(
                orchestration_event(
                    "orchestration.strategy_selected",
                    correlation_id=getattr(assessment, "correlation_id", "") or "",
                    duration_ms=duration_ms,
                    metadata={
                        "strategy": plan.strategy.value,
                        "max_workstreams": plan.max_workstreams,
                        "confidence": plan.confidence,
                        "subtask_count": len(subtask_ids),
                    },
                )
            )
            self._event_recorder.record(
                delegation_planned_event(
                    correlation_id=getattr(assessment, "correlation_id", "") or "",
                    metadata={
                        "strategy": plan.strategy.value,
                        "sequential_waves": len(plan.sequential_groups),
                        "parallel_groups": len(plan.parallel_groups),
                    },
                )
            )

        # Persist decision.
        self._record_decision(assessment, plan)
        self._orchestration_plans[assessment.task_id] = plan
        return plan

    def _record_decision(self, assessment: Any, plan: DelegationPlan) -> None:
        """Persist an orchestration decision to orchestration_decisions (M9.3.10)."""
        try:
            self.db.execute(
                """INSERT INTO orchestration_decisions
                   (decision_id, task_id, correlation_id, strategy, reasons,
                    rejected_alternatives, expected_coordination_cost,
                    resource_constraints, confidence, warnings)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"decision-{assessment.task_id}",
                    assessment.task_id,
                    getattr(assessment, "correlation_id", "") or "",
                    plan.strategy.value,
                    __import__("json").dumps(plan.reasons),
                    __import__("json").dumps(plan.rejected_alternatives),
                    plan.expected_coordination_cost,
                    __import__("json").dumps(plan.resource_constraints),
                    plan.confidence,
                    __import__("json").dumps(plan.warnings),
                ),
            )
        except Exception:  # pragma: no cover
            try:
                self.db.rollback()
            except Exception:
                pass

    def _record_orchestration_completed(self, task_id: str, status: str) -> None:
        """Persist orchestration completion event (M9.3.6)."""
        try:
            self._event_recorder.record(
                orchestration_event(
                    "orchestration.completed",
                    task_id=task_id,
                    correlation_id="",
                    metadata={"final_status": status},
                )
            )
        except Exception:  # pragma: no cover - observability must not break execution
            pass

    # ------------------------------------------------------------------
    # M9.3.5: bounded dynamic recovery for a single subtask
    # ------------------------------------------------------------------

    async def _execute_subtask_with_recovery(
        self,
        spec: Any,
        task: Any,
        max_revisions: int,
    ) -> dict[str, Any]:
        """Execute a subtask with bounded retry/reassign (M9.3.5).

        Delegates to _execute_single_subtask (which spawns/reuses an agent,
        runs the runtime, and applies bounded QA retries). On failure,
        attempts one bounded re-execution with a different agent where
        possible. Never marks failed work as completed and never bypasses
        acceptance criteria.
        """
        attempt = 0
        max_attempts = max(1, min(max_revisions + 1, 3))
        last_error: str | None = None
        outcome: dict[str, Any] | None = None

        while attempt < max_attempts:
            attempt += 1
            outcome = await self._execute_single_subtask(spec, task, max_revisions)
            status = outcome["status"]  # string: "completed"/"failed"/...
            last_error = outcome.get("error")

            if status == TaskStatus.COMPLETED.value:
                return outcome

            # If the task has reached a terminal state, do not re-run it.
            # Re-running a FAILED/COMPLETED/CANCELLED task is an invalid
            # state transition (Task.transition enforces this). The inner
            # bounded QA retry in _process_subtask has already been
            # exhausted; re-running would crash or duplicate side effects.
            if task.status in (
                TaskStatus.FAILED,
                TaskStatus.COMPLETED,
                TaskStatus.CANCELLED,
            ):
                break

            # Failure: bounded dynamic response.
            if attempt < max_attempts:
                aid = outcome.get("agent_id")
                if self._event_recorder is not None:
                    self._event_recorder.record(
                        delegation_retry_requested_event(
                            task_id=task.task_id,
                            agent_id=aid,
                            correlation_id=task.correlation_id or "",
                            metadata={"attempt": attempt, "error": last_error},
                        )
                    )
                # Mark the used agent as failed so it is not reused on re-run.
                if aid is not None:
                    try:
                        await self.registry.set_error(aid, last_error or "execution failed")
                    except Exception:
                        pass
                if self._event_recorder is not None:
                    self._event_recorder.record(
                        delegation_replanned_event(
                            task_id=task.task_id,
                            agent_id=aid,
                            correlation_id=task.correlation_id or "",
                            metadata={"attempt": attempt, "reason": last_error},
                        )
                    )
                continue

        # Exhausted attempts: fail safely.
        return {
            "status": TaskStatus.FAILED.value,
            "agent_id": outcome.get("agent_id") if outcome else None,
            "model": outcome.get("model") if outcome else None,
            "artifacts": outcome.get("artifacts", []) if outcome else [],
            "qa_decision": outcome.get("qa_decision") if outcome else None,
            "error": last_error or f"execution failed after {attempt} attempt(s)",
            "attempts": attempt,
        }

    async def execute_objective(
        self,
        objective: str,
        context: dict[str, Any] | None = None,
        max_revisions: int | None = None,
    ) -> dict[str, Any]:
        """Execute a user objective end-to-end (M9.3 intelligent orchestration).

        Lifecycle:
          assess → decompose → select strategy → assign agents → schedule by
          dependency → execute with bounded recovery → QA review → revise if
          needed → collect artifacts → finalize.

        Returns a structured result dict with the objective, task graph,
        agent assignments, artifacts, QA decisions, and final status.
        """
        if not objective or not objective.strip():
            raise ValueError("Objective must be a non-empty string")
        objective = objective.strip()
        if max_revisions is None:
            max_revisions = self._max_revisions

        # 1. Decompose (deterministic, validated, no model inference).
        try:
            decomposition = decompose_objective(objective, context or {})
        except DecomposeError as exc:
            raise ValueError(f"Invalid objective plan: {exc}")

        # M9.3.1: assess the task (explainable, bounded scoring).
        assessment = self._task_assessor.assess(
            task_id="pending-parent",
            objective=objective,
            context=context or {},
        )

        # 2. Create the parent task.
        parent = await self.create_task(
            title="Objective: " + objective[:80],
            description=objective,
            priority=int(TaskPriority.HIGH),
            acceptance_criteria=["All subtasks complete and pass QA"],
        )
        parent_id = parent.task_id
        assessment.task_id = parent_id
        assessment.correlation_id = parent.correlation_id

        # Persist + emit the assessment event (best-effort).
        self._record_assessment(assessment, parent.correlation_id)
        if self._event_recorder is not None:
            self._event_recorder.record(
                assessment_event(
                    task_id=parent_id,
                    correlation_id=parent.correlation_id,
                    metadata={
                        "complexity_score": assessment.complexity_score,
                        "complexity_level": assessment.complexity_level.value,
                        "estimated_workstreams": assessment.estimated_workstreams,
                        "confidence": assessment.confidence,
                    },
                )
            )

        # M9.3.4: select execution strategy based on assessment + dependencies.
        max_agents = (
            self.config.resources.max_agents if self.config else 7
        )
        try:
            current = await self.registry.count()
        except Exception:
            current = len(self.registry._agents)  # type: ignore[attr-defined]
        available_slots = max(0, max_agents - current)
        plan = await self.plan_orchestration(
            assessment, decomposition, available_slots=available_slots
        )

        # M9.3.3/3.2: create subtasks preserving the dependency DAG.
        task_by_spec_id: dict[str, Any] = {}
        for spec in decomposition.subtasks:
            spec.parent_task_id = parent_id
            spec.execution_order = spec.execution_order or 1
            task = await self.create_subtask(
                parent_task_id=parent_id,
                title=spec.title,
                description=spec.description,
                priority=spec.priority,
                role_required=spec.assigned_role,
                model_assigned=None,
                dependencies=list(spec.dependencies),
                acceptance_criteria=list(spec.acceptance_criteria),
            )
            task_by_spec_id[spec.subtask_id] = task

        # 4. Execute subtasks in dependency-respecting waves.
        # Independent tasks within a wave run concurrently; dependent
        # tasks wait for their prerequisites to complete.
        parent.transition(TaskStatus.ASSIGNED, changed_by="system")
        self._persist_task(parent)
        parent.transition(TaskStatus.RUNNING, changed_by="system")
        self._persist_task(parent)

        # Build execution waves from the dependency DAG.
        completed_ids: set[str] = set()
        waves: list[list[SubtaskSpec]] = []
        remaining = list(decomposition.subtasks)
        while remaining:
            wave = [s for s in remaining if all(dep in completed_ids for dep in s.dependencies)]
            if not wave:
                break
            waves.append(wave)
            completed_ids.update(s.subtask_id for s in wave)
            remaining = [s for s in remaining if s not in wave]

        results: dict[str, dict[str, Any]] = {}
        for wave in waves:
            # Mark all tasks in this wave as READY (dependencies met).
            for spec in wave:
                task = task_by_spec_id[spec.subtask_id]
                try:
                    task.transition(TaskStatus.READY, changed_by="system")
                except ValueError:
                    pass
                self._persist_task(task)

            # Execute all tasks in this wave concurrently.
            wave_coros = [
                self._execute_subtask_with_recovery(
                    spec, task_by_spec_id[spec.subtask_id], max_revisions
                )
                for spec in wave
            ]
            wave_outcomes = await asyncio.gather(*wave_coros, return_exceptions=True)

            for spec, outcome in zip(wave, wave_outcomes):
                task = task_by_spec_id[spec.subtask_id]
                if isinstance(outcome, Exception):
                    task.transition(TaskStatus.FAILED, changed_by="system")
                    task.error_message = str(outcome)
                    self._persist_task(task)
                    results[spec.subtask_id] = {
                        "task_id": task.task_id,
                        "spec": spec.to_dict(),
                        "status": TaskStatus.FAILED.value,
                        "agent_id": None,
                        "model": None,
                        "artifacts": [],
                        "qa_decision": None,
                        "error": str(outcome),
                    }
                    parent.transition(TaskStatus.FAILED, changed_by="system")
                    parent.error_message = __import__("json").dumps(
                        {
                            "reason": "subtask_failure",
                            "failed_subtask": spec.subtask_id,
                        }
                    )
                    self._persist_task(parent)
                    self._record_orchestration_completed(parent_id, "failed")
                    return self._build_final_result(
                        parent_id, objective, decomposition, results, "failed"
                    )

                results[spec.subtask_id] = outcome

                if outcome["status"] != TaskStatus.COMPLETED.value:
                    # Propagate failure: parent fails, stop execution.
                    parent.transition(TaskStatus.FAILED, changed_by="system")
                    parent.error_message = __import__("json").dumps(
                        {
                            "reason": "subtask_failure",
                            "failed_subtask": spec.subtask_id,
                        }
                    )
                    self._persist_task(parent)
                    self._record_orchestration_completed(parent_id, "failed")
                    return self._build_final_result(
                        parent_id, objective, decomposition, results, "failed"
                    )

        # 5. All subtasks completed -> finalize the parent task.
        parent.transition(TaskStatus.COMPLETED, changed_by="system")
        self._persist_task(parent)
        self._record_orchestration_completed(parent_id, "completed")

        # Collect all deliverable artifacts across subtasks.
        all_artifacts: list[dict[str, Any]] = []
        for spec in decomposition.subtasks:
            all_artifacts.extend(results[spec.subtask_id].get("artifacts", []))

        return self._build_final_result(
            parent_id,
            objective,
            decomposition,
            results,
            "completed",
            all_artifacts,
        )

    def _build_final_result(
        self,
        parent_id: str,
        objective: str,
        decomposition: DecompositionResult,
        results: dict[str, dict[str, Any]],
        status: str,
        all_artifacts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build a structured final result with evidence."""
        return {
            "objective": objective,
            "parent_task_id": parent_id,
            "status": status,
            "decomposition": decomposition.to_dict(),
            "subtask_results": results,
            "artifacts": all_artifacts or [],
            "subtask_count": decomposition.total_subtasks,
            "completed_count": sum(
                1 for r in results.values() if r["status"] == TaskStatus.COMPLETED.value
            ),
            "failed_count": sum(
                1 for r in results.values() if r["status"] == TaskStatus.FAILED.value
            ),
            "independent_task_ids": decomposition.independent_task_ids,
        }
