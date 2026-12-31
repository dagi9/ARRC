"""Agent reassignment and task continuation for ARRC M9.4.3.

When an agent fails, determines whether its work can continue and safely
reassigns to another qualified existing agent. Preserves parent task
identity, subtask identity, correlation ID, completed artifacts, acceptance
criteria, and execution history.

Never assigns without checking capabilities and permissions. Never exceeds
the seven-agent cap. Prevents two agents from simultaneously continuing the
same work via file-ownership coordination.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.agent_registry import AgentInfo, AgentRegistry, AgentStatus
from arrc.core.delegation_strategy import DelegationPlanner
from arrc.core.failure_classifier import FailureRecord
from arrc.core.logging import logger
from arrc.core.observability import EventRecorder, orchestration_event
from arrc.core.permissions import get_permission_service
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReassignmentDecision(str, Enum):
    """Outcome of a reassignment evaluation."""

    REASSIGN = "reassign"            # reassign to another qualified agent
    CONTINUE_SAME = "continue_same"  # same agent can continue (not failed)
    NO_QUALIFIED_AGENT = "no_qualified_agent"  # no agent available
    RESOURCE_DENIED = "resource_denied"  # ResourceGovernor denies assignment
    UNSAFE_CONCURRENT = "unsafe_concurrent"  # file/work conflicts prevent
    NOT_REQUIRED = "not_required"    # work already complete


@dataclass
class ReassignmentResult:
    """Result of evaluating reassignment for a failed agent's task."""

    decision: ReassignmentDecision
    task_id: str
    subtask_id: Optional[str] = None
    from_agent_id: Optional[str] = None
    to_agent_id: Optional[str] = None
    role: Optional[str] = None
    model: Optional[str] = None
    reason: str = ""
    artifacts_preserved: list[str] = field(default_factory=list)
    execution_history: list[str] = field(default_factory=list)
    correlation_id: str = ""
    parent_task_id: Optional[str] = None
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "from_agent_id": self.from_agent_id,
            "to_agent_id": self.to_agent_id,
            "role": self.role,
            "model": self.model,
            "reason": self.reason,
            "artifacts_preserved": self.artifacts_preserved,
            "execution_history": self.execution_history,
            "correlation_id": self.correlation_id,
            "parent_task_id": self.parent_task_id,
            "created_at": self.created_at,
        }


