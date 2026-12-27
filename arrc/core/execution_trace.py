"""Execution trace persistence for ARRC Agent Runtime.

Records per-iteration execution traces for observability and recovery.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ExecutionTrace:
    """A single iteration trace from an agent execution."""

    trace_id: str
    execution_id: str
    iteration: int
    agent_id: str
    task_id: str
    model_used: str
    request_metadata: dict[str, Any] = field(default_factory=dict)
    action_requested: dict[str, Any] | None = None
    tool_result: dict[str, Any] | None = None
    error_info: dict[str, Any] | None = None
    start_timestamp: str = field(default_factory=_now)
    finish_timestamp: str | None = None
    final_status: str = "in_progress"  # success, failed, timed_out, cancelled, budget_exhausted

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "execution_id": self.execution_id,
            "iteration": self.iteration,
            "agent_id": self.agent_id,
            "task_id": self.task_id,
            "model_used": self.model_used,
            "request_metadata": self.request_metadata,
            "action_requested": self.action_requested,
            "tool_result": self.tool_result,
            "error_info": self.error_info,
            "start_timestamp": self.start_timestamp,
            "finish_timestamp": self.finish_timestamp,
            "final_status": self.final_status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionTrace":
        return cls(
            trace_id=data["trace_id"],
            execution_id=data["execution_id"],
            iteration=data["iteration"],
            agent_id=data["agent_id"],
            task_id=data["task_id"],
            model_used=data["model_used"],
            request_metadata=data.get("request_metadata", {}),
            action_requested=data.get("action_requested"),
            tool_result=data.get("tool_result"),
            error_info=data.get("error_info"),
            start_timestamp=data.get("start_timestamp", _now()),
            finish_timestamp=data.get("finish_timestamp"),
            final_status=data.get("final_status", "in_progress"),
        )


class ExecutionTraceStore:
    """Persists execution traces to SQLite."""

    def __init__(self, db) -> None:
        self.db = db

    def record_trace(self, trace: ExecutionTrace) -> None:
        """Record a single execution trace."""
        self.db.execute(
            """INSERT INTO execution_traces
               (trace_id, execution_id, iteration, agent_id, task_id, model_used,
                request_metadata, action_requested, tool_result, error_info,
                start_timestamp, finish_timestamp, final_status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trace.trace_id,
                trace.execution_id,
                trace.iteration,
                trace.agent_id,
                trace.task_id,
                trace.model_used,
                json.dumps(trace.request_metadata),
                json.dumps(trace.action_requested) if trace.action_requested else None,
                json.dumps(trace.tool_result) if trace.tool_result else None,
                json.dumps(trace.error_info) if trace.error_info else None,
                trace.start_timestamp,
                trace.finish_timestamp,
                trace.final_status,
            ),
        )
        self.db.commit()

    def update_trace_status(self, trace_id: str, final_status: str, finish_timestamp: str | None = None) -> None:
        """Update the final status of a trace."""
        self.db.execute(
            """UPDATE execution_traces
               SET final_status=?, finish_timestamp=?
               WHERE trace_id=?""",
            (final_status, finish_timestamp or _now(), trace_id),
        )
        self.db.commit()

    def get_traces_for_execution(self, execution_id: str) -> list[ExecutionTrace]:
        """Get all traces for a given execution."""
        rows = self.db.fetchall(
            """SELECT * FROM execution_traces WHERE execution_id=? ORDER BY iteration""",
            (execution_id,),
        )
        return [ExecutionTrace.from_dict(dict(row)) for row in rows]

    def get_traces_for_task(self, task_id: str) -> list[ExecutionTrace]:
        """Get all traces for a given task."""
        rows = self.db.fetchall(
            """SELECT * FROM execution_traces WHERE task_id=? ORDER BY iteration""",
            (task_id,),
        )
        return [ExecutionTrace.from_dict(dict(row)) for row in rows]


def new_execution_id() -> str:
    """Generate a unique execution ID."""
    return f"exec-{uuid.uuid4().hex[:12]}"


def new_trace_id() -> str:
    """Generate a unique trace ID."""
    return f"trace-{uuid.uuid4().hex[:12]}"
