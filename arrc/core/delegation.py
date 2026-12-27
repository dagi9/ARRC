"""Delegation interface and metrics for ARRC Core.

The orchestrator must delegate implementation work to agents rather
than performing it itself. This module tracks delegation metrics:
tasks delegated, tasks completed by agents, delegation failures,
orchestrator-executed implementation tasks, agent utilization,
coordination overhead, task reassignment, and agent failure recovery.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class DelegationRecord:
    """A single delegation event."""

    task_id: str
    agent_id: str
    role: str
    delegated_at: str = field(default_factory=lambda: _now())
    completed_at: str | None = None
    succeeded: bool | None = None
    reassigned: bool = False
    failure_reason: str | None = None


@dataclass
class DelegationMetrics:
    """Aggregate delegation statistics."""

    tasks_delegated: int = 0
    tasks_completed_by_agents: int = 0
    delegation_failures: int = 0
    orchestrator_executed_tasks: int = 0
    agent_utilization: dict[str, float] = field(default_factory=dict)
    coordination_overhead_seconds: float = 0.0
    task_reassignments: int = 0
    agent_failure_recoveries: int = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DelegationTracker:
    """Tracks delegation events and computes metrics."""

    def __init__(self) -> None:
        self._records: list[DelegationRecord] = []
        self._metrics = DelegationMetrics()

    def record_delegation(
        self,
        task_id: str,
        agent_id: str,
        role: str,
        reassigned: bool = False,
    ) -> None:
        self._records.append(
            DelegationRecord(
                task_id=task_id,
                agent_id=agent_id,
                role=role,
                reassigned=reassigned,
            )
        )
        self._metrics.tasks_delegated += 1
        if reassigned:
            self._metrics.task_reassignments += 1

    def record_completion(self, task_id: str, succeeded: bool) -> None:
        for record in reversed(self._records):
            if record.task_id == task_id and record.completed_at is None:
                record.completed_at = _now()
                record.succeeded = succeeded
                break
        if succeeded:
            self._metrics.tasks_completed_by_agents += 1
        else:
            self._metrics.delegation_failures += 1

    def record_orchestrator_execution(self, task_id: str) -> None:
        self._metrics.orchestrator_executed_tasks += 1

    def record_recovery(self) -> None:
        self._metrics.agent_failure_recoveries += 1

    def record_coordination_overhead(self, seconds: float) -> None:
        self._metrics.coordination_overhead_seconds += seconds

    def set_agent_utilization(self, agent_id: str, utilization: float) -> None:
        self._metrics.agent_utilization[agent_id] = utilization

    def get_metrics(self) -> DelegationMetrics:
        return self._metrics

    def get_records(self) -> list[DelegationRecord]:
        return list(self._records)
