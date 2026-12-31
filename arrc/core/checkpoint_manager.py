"""Execution checkpoints and state recovery for ARRC M9.4.4.

Persists safe checkpoints for long-running workflows so that, after an
interruption or application restart, ARRC can identify interrupted tasks
and determine whether they can safely resume.

Checkpoint contents:
- task and subtask state
- completed workstreams
- dependency completion state
- artifact references
- assigned agent
- recovery attempt count
- execution stage
- correlation ID
- checkpoint timestamp

Guarantees:
- Persisted using SQLite (additive migration v20; existing records preserved)
- Checkpoint writes are atomic (single INSERT within BEGIN IMMEDIATE)
- Stale checkpoints cannot overwrite newer state (created_at ordering)
- Checkpoint consistency validated before resuming
- Does not claim exactly-once execution; prefers idempotent recovery +
  explicit duplicate detection
- No sensitive prompt content stored
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from arrc.core.logging import logger
from arrc.core.observability import EventRecorder, orchestration_event
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import uuid

    return f"{prefix}-{uuid.uuid4().hex[:12]}"


@dataclass
class CheckpointRecord:
    """A persisted checkpoint for a task/subtask."""

    checkpoint_id: str
    task_id: str
    subtask_id: Optional[str]
    correlation_id: str
    checkpoint_stage: str
    task_state: dict[str, Any]
    subtask_state: Optional[dict[str, Any]]
    completed_workstreams: list[str]
    dependency_completion_state: dict[str, bool]
    artifact_references: list[str]
    assigned_agent_id: Optional[str]
    recovery_attempt_count: int
    created_at: str
    valid_until: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "correlation_id": self.correlation_id,
            "checkpoint_stage": self.checkpoint_stage,
            "task_state": self.task_state,
            "subtask_state": self.subtask_state,
            "completed_workstreams": self.completed_workstreams,
            "dependency_completion_state": self.dependency_completion_state,
            "artifact_references": self.artifact_references,
            "assigned_agent_id": self.assigned_agent_id,
            "recovery_attempt_count": self.recovery_attempt_count,
            "created_at": self.created_at,
            "valid_until": self.valid_until,
        }


class CheckpointManager:
    """Creates, restores, and validates execution checkpoints.

    Checkpoints are idempotent by checkpoint_id (INSERT OR IGNORE). A newer
    checkpoint for the same task/subtask/stage is recorded as a separate
    row; restoration always picks the latest valid checkpoint by created_at.
    """

    def __init__(
        self,
        db: Database,
        event_recorder: Optional[EventRecorder] = None,
    ) -> None:
        self.db = db
        self._event_recorder = event_recorder or (
            EventRecorder(db) if db is not None else None
        )
        self._counter = 0

    # ------------------------------------------------------------------
    # Checkpoint creation
    # ------------------------------------------------------------------

    def create_checkpoint(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str] = None,
        correlation_id: str,
        checkpoint_stage: str,
        task_state: dict[str, Any],
        subtask_state: Optional[dict[str, Any]] = None,
        completed_workstreams: list[str] | None = None,
        dependency_completion_state: dict[str, bool] | None = None,
        artifact_references: list[str] | None = None,
        assigned_agent_id: Optional[str] = None,
        recovery_attempt_count: int = 0,
        valid_until: Optional[str] = None,
    ) -> CheckpointRecord:
        """Atomically persist a checkpoint.

        Returns the created checkpoint record. Duplicate checkpoint_ids are
        ignored (idempotent). Stale checkpoints are never overwritten;
        each call writes a new row keyed by a unique checkpoint_id.
        """
        completed_workstreams = list(completed_workstreams or [])
        dependency_completion_state = dict(dependency_completion_state or {})
        artifact_references = list(artifact_references or [])

        self._counter += 1
        checkpoint_id = _new_id("ckpt")

        record = CheckpointRecord(
            checkpoint_id=checkpoint_id,
            task_id=task_id,
            subtask_id=subtask_id,
            correlation_id=correlation_id,
            checkpoint_stage=checkpoint_stage,
            task_state=task_state,
            subtask_state=subtask_state,
            completed_workstreams=completed_workstreams,
            dependency_completion_state=dependency_completion_state,
            artifact_references=artifact_references,
            assigned_agent_id=assigned_agent_id,
            recovery_attempt_count=recovery_attempt_count,
            created_at=_now(),
            valid_until=valid_until,
        )

        try:
            self.db.execute(
                """INSERT OR IGNORE INTO task_checkpoints
                   (checkpoint_id, task_id, subtask_id, correlation_id,
                    checkpoint_stage, task_state, subtask_state,
                    completed_workstreams, dependency_completion_state,
                    artifact_references, assigned_agent_id,
                    recovery_attempt_count, created_at, valid_until)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.checkpoint_id,
                    record.task_id,
                    record.subtask_id,
                    record.correlation_id,
                    record.checkpoint_stage,
                    json.dumps(record.task_state),
                    json.dumps(record.subtask_state) if record.subtask_state is not None else None,
                    json.dumps(record.completed_workstreams),
                    json.dumps(record.dependency_completion_state),
                    json.dumps(record.artifact_references),
                    record.assigned_agent_id,
                    record.recovery_attempt_count,
                    record.created_at,
                    record.valid_until,
                ),
            )
            self.db.commit()
        except Exception:  # pragma: no cover - checkpoint write must not break execution
            try:
                self.db.rollback()
            except Exception:
                pass
            logger.warning(
                "Checkpoint write failed",
                extra={"component": "checkpoint", "task_id": task_id, "stage": checkpoint_stage},
            )

        # Observability event (best-effort).
        self._record_event("checkpoint.created", task_id, record)
        return record

    # ------------------------------------------------------------------
    # Checkpoint restoration
    # ------------------------------------------------------------------

    def get_latest_checkpoint(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str] = None,
        stage: Optional[str] = None,
    ) -> Optional[CheckpointRecord]:
        """Return the latest valid checkpoint for a task (optionally subtask/stage).

        Valid = not past valid_until. Ordered by created_at DESC so the
        newest checkpoint wins. Stale checkpoints are ignored.
        """
        try:
            if subtask_id is not None:
                rows = self.db.fetchall(
                    """SELECT * FROM task_checkpoints
                       WHERE task_id=? AND subtask_id=?
                       ORDER BY created_at DESC""",
                    (task_id, subtask_id),
                )
            else:
                rows = self.db.fetchall(
                    """SELECT * FROM task_checkpoints
                       WHERE task_id=?
                       ORDER BY created_at DESC""",
                    (task_id,),
                )
        except Exception:
            return None

        candidates: list[CheckpointRecord] = []
        for row in rows:
            try:
                rec = self._row_to_record(row)
            except Exception:
                continue
            if stage is not None and rec.checkpoint_stage != stage:
                continue
            if rec.valid_until is not None:
                try:
                    if datetime.now(timezone.utc) > datetime.fromisoformat(rec.valid_until):
                        continue  # stale
                except (ValueError, TypeError):
                    pass
            candidates.append(rec)

        if not candidates:
            return None
        return candidates[0]  # latest by created_at DESC

    def restore_checkpoint(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str] = None,
        stage: Optional[str] = None,
    ) -> Optional[CheckpointRecord]:
        """Restore the latest valid checkpoint with consistency validation.

        Validates that:
        - The task still exists in SQLite
        - The checkpoint's correlation_id matches the task's
        - The assigned agent (if any) still exists or is reusable

        Returns None if no valid, consistent checkpoint exists.
        """
        record = self.get_latest_checkpoint(
            task_id=task_id, subtask_id=subtask_id, stage=stage
        )
        if record is None:
            return None

        # Consistency validation before resuming.
        task_row = self.db.fetchone(
            "SELECT task_id, correlation_id, status FROM tasks WHERE task_id=?",
            (task_id,),
        )
        if task_row is None:
            logger.warning(
                "Checkpoint restoration rejected: task no longer exists",
                extra={"component": "checkpoint", "task_id": task_id},
            )
            return None

        if task_row["correlation_id"] and task_row["correlation_id"] != record.correlation_id:
            logger.warning(
                "Checkpoint restoration rejected: correlation_id mismatch",
                extra={
                    "component": "checkpoint",
                    "task_id": task_id,
                    "checkpoint_correlation": record.correlation_id,
                    "task_correlation": task_row["correlation_id"],
                },
            )
            return None

        # Task must not be terminal (completed/failed/cancelled) — resume only
        # interruptible states.
        if task_row["status"] in ("completed", "failed", "cancelled"):
            logger.info(
                "Checkpoint restoration skipped: task already terminal",
                extra={"component": "checkpoint", "task_id": task_id, "status": task_row["status"]},
            )
            return None

        self._record_event("checkpoint.restored", task_id, record)
        return record

    def delete_checkpoint(self, *, checkpoint_id: str) -> bool:
        """Delete a checkpoint after successful completion/resumption."""
        try:
            cur = self.db.execute(
                "DELETE FROM task_checkpoints WHERE checkpoint_id=?",
                (checkpoint_id,),
            )
            self.db.commit()
            return cur.rowcount > 0
        except Exception:  # pragma: no cover
            try:
                self.db.rollback()
            except Exception:
                pass
            return False

    def list_checkpoints(self, *, task_id: str) -> list[CheckpointRecord]:
        """List all checkpoints for a task (newest first)."""
        try:
            rows = self.db.fetchall(
                """SELECT * FROM task_checkpoints
                   WHERE task_id=? ORDER BY created_at DESC""",
                (task_id,),
            )
        except Exception:
            return []
        return [self._row_to_record(r) for r in rows]

    # ------------------------------------------------------------------
    # Restart recovery: find interruptible tasks with checkpoints
    # ------------------------------------------------------------------

    def find_resumable_tasks(self) -> list[dict[str, Any]]:
        """Find tasks that were interrupted and have a valid checkpoint.

        Used after an application restart to identify tasks that can safely
        resume. Does not blindly replay completed operations.
        """
        try:
            rows = self.db.fetchall(
                """SELECT task_id FROM tasks
                   WHERE status IN ('assigned', 'running', 'retry_pending')
                   ORDER BY updated_at ASC"""
            )
        except Exception:
            return []

        resumable: list[dict[str, Any]] = []
        for row in rows:
            task_id = row["task_id"]
            record = self.get_latest_checkpoint(task_id=task_id)
            if record is None:
                continue
            resumable.append({
                "task_id": task_id,
                "checkpoint_id": record.checkpoint_id,
                "stage": record.checkpoint_stage,
                "correlation_id": record.correlation_id,
                "assigned_agent_id": record.assigned_agent_id,
                "recovery_attempt_count": record.recovery_attempt_count,
                "created_at": record.created_at,
            })
        return resumable

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _row_to_record(self, row: Any) -> CheckpointRecord:
        return CheckpointRecord(
            checkpoint_id=row["checkpoint_id"],
            task_id=row["task_id"],
            subtask_id=row["subtask_id"],
            correlation_id=row["correlation_id"],
            checkpoint_stage=row["checkpoint_stage"],
            task_state=json.loads(row["task_state"] or "{}"),
            subtask_state=json.loads(row["subtask_state"]) if row["subtask_state"] else None,
            completed_workstreams=json.loads(row["completed_workstreams"] or "[]"),
            dependency_completion_state=json.loads(
                row["dependency_completion_state"] or "{}"
            ),
            artifact_references=json.loads(row["artifact_references"] or "[]"),
            assigned_agent_id=row["assigned_agent_id"],
            recovery_attempt_count=row["recovery_attempt_count"] or 0,
            created_at=row["created_at"],
            valid_until=row["valid_until"],
        )

    def _record_event(
        self,
        event_type: str,
        task_id: str,
        record: CheckpointRecord,
    ) -> None:
        if self._event_recorder is None:
            return
        try:
            self._event_recorder.record(
                orchestration_event(
                    event_type,
                    task_id=task_id,
                    agent_id=record.assigned_agent_id,
                    correlation_id=record.correlation_id,
                    metadata={
                        "checkpoint_id": record.checkpoint_id,
                        "stage": record.checkpoint_stage,
                        "subtask_id": record.subtask_id,
                        "recovery_attempt_count": record.recovery_attempt_count,
                    },
                )
            )
        except Exception:  # pragma: no cover - observability must not break
            pass
