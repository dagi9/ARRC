"""M-Ma'ed — Orchestrator Integration Layer.

Provides `MMOrchestratorAdapter` that wraps M-Ma'ed capabilities for the
Orchestrator. The Orchestrator retains execution authority; M-Ma'ed
coordinates, tracks, and reports.

This is a clean integration layer: it does not modify AgentRuntime or
Orchestrator directly, does not create a second execution engine or task
scheduler, and does not bypass existing execution pathways.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.orchestrator import Orchestrator
from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor

from arrc.mmaed.communication import (
    CollectiveMessage,
    MessageAudience,
    MessageCategory,
    CommunicationProtocol,
)
from arrc.mmaed.context import (
    ContextAccessLevel,
    SharedEngineeringContext,
)
from arrc.mmaed.coordination import CoordinationIntelligence
from arrc.mmaed.decision import DecisionRecord, DecisionStatus
from arrc.mmaed.events import MMEventEmitter
from arrc.mmaed.ownership import (
    OwnershipState,
    TaskOwnership,
)
from arrc.mmaed.progress import ContributionRecord, TeamProgressSummary
from arrc.mmaed.recovery import FailureRecovery
from arrc.mmaed.session import (
    CollectiveEngineeringSession,
    SessionMember,
    SessionStatus,
    TaskAssignment,
)
from arrc.mmaed.store import MMStore


class MMOrchestratorAdapter:
    """Adapts M-Ma'ed collective coordination for the Orchestrator.

    The Orchestrator can create sessions, onboard agents, coordinate
    assignments, route messages, review decisions, retrieve progress,
    and receive coordination signals through this adapter.
    """

    def __init__(
        self,
        orchestrator: Orchestrator,
        store: MMStore,
        event_emitter: MMEventEmitter,
        resource_governor: Optional[ResourceGovernor] = None,
        permission_service: Optional[Any] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.store = store
        self.event_emitter = event_emitter
        self.resource_governor = resource_governor
        self.permission_service = permission_service

        # Per-session state (loaded lazily)
        self._sessions: dict[str, CollectiveEngineeringSession] = {}
        self._ownership: dict[str, TaskOwnership] = {}
        self._contexts: dict[str, SharedEngineeringContext] = {}
        self._protocols: dict[str, CommunicationProtocol] = {}
        self._coordination: dict[str, CoordinationIntelligence] = {}
        self._recovery: dict[str, FailureRecovery] = {}

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def create_session(
        self,
        objective_id: str,
        specification_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        project_id: Optional[str] = None,
        team_composition_ref: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> CollectiveEngineeringSession:
        """Create a new collective engineering session."""
        from arrc.engineering.identifiers import ObjectiveID, SessionID

        session_id = SessionID.generate()
        session = CollectiveEngineeringSession(
            session_id=session_id,
            objective_id=ObjectiveID(objective_id),
            specification_id=specification_id,
            workflow_id=workflow_id,
            project_id=project_id,
            team_composition_ref=team_composition_ref,
        )
        self._sessions[str(session_id)] = session

        # Persist
        self.store.save_session(session.to_dict())

        # Emit event
        self.event_emitter.session_created(
            session_id=str(session_id),
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload={"session_id": str(session_id)},
        )

        return session

    def get_session(self, session_id: str) -> Optional[CollectiveEngineeringSession]:
        if session_id in self._sessions:
            return self._sessions[session_id]
        data = self.store.get_session(session_id)
        if data is None:
            return None
        session = CollectiveEngineeringSession.from_dict(data)
        self._sessions[session_id] = session
        return session

    def list_sessions(self) -> list[CollectiveEngineeringSession]:
        sessions = []
        for data in self.store.list_sessions():
            sid = data["session_id"]
            if sid in self._sessions:
                sessions.append(self._sessions[sid])
            else:
                session = CollectiveEngineeringSession.from_dict(data)
                self._sessions[sid] = session
                sessions.append(session)
        return sessions

    def activate_session(
        self,
        session_id: str,
        changed_by: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        session = self.get_session(session_id)
        if session is None or session.is_terminal():
            return False
        session.status = SessionStatus.ACTIVE
        session.updated_at = __import__("datetime").datetime.now().isoformat()
        self.store.save_session(session.to_dict())
        self.event_emitter.session_activated(
            session_id=session_id,
            correlation_id=correlation_id,
            payload={"changed_by": changed_by},
        )
        return True

    def complete_session(
        self,
        session_id: str,
        changed_by: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        session = self.get_session(session_id)
        if session is None or session.is_terminal():
            return False
        session.status = SessionStatus.COMPLETED
        session.updated_at = __import__("datetime").datetime.now().isoformat()
        self.store.save_session(session.to_dict())
        self.event_emitter.session_completed(
            session_id=session_id,
            correlation_id=correlation_id,
            payload={"changed_by": changed_by},
        )
        return True

    # ------------------------------------------------------------------
    # Agent onboarding
    # ------------------------------------------------------------------

    def onboard_agent(
        self,
        session_id: str,
        agent_id: str,
        role_profile: str,
        capabilities: Optional[list[str]] = None,
        changed_by: str = "orchestrator",
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Add an agent to a session (7-agent cap enforced)."""
        session = self.get_session(session_id)
        if session is None or session.is_terminal():
            return False

        # Check 7-agent cap (6 workers + orchestrator)
        active_count = len(session.active_members())
        if active_count >= 6:
            return False

        from arrc.engineering.identifiers import AgentID

        member = SessionMember(
            agent_id=AgentID(agent_id),
            role_profile=role_profile,
            capabilities=capabilities or [],
        )
        session.add_member(member)

        self.store.save_session(session.to_dict())
        self.event_emitter.agent_joined(
            session_id=session_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload={"role_profile": role_profile, "changed_by": changed_by},
        )
        return True

    def offboard_agent(
        self,
        session_id: str,
        agent_id: str,
        changed_by: str = "orchestrator",
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Remove an agent from a session."""
        session = self.get_session(session_id)
        if session is None:
            return False
        session.remove_member(__import__("arrc.engineering.identifiers", fromlist=["AgentID"]).AgentID(agent_id))
        self.store.save_session(session.to_dict())
        self.event_emitter.agent_departed(
            session_id=session_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload={"changed_by": changed_by},
        )
        return True

    # ------------------------------------------------------------------
    # Task ownership
    # ------------------------------------------------------------------

    def get_ownership(self, session_id: str) -> TaskOwnership:
        if session_id not in self._ownership:
            self._ownership[session_id] = TaskOwnership()
        return self._ownership[session_id]

    def assign_task(
        self,
        session_id: str,
        task_id: str,
        workflow_node_id: str,
        agent_id: Optional[str],
        responsibility: str = "",
        changed_by: str = "orchestrator",
        correlation_id: Optional[str] = None,
    ) -> bool:
        """Assign a task to an agent within a session."""
        ownership = self.get_ownership(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        record = ownership.get_record(TaskID(task_id))
        if record is None:
            record = ownership.create_record(
                task_id=TaskID(task_id),
                workflow_node_id=workflow_node_id,
                responsibility=responsibility,
            )

        if agent_id:
            success = ownership.assign(TaskID(task_id), AgentID(agent_id), changed_by)
        else:
            success = True  # record created, unassigned

        if success:
            self.event_emitter.task_assigned(
                session_id=session_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"responsibility": responsibility, "changed_by": changed_by},
            )
        return success

    def accept_assignment(
        self,
        session_id: str,
        task_id: str,
        agent_id: str,
        changed_by: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        ownership = self.get_ownership(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        success = ownership.accept(TaskID(task_id), AgentID(agent_id), changed_by)
        if success:
            self.event_emitter.task_accepted(
                session_id=session_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"changed_by": changed_by},
            )
        return success

    def start_task(
        self,
        session_id: str,
        task_id: str,
        agent_id: str,
        changed_by: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        ownership = self.get_ownership(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        success = ownership.start(TaskID(task_id), AgentID(agent_id), changed_by)
        if success:
            self.event_emitter.task_started(
                session_id=session_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"changed_by": changed_by},
            )
        return success

    def complete_task(
        self,
        session_id: str,
        task_id: str,
        agent_id: str,
        changed_by: str,
        evidence: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> bool:
        ownership = self.get_ownership(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        success = ownership.complete(TaskID(task_id), AgentID(agent_id), changed_by, evidence)
        if success:
            self.event_emitter.task_completed(
                session_id=session_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"evidence": evidence, "changed_by": changed_by},
            )
        return success

    def block_task(
        self,
        session_id: str,
        task_id: str,
        agent_id: Optional[str],
        changed_by: str,
        reason: str,
        correlation_id: Optional[str] = None,
    ) -> bool:
        ownership = self.get_ownership(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        aid = AgentID(agent_id) if agent_id else None
        success = ownership.block(TaskID(task_id), aid, changed_by, reason)
        if success:
            self.event_emitter.task_blocked(
                session_id=session_id,
                agent_id=agent_id,
                task_id=task_id,
                correlation_id=correlation_id,
                payload={"reason": reason, "changed_by": changed_by},
            )
        return success

    # ------------------------------------------------------------------
    # Shared context
    # ------------------------------------------------------------------

    def get_context(self, session_id: str) -> SharedEngineeringContext:
        if session_id not in self._contexts:
            from arrc.engineering.identifiers import SessionID
            self._contexts[session_id] = SharedEngineeringContext(SessionID(session_id))
        return self._contexts[session_id]

    def update_context(
        self,
        session_id: str,
        key: str,
        value: Any,
        access_level: ContextAccessLevel,
        contributing_agent: Optional[str] = None,
        associated_task: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> None:
        context = self.get_context(session_id)
        from arrc.engineering.identifiers import AgentID

        aid = AgentID(contributing_agent) if contributing_agent else None
        context.add_entry(
            key=key,
            value=value,
            access_level=access_level,
            contributing_agent=aid,
            associated_task=associated_task,
        )
        self.event_emitter.context_updated(
            session_id=session_id,
            agent_id=contributing_agent,
            task_id=associated_task,
            correlation_id=correlation_id,
            payload={"key": key, "access_level": access_level.value},
        )

    def get_context_for_agent(
        self,
        session_id: str,
        agent_id: str,
        task_id: Optional[str] = None,
    ) -> dict[str, Any]:
        context = self.get_context(session_id)
        from arrc.engineering.identifiers import AgentID

        entries = context.get_for_agent(AgentID(agent_id), task_id=task_id)
        return {k: {"key": e.key, "value": e.value, "verification_status": e.verification_status} for k, e in entries.items()}

    # ------------------------------------------------------------------
    # Communication
    # ------------------------------------------------------------------

    def get_protocol(self, session_id: str) -> CommunicationProtocol:
        if session_id not in self._protocols:
            from arrc.engineering.identifiers import SessionID
            self._protocols[session_id] = CommunicationProtocol(SessionID(session_id))
        return self._protocols[session_id]

    def send_message(
        self,
        session_id: str,
        sender_agent_id: str,
        recipient_agent_id: Optional[str],
        audience: MessageAudience,
        message_type: MessageCategory,
        content: str,
        associated_task: Optional[str] = None,
        evidence_references: Optional[list[str]] = None,
        priority: int = 5,
        correlation_id: Optional[str] = None,
    ) -> Optional[str]:
        """Send a structured message within a session."""
        protocol = self.get_protocol(session_id)
        from arrc.engineering.identifiers import AgentID

        msg = protocol.submit(
            sender_agent_id=AgentID(sender_agent_id),
            recipient_agent_id=AgentID(recipient_agent_id) if recipient_agent_id else None,
            audience=audience,
            message_type=message_type,
            content=content,
            associated_task=associated_task,
            evidence_references=evidence_references,
            priority=priority,
            correlation_id=correlation_id,
        )
        if msg is None:
            return None

        # Persist
        self.store.save_message(msg.to_dict())

        # Emit event
        self.event_emitter.message_submitted(
            session_id=session_id,
            agent_id=sender_agent_id,
            task_id=associated_task,
            correlation_id=correlation_id,
            payload={"message_id": msg.message_id, "message_type": message_type.value},
        )
        return msg.message_id

    def get_messages_for_agent(
        self,
        session_id: str,
        agent_id: str,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        protocol = self.get_protocol(session_id)
        from arrc.engineering.identifiers import AgentID

        messages = protocol.get_messages_for_agent(AgentID(agent_id), limit=limit)
        return [m.to_dict() for m in messages]

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------

    def propose_decision(
        self,
        session_id: str,
        subject: str,
        proposal: str,
        proposing_agent: str,
        affected_tasks: Optional[list[str]] = None,
        correlation_id: Optional[str] = None,
    ) -> str:
        """Propose a collective technical decision."""
        decision_id = f"dec-{_now().replace(':', '').replace('-', '')}-{proposing_agent[-6:]}"
        decision = DecisionRecord(
            decision_id=decision_id,
            session_id=__import__("arrc.engineering.identifiers", fromlist=["SessionID"]).SessionID(session_id),
            subject=subject,
            proposal=proposal,
            affected_tasks=affected_tasks or [],
        )
        decision.add_contributor(__import__("arrc.engineering.identifiers", fromlist=["AgentID"]).AgentID(proposing_agent))

        # Persist
        self.store.save_decision(decision.to_dict())

        # Emit event
        self.event_emitter.decision_proposed(
            session_id=session_id,
            agent_id=proposing_agent,
            correlation_id=correlation_id,
            payload={"decision_id": decision_id, "subject": subject},
        )
        return decision_id

    def get_decision(self, session_id: str, decision_id: str) -> Optional[dict[str, Any]]:
        decisions = self.store.get_decisions(session_id)
        for d in decisions:
            if d["decision_id"] == decision_id:
                return d
        return None

    # ------------------------------------------------------------------
    # Progress
    # ------------------------------------------------------------------

    def compute_progress(self, session_id: str) -> TeamProgressSummary:
        """Compute team progress from actual task and execution state."""
        ownership = self.get_ownership(session_id)
        records = ownership.list_records()

        summary = TeamProgressSummary(
            session_id=__import__("arrc.engineering.identifiers", fromlist=["SessionID"]).SessionID(session_id),
        )
        summary.total_tasks = len(records)
        for r in records:
            if r.state == OwnershipState.ASSIGNED:
                summary.assigned_tasks += 1
            elif r.state == OwnershipState.ACCEPTED:
                summary.accepted_tasks += 1
            elif r.state == OwnershipState.IN_PROGRESS:
                summary.active_tasks += 1
            elif r.state == OwnershipState.BLOCKED:
                summary.blocked_tasks += 1
            elif r.state == OwnershipState.COMPLETED:
                summary.completed_tasks += 1
            elif r.state == OwnershipState.FAILED:
                summary.failed_tasks += 1
            elif r.state == OwnershipState.AWAITING_REVIEW:
                summary.pending_review += 1

        return summary

    # ------------------------------------------------------------------
    # Coordination intelligence
    # ------------------------------------------------------------------

    def get_coordination(self, session_id: str) -> CoordinationIntelligence:
        if session_id not in self._coordination:
            from arrc.engineering.identifiers import SessionID
            self._coordination[session_id] = CoordinationIntelligence(SessionID(session_id))
        return self._coordination[session_id]

    def analyze_coordination(
        self,
        session_id: str,
    ) -> list[dict[str, Any]]:
        """Run coordination analysis and return signals."""
        coordination = self.get_coordination(session_id)
        ownership = self.get_ownership(session_id)
        records = {str(r.task_id): r.to_dict() for r in ownership.list_records()}

        context = self.get_context(session_id)
        context_entries = {
            k: {"key": e.key, "verification_status": e.verification_status}
            for k, e in context._entries.items()
        }

        signals = coordination.analyze_all(records, context_entries)
        return [
            {
                "signal_id": s.signal_id,
                "signal_type": s.signal_type,
                "target_agent": str(s.target_agent) if s.target_agent else None,
                "target_task": str(s.target_task) if s.target_task else None,
                "description": s.description,
                "rationale": s.rationale,
                "priority": s.priority,
                "requires_orchestrator_action": s.requires_orchestrator_action,
            }
            for s in signals
        ]

    # ------------------------------------------------------------------
    # Recovery
    # ------------------------------------------------------------------

    def get_recovery(self, session_id: str) -> FailureRecovery:
        if session_id not in self._recovery:
            from arrc.engineering.identifiers import SessionID
            self._recovery[session_id] = FailureRecovery(SessionID(session_id))
        return self._recovery[session_id]

    def record_agent_failure(
        self,
        session_id: str,
        failed_agent_id: str,
        failed_tasks: list[str],
        error: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> str:
        """Record an agent failure within a session."""
        recovery = self.get_recovery(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        failure_id = recovery.record_agent_failure(
            agent_id=AgentID(failed_agent_id),
            failed_tasks=[TaskID(t) for t in failed_tasks],
            error=error,
        )

        self.event_emitter.recovery_handoff_created(
            session_id=session_id,
            agent_id=failed_agent_id,
            correlation_id=correlation_id,
            payload={"failure_id": failure_id, "error": error},
        )
        return failure_id

    def create_handoff(
        self,
        session_id: str,
        failed_agent_id: str,
        replacement_agent_id: str,
        tasks_to_transfer: list[str],
        context_keys: Optional[list[str]] = None,
        verified_findings: Optional[list[str]] = None,
        unverified_findings: Optional[list[str]] = None,
        correlation_id: Optional[str] = None,
    ) -> str:
        """Create a recovery handoff from a failed agent to a replacement."""
        recovery = self.get_recovery(session_id)
        from arrc.engineering.identifiers import AgentID, TaskID

        handoff = recovery.create_handoff(
            failed_agent_id=AgentID(failed_agent_id),
            replacement_agent_id=AgentID(replacement_agent_id),
            tasks_to_transfer=[TaskID(t) for t in tasks_to_transfer],
            context_keys=context_keys,
            verified_findings=verified_findings,
            unverified_findings=unverified_findings,
        )

        self.store.save_handoff(handoff.to_dict())

        self.event_emitter.recovery_handoff_created(
            session_id=session_id,
            agent_id=failed_agent_id,
            task_id=tasks_to_transfer[0] if tasks_to_transfer else None,
            correlation_id=correlation_id,
            payload={
                "handoff_id": handoff.handoff_id,
                "replacement_agent_id": replacement_agent_id,
            },
        )
        return handoff.handoff_id
