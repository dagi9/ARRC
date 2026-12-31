"""Agent Configuration System — Agent Lifecycle Management.

Manages agent configuration lifecycle states and coordinates with AgentRuntime
for instantiation. ACS does NOT spawn agents itself - it produces
configuration snapshots that the Orchestrator/AgentRuntime use.

ACS lifecycle states:
- proposed: configuration created but not validated
- validating: configuration being validated
- validated: configuration passed validation
- snapshotted: immutable snapshot created for execution
- active: currently assigned to a running agent
- retired: no longer used for new agents
- rejected: failed validation, not usable
- deprecated: retained but not for new assignments
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


class ConfigurationLifecycle(str, Enum):
    """Lifecycle states for an agent configuration."""

    PROPOSED = "proposed"
    VALIDATED = "validated"
    SNAPSHOTTED = "snapshotted"
    ACTIVE = "active"
    RETIRED = "retired"
    REJECTED = "rejected"
    DEPRECATED = "deprecated"

    def is_terminal(self) -> bool:
        return self in (
            ConfigurationLifecycle.RETIRED,
            ConfigurationLifecycle.REJECTED,
            ConfigurationLifecycle.DEPRECATED,
        )


class AgentLifecycleState(str, Enum):
    """Lifecycle states for an agent instance."""

    CREATED = "created"          # configuration snapshot created
    SPAWNED = "spawned"          # agent process started
    ASSIGNED = "assigned"        # assigned to a task
    RUNNING = "running"          # actively executing
    IDLE = "idle"                # idle, available for work
    COMPLETED = "completed"      # finished successfully
    FAILED = "failed"            # execution failed
    STOPPED = "stopped"          # stopped by user/system
    CANCELLED = "cancelled"      # cancelled before completion
    ARCHIVED = "archived"        # archived for record-keeping

    def is_terminal(self) -> bool:
        return self in (
            AgentLifecycleState.COMPLETED,
            AgentLifecycleState.FAILED,
            AgentLifecycleState.STOPPED,
            AgentLifecycleState.CANCELLED,
            AgentLifecycleState.ARCHIVED,
        )

    def is_active(self) -> bool:
        return self in (
            AgentLifecycleState.SPAWNED,
            AgentLifecycleState.ASSIGNED,
            AgentLifecycleState.RUNNING,
            AgentLifecycleState.IDLE,
        )


@dataclass
class AgentLifecycleRecord:
    """Records the lifecycle of an agent instance."""

    agent_id: str
    configuration_id: str
    snapshot_id: str
    state: AgentLifecycleState = AgentLifecycleState.CREATED
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    task_id: Optional[str] = None
    orchestrator_id: Optional[str] = None
    error_message: Optional[str] = None
    exit_code: Optional[int] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "configuration_id": self.configuration_id,
            "snapshot_id": self.snapshot_id,
            "state": self.state.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "task_id": self.task_id,
            "orchestrator_id": self.orchestrator_id,
            "error_message": self.error_message,
            "exit_code": self.exit_code,
            "metadata": self.metadata,
        }

    def is_active(self) -> bool:
        return self.state.is_active()

    def is_terminal(self) -> bool:
        return self.state.is_terminal()


@dataclass
class LifecycleTransition:
    """Records a single lifecycle state transition."""

    transition_id: str
    agent_id: str
    from_state: Optional[AgentLifecycleState]
    to_state: AgentLifecycleState
    changed_by: str
    reason: Optional[str] = None
    timestamp: str = field(default_factory=_now)


class AgentLifecycleManager:
    """Manages agent lifecycle states and transitions.

    ACS coordinates agent configuration lifecycle but does not spawn agents
    directly. The AgentRuntime is responsible for actual agent instantiation
    and execution. ACS provides the configuration snapshots and lifecycle
    tracking.
    """

    # Valid lifecycle transitions
    VALID_TRANSITIONS: dict[AgentLifecycleState, set[AgentLifecycleState]] = {
        AgentLifecycleState.CREATED: {
            AgentLifecycleState.SPAWNED,
            AgentLifecycleState.CANCELLED,
        },
        AgentLifecycleState.SPAWNED: {
            AgentLifecycleState.ASSIGNED,
            AgentLifecycleState.RUNNING,
            AgentLifecycleState.FAILED,
            AgentLifecycleState.CANCELLED,
        },
        AgentLifecycleState.ASSIGNED: {
            AgentLifecycleState.RUNNING,
            AgentLifecycleState.CANCELLED,
        },
        AgentLifecycleState.RUNNING: {
            AgentLifecycleState.COMPLETED,
            AgentLifecycleState.FAILED,
            AgentLifecycleState.IDLE,
            AgentLifecycleState.CANCELLED,
        },
        AgentLifecycleState.IDLE: {
            AgentLifecycleState.ASSIGNED,
            AgentLifecycleState.STOPPED,
            AgentLifecycleState.CANCELLED,
        },
        AgentLifecycleState.COMPLETED: set(),  # terminal
        AgentLifecycleState.FAILED: set(),  # terminal
        AgentLifecycleState.STOPPED: set(),  # terminal
        AgentLifecycleState.CANCELLED: set(),  # terminal
        AgentLifecycleState.ARCHIVED: set(),  # terminal
    }

    def __init__(self) -> None:
        self._records: dict[str, AgentLifecycleRecord] = {}
        self._transitions: list[LifecycleTransition] = []

    def create_record(
        self,
        agent_id: str,
        configuration_id: str,
        snapshot_id: str,
        orchestrator_id: Optional[str] = None,
    ) -> AgentLifecycleRecord:
        """Create a new lifecycle record for an agent."""
        record = AgentLifecycleRecord(
            agent_id=agent_id,
            configuration_id=configuration_id,
            snapshot_id=snapshot_id,
            orchestrator_id=orchestrator_id,
        )
        self._records[agent_id] = record
        return record

    def get_record(self, agent_id: str) -> Optional[AgentLifecycleRecord]:
        return self._records.get(agent_id)

    def transition(
        self,
        agent_id: str,
        new_state: AgentLifecycleState,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Transition an agent to a new lifecycle state."""
        record = self._records.get(agent_id)
        if record is None:
            return False

        current_state = record.state
        if new_state not in self.VALID_TRANSITIONS.get(current_state, set()):
            return False  # Invalid transition

        record.state = new_state
        record.updated_at = _now()

        if new_state == AgentLifecycleState.SPAWNED:
            record.started_at = _now()
        if new_state in (
            AgentLifecycleState.COMPLETED,
            AgentLifecycleState.FAILED,
            AgentLifecycleState.STOPPED,
            AgentLifecycleState.CANCELLED,
        ):
            record.finished_at = _now()

        # Record the transition
        transition = LifecycleTransition(
            transition_id=_new_id("transition"),
            agent_id=agent_id,
            from_state=current_state,
            to_state=new_state,
            changed_by=changed_by,
            reason=reason,
        )
        self._transitions.append(transition)

        return True

    def is_active(self, agent_id: str) -> bool:
        """Check if an agent is in an active state."""
        record = self._records.get(agent_id)
        if record is None:
            return False
        return record.state.is_active()

    def is_terminal(self, agent_id: str) -> bool:
        """Check if an agent is in a terminal state."""
        record = self._records.get(agent_id)
        if record is None:
            return False
        return record.state.is_terminal()

    def list_records(self) -> list[AgentLifecycleRecord]:
        return list(self._records.values())

    def get_transitions(self, agent_id: Optional[str] = None) -> list[LifecycleTransition]:
        """Get lifecycle transitions, optionally filtered by agent."""
        if agent_id is None:
            return list(self._transitions)
        return [t for t in self._transitions if t.agent_id == agent_id]


# Global lifecycle manager instance
lifecycle_manager = AgentLifecycleManager()