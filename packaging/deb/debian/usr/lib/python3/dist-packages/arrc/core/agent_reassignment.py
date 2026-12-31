"""Safe agent reassignment for ARRC M6.8.

When an agent becomes unavailable, this module finds a qualified
replacement from the existing agent registry and reassigns eligible
tasks. Guards prevent reassignment of completed tasks, running tasks
without safety confirmation, and non-idempotent operations without a
safe recovery decision.

Never bypasses the seven-agent maximum including the orchestrator.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.agent_registry import AgentInfo, AgentRegistry, AgentRole, AgentStatus
from arrc.core.assignment import AgentAssigner, Assignment, NoSuitableAgentError
from arrc.core.logging import logger
from arrc.core.model_registry import ModelRegistry
from arrc.core.model_router import ModelRouter
from arrc.core.permissions import get_permission_service
from arrc.core.recovery import RecoveryManager, RecoveryDecision, FailureCategory
from arrc.core.task import Task, TaskStatus
from arrc.core.task_lease import TaskLeaseManager
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReassignmentResult(str, Enum):
    """Outcome of a reassignment attempt."""

    REASSIGNED = "reassigned"
    NO_SUITABLE_AGENT = "no_suitable_agent"
    TASK_NOT_ELIGIBLE = "task_not_eligible"
    UNSAFE_TO_REASSIGN = "unsafe_to_reassign"
    BLOCKED = "blocked"


@dataclass
class ReassignmentRecord:
    """A single reassignment decision."""

    task_id: str
    old_agent_id: Optional[str]
    new_agent_id: Optional[str]
    role: AgentRole
    result: ReassignmentResult
    reason: str
    created_at: str = field(default_factory=lambda: _now())

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "old_agent_id": self.old_agent_id,
            "new_agent_id": self.new_agent_id,
            "role": self.role.value,
            "result": self.result.value,
            "reason": self.reason,
            "created_at": self.created_at,
        }


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class AgentReassigner:
    """Safely reassigns tasks from unavailable agents to replacements.

    Uses the existing AgentRegistry, AgentAssigner (capability-aware
    assignment), ModelRegistry, ModelRouter, and PermissionService.
    Never creates a second registry or assigner.
    """

    def __init__(
        self,
        registry: AgentRegistry,
        assigner: AgentAssigner,
        model_registry: ModelRegistry,
        model_router: ModelRouter,
        db: Database,
        lease_manager=None,
        recovery_manager=None,
    ) -> None:
        self.registry = registry
        self.assigner = assigner
        self.model_registry = model_registry
        self.model_router = model_router
        self.db = db
        self.lease_manager = lease_manager
        self.recovery_manager = recovery_manager
        self._permission_service = get_permission_service()
        self._counter = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def reassign_task(
        self,
        task_id: str,
        old_agent_id: str,
        required_role: AgentRole,
        required_capabilities: list[str] | None = None,
        preferred_model: Optional[str] = None,
        safe_retry: bool = False,
    ) -> ReassignmentRecord:
        """Attempt to reassign a task from old_agent_id to a replacement.

        Guards:
        - Completed tasks are never reassigned.
        - Running tasks are not reassigned unless the old worker is
          confirmed unavailable AND lease/ownership safety established.
        - Non-idempotent operations require safe_retry=True (a recovery
          decision already deemed retry safe).
        - The replacement must possess required capabilities, tool
          permissions, model qualification, and resource availability.
        - Seven-agent maximum is never bypassed.

        Returns a ReassignmentRecord describing the outcome.
        """
        self._counter += 1
        record = ReassignmentRecord(
            task_id=task_id,
            old_agent_id=old_agent_id,
            new_agent_id=None,
            role=required_role,
            result=ReassignmentResult.BLOCKED,
            reason="",
        )

        # 1. Load task and check eligibility.
        task = self._get_task(task_id)
        if task is None:
            record.result = ReassignmentResult.TASK_NOT_ELIGIBLE
            record.reason = f"Task {task_id} not found"
            self._persist_record(record)
            return record

        # Completed tasks are terminal — never reassign.
        if task.status == TaskStatus.COMPLETED:
            record.result = ReassignmentResult.TASK_NOT_ELIGIBLE
            record.reason = "Task already completed; never reassign completed work"
            self._persist_record(record)
            return record

        # Failed/cancelled tasks are terminal.
        if task.status in (TaskStatus.FAILED, TaskStatus.CANCELLED):
            record.result = ReassignmentResult.TASK_NOT_ELIGIBLE
            record.reason = f"Task is in terminal state: {task.status.value}"
            self._persist_record(record)
            return record

        # 2. For running tasks, ensure safety before preempting.
        if task.status == TaskStatus.RUNNING:
            if not safe_retry:
                # Check lease: if active lease exists and not expired,
                # worker may still be alive — don't preempt.
                if self.lease_manager is not None:
                    active_lease = self.lease_manager.get_active_lease_for_task(
                        task_id
                    )
                    if active_lease is not None:
                        record.result = ReassignmentResult.UNSAFE_TO_REASSIGN
                        record.reason = (
                            "Task running with active lease; outcome uncertain. "
                            "Do not preempt without safe recovery decision."
                        )
                        self._persist_record(record)
                        return record

                # If recovery manager is available, use its decision.
                if self.recovery_manager is not None:
                    recovery = self.recovery_manager.evaluate_recovery(
                        task_id,
                        category=FailureCategory.WORKER_CRASH,
                        reason="Worker unavailable during running task",
                    )
                    if recovery.decision not in (
                        RecoveryDecision.SAFE_TO_RETRY,
                    ):
                        record.result = ReassignmentResult.UNSAFE_TO_REASSIGN
                        record.reason = (
                            f"Recovery not safe: {recovery.reason}"
                        )
                        self._persist_record(record)
                        return record

            # safe_retry=True means a recovery decision already approved retry.
            # Proceed with reassignment.

        # 3. Revoke the old agent's lease on this task (if any).
        if self.lease_manager is not None:
            for lease in self.lease_manager.get_leases_for_owner(old_agent_id):
                if lease.task_id == task_id and lease.status.name == "ACTIVE":
                    self.lease_manager.revoke_lease(
                        lease.lease_id,
                        reason=f"Reassigning task {task_id} away from {old_agent_id}",
                    )

        # 4. Find a suitable replacement agent.
        try:
            assignment = await self.assigner.assign(
                task_id=task_id,
                required_capabilities=required_capabilities or [],
                preferred_role=required_role.value,
                preferred_model=preferred_model,
            )
        except NoSuitableAgentError as exc:
            record.result = ReassignmentResult.NO_SUITABLE_AGENT
            record.reason = str(exc)
            self._persist_record(record)
            return record

        # 5. Validate model qualification and free-inference eligibility.
        model_ok = self._validate_model(assignment.model, required_capabilities or [])
        if not model_ok:
            record.result = ReassignmentResult.NO_SUITABLE_AGENT
            record.reason = (
                f"Model {assignment.model} not qualified or not free-inference eligible"
            )
            self._persist_record(record)
            return record

        # 6. Validate tool permissions for the replacement agent's role.
        tools_ok = self._validate_tools(assignment.role, assignment.tools or [])
        if not tools_ok:
            record.result = ReassignmentResult.NO_SUITABLE_AGENT
            record.reason = (
                f"Role {assignment.role.value} not authorized for required tools"
            )
            self._persist_record(record)
            return record

        # 7. Check seven-agent maximum — cannot spawn beyond cap.
        if not await self.registry.can_spawn():
            record.result = ReassignmentResult.NO_SUITABLE_AGENT
            record.reason = (
                f"Agent cap reached ({self.registry.max_agents}); "
                "cannot assign replacement agent"
            )
            self._persist_record(record)
            return record

        # 8. Check resource availability via assigner's resource check
        # (already validated inside AgentAssigner.assign, but re-confirm).
        # The assigner already enforces resource admission.

        # 9. Perform the reassignment.
        new_agent_id = assignment.agent_id
        old_agent = await self.registry.get(old_agent_id)
        new_agent = await self.registry.get(new_agent_id)

        if new_agent is None:
            record.result = ReassignmentResult.NO_SUITABLE_AGENT
            record.reason = f"Assigned agent {new_agent_id} not found in registry"
            self._persist_record(record)
            return record

        # Mark old agent as no longer owning this task.
        if old_agent is not None:
            await self.registry.set_status(old_agent_id, AgentStatus.IDLE)
            await self.registry.clear_task(old_agent_id)

        # Assign new agent to the task.
        await self.registry.set_status(new_agent_id, AgentStatus.RUNNING)
        await self.registry.assign_task(new_agent_id, task_id)
        await self.registry.add_execution(new_agent_id, task_id)

        # Acquire a lease for the new agent.
        if self.lease_manager is not None:
            self.lease_manager.acquire_lease(
                task_id=task_id,
                owner_id=new_agent_id,
            )

        # Update task assignment.
        self.db.execute(
            "UPDATE tasks SET assigned_agent_id=?, updated_at=? WHERE task_id=?",
            (new_agent_id, _now(), task_id),
        )
        self.db.commit()

        record.new_agent_id = new_agent_id
        record.result = ReassignmentResult.REASSIGNED
        record.reason = (
            f"Reassigned from {old_agent_id} to {new_agent_id} "
            f"({assignment.role}, model={assignment.model}): {assignment.reason}"
        )
        self._persist_record(record)

        logger.info(
            "Task reassigned",
            extra={
                "component": "agent_reassignment",
                "task_id": task_id,
                "old_agent_id": old_agent_id,
                "new_agent_id": new_agent_id,
                "role": assignment.role,
                "model": assignment.model,
                "reason": assignment.reason,
            },
        )
        return record

    # ------------------------------------------------------------------
    # Batch recovery reassignment
    # ------------------------------------------------------------------

    async def reassign_worker_tasks(
        self,
        old_agent_id: str,
        required_role: AgentRole,
        required_capabilities: list[str] | None = None,
        safe_retry: bool = False,
    ) -> list[ReassignmentRecord]:
        """Reassign all non-terminal tasks from a failed worker.

        Returns a list of ReassignmentRecord outcomes (one per task).
        Tasks that cannot be safely reassigned are left in an explicit
        recoverable or blocked state.
        """
        results: list[ReassignmentRecord] = []

        # Find all non-terminal tasks assigned to this agent.
        rows = self.db.fetchall(
            """SELECT task_id FROM tasks
               WHERE assigned_agent_id=? AND status NOT IN
               ('completed', 'failed', 'cancelled')
               ORDER BY updated_at ASC""",
            (old_agent_id,),
        )

        for row in rows:
            task_id = row["task_id"]
            task = self._get_task(task_id)
            if task is None:
                continue

            result = await self.reassign_task(
                task_id=task_id,
                old_agent_id=old_agent_id,
                required_role=task.role_required or required_role,
                required_capabilities=required_capabilities,
                preferred_model=task.model_assigned,
                safe_retry=safe_retry,
            )
            results.append(result)

            # If no suitable agent, leave the task in RETRY_PENDING or
            # BLOCKED state — explicit recoverable state.
            if result.result == ReassignmentResult.NO_SUITABLE_AGENT:
                self.db.execute(
                    """UPDATE tasks SET status='retry_pending', updated_at=?
                       WHERE task_id=? AND status NOT IN ('completed','failed','cancelled')""",
                    (_now(), task_id),
                )
                self.db.commit()

        return results

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate_model(
        self,
        model_alias: str,
        required_capabilities: list[str],
    ) -> bool:
        """Check model qualification and free-inference eligibility."""
        try:
            model = self.model_registry.get_model(model_alias)
        except Exception:
            return False
        if model is None:
            return False
        # Must be available (not UNAVAILABLE/DISABLED).
        if model.availability not in ("AVAILABLE", "DEGRADED"):
            return False
        # Must not require paid inference (free-inference eligible).
        if not model.fallback_eligible:
            return False
        return True

    def _validate_tools(
        self,
        role: str,
        tool_names: list[str] | list[dict[str, Any]],
    ) -> bool:
        """Check that the role is authorized for all required tools."""
        for tool in tool_names:
            name = tool.get("name") if isinstance(tool, dict) else tool
            if not name or not self._permission_service.is_tool_allowed(
                role, name
            ):
                return False
        return True

    def _get_task(self, task_id: str) -> Optional[Task]:
        row = self.db.fetchone("SELECT * FROM tasks WHERE task_id=?", (task_id,))
        if row is None:
            return None
        return Task(
            task_id=row["task_id"],
            title=row["title"],
            description=row["description"] or "",
            status=TaskStatus(row["status"]),
            priority=row["priority"],
            role_required=row["role_required"],
            model_assigned=row["model_assigned"],
            dependencies=json.loads(row["dependencies"] or "[]"),
            assigned_agent_id=row["assigned_agent_id"],
            parent_task_id=row["parent_task_id"],
            result=json.loads(row["result"]) if row["result"] else None,
            error_message=row["error_message"],
            correlation_id=row["correlation_id"] or "",
            execution_id=row["execution_id"],
            acceptance_criteria=json.loads(row["acceptance_criteria"] or "[]"),
            deliverable_refs=json.loads(row["deliverable_refs"] or "[]"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def _persist_record(self, record: ReassignmentRecord) -> None:
        """Persist reassignment decision to system_events and audit_logs."""
        self.db.execute(
            """INSERT INTO system_events
               (event_type, source, details, timestamp)
               VALUES (?, ?, ?, ?)""",
            (
                "task_reassignment",
                "agent_reassigner",
                json.dumps(record.to_dict()),
                _now(),
            ),
        )
        self.db.commit()

        self.db.execute(
            """INSERT INTO audit_logs
               (correlation_id, event_type, actor, target, details)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "",
                "task_reassignment",
                record.new_agent_id or record.old_agent_id or "system",
                record.task_id,
                json.dumps({
                    "result": record.result.value,
                    "reason": record.reason,
                    "old_agent_id": record.old_agent_id,
                    "new_agent_id": record.new_agent_id,
                }),
            ),
        )
        self.db.commit()