class ReassignmentManager:
    """Evaluates and performs safe agent reassignment for failed tasks.

    Coordinates with AgentRegistry (agent state/workload), PermissionService
    (tool authorization), ResourceGovernor (admission control), and
    DelegationPlanner (file ownership) to prevent conflicts.
    """

    def __init__(
        self,
        db: Database,
        registry: AgentRegistry,
        planner: DelegationPlanner,
        max_agents: int = 7,
        event_recorder: Optional[EventRecorder] = None,
    ) -> None:
        self.db = db
        self.registry = registry
        self.planner = planner
        self.max_agents = max_agents
        self._permission_service = get_permission_service()
        self._event_recorder = event_recorder or (
            EventRecorder(db) if db is not None else None
        )
        self._counter = 0
        # Guard against concurrent reassignment of the same subtask.
        self._reassigning: set[str] = set()
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def evaluate_reassignment(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str] = None,
        failed_agent_id: str,
        failure: FailureRecord,
        required_capabilities: list[str],
        preferred_role: str = "backend_builder",
        resource_available: bool = True,
    ) -> ReassignmentResult:
        """Decide whether and how to reassign a failed agent's work.

        Preserves parent task identity, subtask identity, correlation ID,
        completed artifacts, acceptance criteria, and execution history.
        """
        required_capabilities = list(required_capabilities or [])
        self._counter += 1

        # Concurrency guard: never reassign the same subtask twice at once.
        guard_key = subtask_id or task_id
        if await self._is_reassigning(guard_key):
            return ReassignmentResult(
                decision=ReassignmentDecision.UNSAFE_CONCURRENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=(
                    f"Reassignment already in progress for {guard_key}; "
                    "concurrent continuation prevented"
                ),
            )
        await self._mark_reassigning(guard_key)
        try:
            return await self._do_evaluate(
                task_id=task_id,
                subtask_id=subtask_id,
                failed_agent_id=failed_agent_id,
                failure=failure,
                required_capabilities=required_capabilities,
                preferred_role=preferred_role,
                resource_available=resource_available,
            )
        finally:
            await self._clear_reassigning(guard_key)

    async def _do_evaluate(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str],
        failed_agent_id: str,
        failure: FailureRecord,
        required_capabilities: list[str],
        preferred_role: str,
        resource_available: bool,
    ) -> ReassignmentResult:
        from arrc.core.assignment import AgentAssigner, NoSuitableAgentError

        guard_key = subtask_id or task_id
        # 1. If work already complete (QA passed), no reassignment needed.
        task_row = self.db.fetchone(
            "SELECT status, parent_task_id, correlation_id, result, "
            "deliverable_refs FROM tasks WHERE task_id=?",
            (task_id,),
        )
        if task_row is None:
            return ReassignmentResult(
                decision=ReassignmentDecision.NO_QUALIFIED_AGENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=f"Task {task_id} not found",
            )
        parent_task_id = task_row["parent_task_id"]
        correlation_id = task_row["correlation_id"] or ""

        if task_row["status"] in ("completed",):
            return ReassignmentResult(
                decision=ReassignmentDecision.NOT_REQUIRED,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason="Task already completed; reassignment not required",
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 2. Gather preserved artifacts and execution history.
        artifact_rows = self.db.fetchall(
            "SELECT artifact_id FROM artifacts WHERE task_id=?",
            (task_id,),
        )
        artifacts_preserved = [r["artifact_id"] for r in artifact_rows]
        exec_history_row = self.db.fetchone(
            "SELECT execution_history FROM agents WHERE agent_id=?",
            (failed_agent_id,),
        )
        execution_history: list[str] = []
        if exec_history_row and exec_history_row["execution_history"]:
            import json

            try:
                execution_history = json.loads(
                    exec_history_row["execution_history"] or "[]"
                )
            except (ValueError, TypeError):
                execution_history = []

        # 3. Failures that are permanent should not trigger reassignment.
        if failure.retryability.value == "permanent":
            return ReassignmentResult(
                decision=ReassignmentDecision.NO_QUALIFIED_AGENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=(
                    f"Permanent failure ({failure.failure_code}); "
                    "reassignment not applicable"
                ),
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 4. Check agent cap before assigning a (potentially) new agent.
        try:
            current_count = await self.registry.count()
        except Exception:
            current_count = len(self.registry._agents)  # type: ignore[attr-defined]
        if current_count >= self.max_agents:
            return ReassignmentResult(
                decision=ReassignmentDecision.RESOURCE_DENIED,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=(
                    f"Agent cap reached ({current_count}/{self.max_agents}); "
                    "cannot assign new agent"
                ),
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 5. Resource governance check.
        if not resource_available:
            return ReassignmentResult(
                decision=ReassignmentDecision.RESOURCE_DENIED,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason="ResourceGovernor denies new agent assignment",
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 6. Find a qualified existing idle agent (reuse before spawn).
        assigner = AgentAssigner(
            registry=self.registry,
            permission_service=self._permission_service,
            model_router=None,
            model_registry=None,
            max_agents=self.max_agents,
        )
        try:
            candidate = await assigner.select_existing_agent(
                required_capabilities=required_capabilities,
                preferred_role=preferred_role,
                exclude_busy=True,
            )
        except NoSuitableAgentError:
            candidate = None

        if candidate is None:
            # No qualified idle agent available. Do not spawn blindly;
            # report no qualified agent so the caller can wait/escalate.
            return ReassignmentResult(
                decision=ReassignmentDecision.NO_QUALIFIED_AGENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=(
                    f"No qualified idle agent for capabilities "
                    f"{required_capabilities} (role={preferred_role})"
                ),
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 7. Verify capabilities and permissions for the candidate.
        if not self._role_satisfies_capabilities(
            candidate.role.value, required_capabilities
        ):
            return ReassignmentResult(
                decision=ReassignmentDecision.NO_QUALIFIED_AGENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                reason=(
                    f"Candidate {candidate.agent_id} lacks required "
                    f"capabilities {required_capabilities}"
                ),
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 8. File-ownership coordination: prevent concurrent writes to the
        #    same files by another subtask/agent.
        conflict_files = self._conflicting_files(subtask_id or task_id)
        if conflict_files:
            return ReassignmentResult(
                decision=ReassignmentDecision.UNSAFE_CONCURRENT,
                task_id=task_id,
                subtask_id=subtask_id,
                from_agent_id=failed_agent_id,
                to_agent_id=candidate.agent_id,
                role=candidate.role.value,
                model=candidate.model,
                reason=(
                    f"File ownership conflict on {conflict_files}; "
                    "serializing conflicting work"
                ),
                artifacts_preserved=artifacts_preserved,
                execution_history=execution_history,
                correlation_id=correlation_id,
                parent_task_id=parent_task_id,
            )

        # 9. Reassignment approved. Record observability event.
        reason = (
            f"Reassigning {guard_key} from {failed_agent_id} to "
            f"{candidate.agent_id} ({candidate.role.value}, model={candidate.model}) "
            f"after {failure.failure_code}"
        )
        self._record_event(
            task_id=task_id,
            subtask_id=subtask_id,
            agent_id=candidate.agent_id,
            correlation_id=correlation_id,
            metadata={
                "from_agent_id": failed_agent_id,
                "to_agent_id": candidate.agent_id,
                "role": candidate.role.value,
                "model": candidate.model,
                "failure_code": failure.failure_code,
                "failure_category": failure.failure_category.value,
                "artifacts_preserved": artifacts_preserved,
            },
        )

        return ReassignmentResult(
            decision=ReassignmentDecision.REASSIGN,
            task_id=task_id,
            subtask_id=subtask_id,
            from_agent_id=failed_agent_id,
            to_agent_id=candidate.agent_id,
            role=candidate.role.value,
            model=candidate.model,
            reason=reason,
            artifacts_preserved=artifacts_preserved,
            execution_history=execution_history,
            correlation_id=correlation_id,
            parent_task_id=parent_task_id,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _role_satisfies_capabilities(
        self, role: str, required_capabilities: list[str]
    ) -> bool:
        """Check whether a role's permissions cover required capabilities."""
        from arrc.core.assignment import _CAPABILITY_TO_TOOL

        required_tools = {
            _CAPABILITY_TO_TOOL.get(c, c) for c in required_capabilities
        }
        for tool in required_tools:
            try:
                if not self._permission_service.is_tool_allowed(role, tool):
                    return False
            except Exception:
                return False
        return True

    def _conflicting_files(self, subtask_id: str) -> list[str]:
        """Return files locked by another subtask/agent."""
        conflicts: list[str] = []
        owners = self.planner.owners()
        for file_path, info in owners.items():
            owner_subtask = info.get("owner_subtask_id")
            if owner_subtask is not None and owner_subtask != subtask_id:
                if info.get("locked"):
                    conflicts.append(file_path)
        return conflicts

    async def _is_reassigning(self, key: str) -> bool:
        async with self._lock:
            return key in self._reassigning

    async def _mark_reassigning(self, key: str) -> None:
        async with self._lock:
            self._reassigning.add(key)

    async def _clear_reassigning(self, key: str) -> None:
        async with self._lock:
            self._reassigning.discard(key)

    def _record_event(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str],
        agent_id: str,
        correlation_id: str,
        metadata: dict[str, Any],
    ) -> None:
        if self._event_recorder is None:
            return
        try:
            self._event_recorder.record(
                orchestration_event(
                    "agent.selection_completed",
                    task_id=task_id,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    metadata=metadata,
                )
            )
        except Exception:  # pragma: no cover - observability must not break
            pass
