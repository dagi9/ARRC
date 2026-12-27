"""Agent registry with hard concurrency cap.

The registry tracks all agent instances and enforces the global
7-agent limit (including the orchestrator). Each agent has a unique
ID, role, model assignment, lifecycle state, isolated task context,
resource allocation, permission boundaries, and execution history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"


class AgentRole(str, Enum):
    ORCHESTRATOR = "orchestrator"
    PLANNER = "planner"
    RESEARCHER = "researcher"
    FRONTEND_BUILDER = "frontend_builder"
    BACKEND_BUILDER = "backend_builder"
    SPECIALIZED_BUILDER = "specialized_builder"
    QA_REVIEWER = "qa_reviewer"
    AUDITOR = "auditor"
    INNOVATION_ANALYST = "innovation_analyst"


@dataclass
class AgentInfo:
    """Describes a single agent instance."""

    agent_id: str
    role: AgentRole
    model: str
    status: AgentStatus = AgentStatus.IDLE
    task_id: str | None = None
    created_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    error_message: str | None = None
    resource_allocation: dict[str, Any] = field(default_factory=dict)
    permission_boundary: dict[str, Any] = field(default_factory=dict)
    execution_history: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "role": self.role.value,
            "model": self.model,
            "status": self.status.value,
            "task_id": self.task_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "error_message": self.error_message,
            "resource_allocation": self.resource_allocation,
            "permission_boundary": self.permission_boundary,
            "execution_history": self.execution_history,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentInfo":
        return cls(
            agent_id=data["agent_id"],
            role=AgentRole(data["role"]),
            model=data["model"],
            status=AgentStatus(data.get("status", "idle")),
            task_id=data.get("task_id"),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
            exit_code=data.get("exit_code"),
            error_message=data.get("error_message"),
            resource_allocation=data.get("resource_allocation", {}),
            permission_boundary=data.get("permission_boundary", {}),
            execution_history=data.get("execution_history", []),
        )


class AgentRegistry:
    """Thread-safe agent registry with hard concurrency cap."""

    def __init__(self, max_agents: int = 7) -> None:
        self.max_agents = max_agents
        self._agents: dict[str, AgentInfo] = {}
        self._role_counts: dict[str, int] = {}
        self._lock = __import__("asyncio").Lock()

    async def count(self) -> int:
        return len(self._agents)

    async def can_spawn(self) -> bool:
        return len(self._agents) < self.max_agents

    async def spawn(
        self,
        agent_id: str,
        role: AgentRole,
        model: str,
        resource_allocation: dict[str, Any] | None = None,
        permission_boundary: dict[str, Any] | None = None,
    ) -> AgentInfo:
        """Spawn a new agent. Raises if at capacity or duplicate ID."""
        async with self._lock:
            if agent_id in self._agents:
                raise ValueError(f"Agent {agent_id} already exists")
            if len(self._agents) >= self.max_agents:
                raise RuntimeError(
                    f"Agent cap reached: {len(self._agents)}/{self.max_agents}"
                )
            agent = AgentInfo(
                agent_id=agent_id,
                role=role,
                model=model,
                status=AgentStatus.IDLE,
                resource_allocation=resource_allocation or {},
                permission_boundary=permission_boundary or {},
            )
            self._agents[agent_id] = agent
            self._role_counts[role.value] = self._role_counts.get(role.value, 0) + 1
            return agent

    async def get(self, agent_id: str) -> AgentInfo | None:
        return self._agents.get(agent_id)

    async def list_agents(self) -> list[AgentInfo]:
        return list(self._agents.values())

    async def list_by_role(self, role: AgentRole) -> list[AgentInfo]:
        return [a for a in self._agents.values() if a.role == role]

    async def set_status(self, agent_id: str, status: AgentStatus) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent.status = status
            agent.updated_at = _now()
            if status == AgentStatus.RUNNING:
                agent.started_at = _now()
            elif status in (AgentStatus.COMPLETED, AgentStatus.FAILED, AgentStatus.STOPPED):
                agent.finished_at = _now()

    async def assign_task(self, agent_id: str, task_id: str) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent.task_id = task_id
            agent.updated_at = _now()

    async def clear_task(self, agent_id: str) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent.task_id = None
            agent.updated_at = _now()

    async def add_execution(self, agent_id: str, task_id: str) -> None:
        agent = self._agents.get(agent_id)
        if agent and task_id not in agent.execution_history:
            agent.execution_history.append(task_id)
            agent.updated_at = _now()

    async def set_error(self, agent_id: str, error_message: str, exit_code: int | None = None) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent.error_message = error_message
            agent.exit_code = exit_code
            agent.status = AgentStatus.FAILED
            agent.finished_at = _now()
            agent.updated_at = _now()

    async def stop(self, agent_id: str) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent.status = AgentStatus.STOPPED
            agent.finished_at = _now()
            agent.updated_at = _now()
            agent.task_id = None

    async def remove(self, agent_id: str) -> bool:
        async with self._lock:
            agent = self._agents.pop(agent_id, None)
            if agent:
                self._role_counts[agent.role.value] = max(
                    0, self._role_counts.get(agent.role.value, 1) - 1
                )
                return True
            return False

    async def active_count(self) -> int:
        return sum(1 for a in self._agents.values() if a.status in (AgentStatus.IDLE, AgentStatus.RUNNING))

    async def running_count(self) -> int:
        return sum(1 for a in self._agents.values() if a.status == AgentStatus.RUNNING)

    async def stats(self) -> dict[str, Any]:
        return {
            "total": len(self._agents),
            "max": self.max_agents,
            "available": self.max_agents - len(self._agents),
            "by_role": {k: v for k, v in self._role_counts.items()},
            "by_status": {
                s.value: sum(1 for a in self._agents.values() if a.status == s)
                for s in AgentStatus
            },
        }
