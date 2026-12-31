"""EWIS — Orchestrator Integration Layer.

Provides `EWOrchestratorAdapter` that wraps EWIS capabilities for the
Orchestrator and M-Ma'ed. The Orchestrator retains execution authority;
EWIS provides workspace, ownership, change-set, conflict, integration,
and rollback services.

This is a clean integration layer: it does not modify AgentRuntime or
Orchestrator directly, does not create a second execution engine or task
scheduler, and does not bypass existing execution pathways.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.orchestrator import Orchestrator
from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    SessionID,
    TaskID,
    WorkspaceID,
)
from arrc.mmaed.store import MMStore

from arrc.ewis.change_set import (
    ChangeSet,
    ChangeSetStatus,
    FileChange,
    ChangeType,
)
from arrc.ewis.conflict import (
    ConflictCategory,
    ConflictDetector,
    ConflictRecord,
    ConflictSeverity,
    ConflictStatus,
)
from arrc.ewis.events import EWEventEmitter
from arrc.ewis.integration import (
    IntegrationEngine,
    IntegrationPlan,
    IntegrationStatus,
    IntegrationStrategy,
)
from arrc.ewis.isolation import (
    IsolationStrategy,
    WorkspaceIsolation,
)
from arrc.ewis.ownership import (
    LockType,
    ResourceOwnership,
)
from arrc.ewis.rollback import (
    RollbackManager,
    RollbackStatus,
)
from arrc.ewis.store import EWStore
from arrc.ewis.workspace import (
    Workspace,
    WorkspaceManager,
    WorkspaceStatus,
    WorkspaceType,
)


class EWOrchestratorAdapter:
    """Adapts EWIS workspace and integration capabilities for the
    Orchestrator and M-Ma'ed.

    The Orchestrator can provision workspaces, manage ownership, submit
    change sets, detect conflicts, authorize integration, and manage
    rollback through this adapter.
    """

    def __init__(
        self,
        orchestrator: Orchestrator,
        store: EWStore,
        event_emitter: EWEventEmitter,
        workspace_manager: WorkspaceManager,
        isolation: WorkspaceIsolation,
        ownership: ResourceOwnership,
        mmaed_store: Optional[MMStore] = None,
        resource_governor: Optional[ResourceGovernor] = None,
        permission_service: Optional[Any] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.store = store
        self.event_emitter = event_emitter
        self.workspace_manager = workspace_manager
        self.isolation = isolation
        self.ownership = ownership
        self.mmaed_store = mmaed_store
        self.resource_governor = resource_governor
        self.permission_service = permission_service

        # Per-session state (loaded lazily)
        self._conflict_detectors: dict[str, ConflictDetector] = {}
        self._integration_engines: dict[str, IntegrationEngine] = {}
        self._rollback_managers: dict[str, RollbackManager] = {}

    # ------------------------------------------------------------------
    # Workspace lifecycle
    # ------------------------------------------------------------------

    def provision_workspace(
        self,
        project_id: str,
        session_id: str,
        agent_id: str,
        task_ids: Optional[list[str]] = None,
        workspace_type: str = "agent_isolated",
        base_revision: Optional[str] = None,
        base_commit: Optional[str] = None,
        resource_allocation: Optional[dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
    ) -> Workspace:
        """Provision a new isolated workspace for an agent."""
        ws = self.workspace_manager.provision(
            project_id=ProjectID(project_id),
            session_id=SessionID(session_id),
            agent_id=AgentID(agent_id),
            task_ids=task_ids,
            workspace_type=WorkspaceType(workspace_type),
            base_revision=base_revision,
            base_commit=base_commit,
            resource_allocation=resource_allocation,
        )

        # Persist
        self.store.save_workspace(ws.to_dict())

        # Create isolation boundary
        self.isolation.create_boundary(
            workspace_id=ws.workspace_id,
            agent_id=AgentID(agent_id),
            session_id=SessionID(session_id),
            root_path=ws.filesystem_location,
            strategy=IsolationStrategy.CONTROLLED_DIRECTORY,
        )

        # Emit event
        self.event_emitter.workspace_provisioned(
            session_id=session_id,
            workspace_id=str(ws.workspace_id),
            agent_id=agent_id,
            project_id=project_id,
            correlation_id=correlation_id,
            payload={"workspace_id": str(ws.workspace_id), "location": ws.filesystem_location},
        )

        return ws

    def get_workspace(self, workspace_id: str) -> Optional[Workspace]:
        ws = self.workspace_manager.get_workspace(WorkspaceID(workspace_id))
        if ws is None:
            data = self.store.get_workspace(workspace_id)
            if data is None:
                return None
            ws = Workspace.from_dict(data)
            self.workspace_manager._workspaces[workspace_id] = ws
        return ws

    def list_workspaces(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[Workspace]:
        workspaces = []
        for data in self.store.list_workspaces(
            session_id=session_id, agent_id=agent_id, status=status
        ):
            wid = data["workspace_id"]
            if wid in self.workspace_manager._workspaces:
                workspaces.append(self.workspace_manager._workspaces[wid])
            else:
                ws = Workspace.from_dict(data)
                self.workspace_manager._workspaces[wid] = ws
                workspaces.append(ws)
        return workspaces

    def activate_workspace(
        self,
        workspace_id: str,
        changed_by: str = "agent",
        correlation_id: Optional[str] = None,
    ) -> bool:
        success = self.workspace_manager.activate(WorkspaceID(workspace_id), changed_by)
        if success:
            ws = self.get_workspace(workspace_id)
            self.store.save_workspace(ws.to_dict())
            self.event_emitter.workspace_activated(
                session_id=ws.session_id if ws else None,
                workspace_id=workspace_id,
                agent_id=ws.agent_id if ws else None,
                correlation_id=correlation_id,
                payload={"changed_by": changed_by},
            )
        return success

    # ------------------------------------------------------------------
    # Resource ownership
    # ------------------------------------------------------------------

    def register_resource(
        self,
        resource_id: str,
        project_id: str,
        resource_path: str,
        resource_type: str = "file",
    ) -> None:
        self.ownership.register_resource(
            resource_id=resource_id,
            project_id=project_id,
            resource_path=resource_path,
            resource_type=resource_type,
        )

    def acquire_ownership(
        self,
        resource_id: str,
        agent_id: str,
        task_id: str,
        changed_by: str = "orchestrator",
        workspace_id: Optional[str] = None,
        lease_ttl_seconds: Optional[float] = None,
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Acquire exclusive ownership of a resource."""
        success = self.ownership.acquire_exclusive(
            resource_id=resource_id,
            agent_id=AgentID(agent_id),
            task_id=TaskID(task_id),
            changed_by=changed_by,
            workspace_id=workspace_id,
            lease_ttl_seconds=lease_ttl_seconds,
        )
        if success:
            self.event_emitter.ownership_acquired(
                session_id=None,
                workspace_id=workspace_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"resource_id": resource_id, "changed_by": changed_by},
            )
        return success

    def release_ownership(
        self,
        resource_id: str,
        agent_id: str,
        changed_by: str = "agent",
        correlation_id: Optional[str] = None,
    ) -> bool:
        success = self.ownership.release(
            resource_id=resource_id,
            agent_id=AgentID(agent_id),
            changed_by=changed_by,
        )
        if success:
            self.event_emitter.ownership_released(
                session_id=None,
                agent_id=agent_id,
                task_id=None,
                correlation_id=correlation_id,
                payload={"resource_id": resource_id, "changed_by": changed_by},
            )
        return success

    def transfer_ownership(
        self,
        resource_id: str,
        from_agent: str,
        to_agent: str,
        changed_by: str = "orchestrator",
        correlation_id: Optional[str] = None,
    ) -> bool:
        success = self.ownership.transfer(
            resource_id=resource_id,
            from_agent=AgentID(from_agent),
            to_agent=AgentID(to_agent),
            changed_by=changed_by,
        )
        if success:
            self.event_emitter.ownership_transferred(
                session_id=None,
                agent_id=to_agent,
                task_id=None,
                correlation_id=correlation_id,
                payload={
                    "resource_id": resource_id,
                    "from_agent": from_agent,
                    "to_agent": to_agent,
                    "changed_by": changed_by,
                },
            )
        return success

    def cleanup_expired_leases(self) -> list[str]:
        return self.ownership.cleanup_expired_leases()

    # ------------------------------------------------------------------
    # Change sets
    # ------------------------------------------------------------------

    def create_change_set(
        self,
        project_id: str,
        session_id: str,
        agent_id: str,
        task_id: str,
        workspace_id: str,
        base_revision: Optional[str] = None,
        change_summary: str = "",
        correlation_id: Optional[str] = None,
    ) -> ChangeSet:
        """Create a new change set for an agent's workspace."""
        cs = ChangeSet(
            change_set_id=ChangeSetID.generate(),
            project_id=ProjectID(project_id),
            session_id=SessionID(session_id),
            agent_id=AgentID(agent_id),
            task_id=TaskID(task_id),
            workspace_id=WorkspaceID(workspace_id),
            base_revision=base_revision,
            change_summary=change_summary,
        )

        # Persist
        self.store.save_change_set(cs.to_dict())

        # Emit event
        self.event_emitter.change_set_created(
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            task_id=task_id,
            change_set_id=str(cs.change_set_id),
            correlation_id=correlation_id,
            payload={"change_set_id": str(cs.change_set_id), "task_id": task_id},
        )

        return cs

    def submit_change_set(
        self,
        change_set_id: str,
        file_changes: list[dict[str, Any]],
        changed_by: str = "agent",
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Submit a change set with captured file changes."""
        cs_data = self.store.get_change_set(change_set_id)
        if cs_data is None:
            return False

        cs = ChangeSet.from_dict(cs_data)
        for fc_data in file_changes:
            fc = FileChange(
                change_type=ChangeType(fc_data.get("change_type", "modified")),
                old_path=fc_data.get("old_path"),
                new_path=fc_data.get("new_path", ""),
                old_hash=fc_data.get("old_hash"),
                new_hash=fc_data.get("new_hash"),
                old_size=fc_data.get("old_size"),
                new_size=fc_data.get("new_size"),
                patch=fc_data.get("patch"),
                is_binary=fc_data.get("is_binary", False),
                is_secret=fc_data.get("is_secret", False),
                is_protected=fc_data.get("is_protected", False),
                is_outside_workspace=fc_data.get("is_outside_workspace", False),
            )
            cs.add_file_change(fc)

        cs.validation_state = "submitted"
        cs.updated_at = __import__("datetime").datetime.now().isoformat()
        self.store.save_change_set(cs.to_dict())

        self.event_emitter.change_set_submitted(
            session_id=str(cs.session_id),
            workspace_id=str(cs.workspace_id),
            agent_id=str(cs.agent_id),
            task_id=str(cs.task_id),
            change_set_id=change_set_id,
            correlation_id=correlation_id,
            payload={"change_set_id": change_set_id, "file_count": len(file_changes)},
        )
        return True

    def get_change_set(self, change_set_id: str) -> Optional[ChangeSet]:
        data = self.store.get_change_set(change_set_id)
        if data is None:
            return None
        return ChangeSet.from_dict(data)

    def list_change_sets(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> list[ChangeSet]:
        result = []
        for data in self.store.list_change_sets(
            session_id=session_id, agent_id=agent_id, workspace_id=workspace_id
        ):
            result.append(ChangeSet.from_dict(data))
        return result

    # ------------------------------------------------------------------
    # Conflict detection
    # ------------------------------------------------------------------

    def get_conflict_detector(self, session_id: str) -> ConflictDetector:
        if session_id not in self._conflict_detectors:
            self._conflict_detectors[session_id] = ConflictDetector(SessionID(session_id))
        return self._conflict_detectors[session_id]

    def detect_conflicts(
        self,
        session_id: str,
        change_sets: dict[str, ChangeSet],
        current_revision: Optional[str] = None,
    ) -> list[ConflictRecord]:
        """Run conflict detection on change sets."""
        detector = self.get_conflict_detector(session_id)
        conflicts = detector.detect_all(change_sets, current_revision)

        # Persist and emit events
        for conflict in conflicts:
            self.store.save_conflict(conflict.to_dict())
            self.event_emitter.conflict_detected(
                session_id=session_id,
                agent_id=str(conflict.involved_agents[0]) if conflict.involved_agents else None,
                correlation_id=None,
                payload={
                    "conflict_id": conflict.conflict_id,
                    "category": conflict.conflict_category.value,
                    "severity": conflict.severity.value,
                    "resources": conflict.affected_resources,
                },
            )

        return conflicts

    def get_conflict(self, conflict_id: str) -> Optional[ConflictRecord]:
        detector = None
        for det in self._conflict_detectors.values():
            c = det.get_conflict(conflict_id)
            if c:
                return c
        return None

    # ------------------------------------------------------------------
    # Integration
    # ------------------------------------------------------------------

    def get_integration_engine(self, session_id: str) -> IntegrationEngine:
        if session_id not in self._integration_engines:
            self._integration_engines[session_id] = IntegrationEngine(SessionID(session_id))
        return self._integration_engines[session_id]

    def create_integration_plan(
        self,
        session_id: str,
        change_set_ids: list[str],
        strategy: str = "sequential",
        target_revision: Optional[str] = None,
        authorized_by: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> IntegrationPlan:
        """Create an integration plan."""
        engine = self.get_integration_engine(session_id)
        plan = engine.create_plan(
            change_set_ids=[ChangeSetID(cs) for cs in change_set_ids],
            strategy=IntegrationStrategy(strategy),
            target_revision=target_revision,
            authorized_by=AgentID(authorized_by) if authorized_by else None,
        )

        # Persist
        self.store.save_integration_plan(plan.to_dict())

        # Emit event
        if authorized_by:
            self.event_emitter.integration_authorized(
                session_id=session_id,
                agent_id=authorized_by,
                correlation_id=correlation_id,
                payload={"plan_id": plan.plan_id, "change_set_count": len(change_set_ids)},
            )

        return plan

    def authorize_integration_plan(
        self,
        session_id: str,
        plan_id: str,
        authorized_by: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Authorize an integration plan (Orchestrator action)."""
        engine = self.get_integration_engine(session_id)
        success = engine.authorize_plan(plan_id, AgentID(authorized_by))
        if success:
            plan = engine.get_plan(plan_id)
            if plan:
                self.store.save_integration_plan(plan.to_dict())
                self.event_emitter.integration_authorized(
                    session_id=session_id,
                    agent_id=authorized_by,
                    correlation_id=correlation_id,
                    payload={"plan_id": plan_id},
                )
        return success

    def get_integration_plan(self, plan_id: str) -> Optional[IntegrationPlan]:
        for engine in self._integration_engines.values():
            plan = engine.get_plan(plan_id)
            if plan:
                return plan
        return None

    # ------------------------------------------------------------------
    # Rollback
    # ------------------------------------------------------------------

    def get_rollback_manager(self, session_id: str) -> RollbackManager:
        if session_id not in self._rollback_managers:
            self._rollback_managers[session_id] = RollbackManager(SessionID(session_id))
        return self._rollback_managers[session_id]

    def create_rollback_record(
        self,
        session_id: str,
        integration_plan_id: str,
        original_revision: str,
        applied_change_sets: list[str],
        integration_target: str,
        backup_reference: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> str:
        """Create a rollback record for an integration operation."""
        manager = self.get_rollback_manager(session_id)
        record = manager.create_rollback_record(
            integration_plan_id=integration_plan_id,
            original_revision=original_revision,
            applied_change_sets=[ChangeSetID(cs) for cs in applied_change_sets],
            integration_target=integration_target,
            backup_reference=backup_reference,
        )

        # Persist
        self.store.save_rollback(record.to_dict())

        # Emit event
        self.event_emitter.rollback_started(
            session_id=session_id,
            correlation_id=correlation_id,
            payload={"rollback_id": record.rollback_id, "plan_id": integration_plan_id},
        )

        return record.rollback_id

    def check_rollback_eligibility(
        self,
        session_id: str,
        rollback_id: str,
        current_target_revision: str,
        subsequent_modifications: bool = False,
    ) -> bool:
        manager = self.get_rollback_manager(session_id)
        return manager.check_eligibility(
            rollback_id, current_target_revision, subsequent_modifications
        )

    def complete_rollback(
        self,
        session_id: str,
        rollback_id: str,
        changed_by: str,
        restored_revision: str,
        notes: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> bool:
        manager = self.get_rollback_manager(session_id)
        success = manager.complete_rollback(
            rollback_id, changed_by, restored_revision, notes
        )
        if success:
            record = manager.get_rollback(rollback_id)
            if record:
                self.store.save_rollback(record.to_dict())
                self.event_emitter.rollback_completed(
                    session_id=session_id,
                    agent_id=changed_by,
                    correlation_id=correlation_id,
                    payload={"rollback_id": rollback_id, "restored_revision": restored_revision},
                )
        return success
