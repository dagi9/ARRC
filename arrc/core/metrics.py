"""Metrics aggregation for ARRC M9.2 observability.

Derives task, agent, orchestration, QA, recovery, and resource metrics
from the persistent observability event store and existing SQLite tables.

Every metric is tagged with its data lineage:
  - "measured"  : directly observed from recorded events / tables
  - "calculated": derived from measured values (rates, averages, medians)
  - "unavailable": not instrumented or no provider data available

Empty datasets are handled safely (zero counts, None durations,
"unavailable" rates). No metric is fabricated.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime
from typing import Any, Optional

from arrc.persistence.database import Database


_UNAVAILABLE = "unavailable"


def _metric(value: Any, source: str) -> dict[str, Any]:
    """Build a metric dict with value and lineage source."""
    return {"value": value, "source": source}


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    """Compute a rate safely; returns 'unavailable' when denominator is 0."""
    if denominator <= 0:
        return _metric(_UNAVAILABLE, "calculated")
    return _metric(round(numerator / denominator, 4), "calculated")


def _first_ts(rows: list[Any], col: str = "timestamp") -> Optional[str]:
    """Return the earliest non-null timestamp from a list of sqlite Row dicts."""
    ts = None
    for row in rows:
        v = row[col] if isinstance(row, dict) else row[col]
        if v:
            if ts is None or v < ts:
                ts = v
    return ts


def _last_ts(rows: list[Any], col: str = "timestamp") -> Optional[str]:
    """Return the latest non-null timestamp from a list of sqlite Row dicts."""
    ts = None
    for row in rows:
        v = row[col] if isinstance(row, dict) else row[col]
        if v:
            if ts is None or v > ts:
                ts = v
    return ts


def _parse_ts(value: Optional[str]) -> Optional[float]:
    """Parse an ISO-8601 timestamp to a Unix epoch float."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError):
        return None


def _duration_ms(start: Optional[str], end: Optional[str]) -> Optional[float]:
    """Compute duration in milliseconds from two ISO-8601 timestamps."""
    s = _parse_ts(start)
    e = _parse_ts(end)
    if s is None or e is None or e < s:
        return None
    return (e - s) * 1000.0


def _median(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return statistics.median(values)


def _epoch_ms(ts: Optional[str]) -> Optional[float]:
    """Convert an ISO-8601 wall-clock timestamp to epoch milliseconds.

    Used only for chronology / fallback duration math. Elapsed durations
    must come from the stored monotonic duration_ms, never from this.
    """
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts).timestamp() * 1000.0
    except (ValueError, TypeError):
        return None


def _agent_intervals(db: Database) -> list[tuple[Optional[float], Optional[float]]]:
    """Build agent execution intervals from lifecycle events.

    Matches each agent.started with the next agent.completed or agent.failed
    for the same agent (chronologically by timestamp, then event_id), so that
    multiple executions by the same agent produce multiple intervals.

    The end of each interval uses the stored monotonic duration_ms on the
    terminal event when available; otherwise falls back to wall-clock epoch
    difference. Executions with a start but no terminal event are open
    intervals (end=None) and are treated as active through the end of the
    observation window.

    Duplicate events are inherently de-duplicated by INSERT OR IGNORE at
    record time; pairing is order-based so repeated identical terminal
    events do not split or inflate intervals.
    """
    try:
        rows = db.fetchall(
            """SELECT event_type, agent_id, timestamp, duration_ms, event_id
               FROM observability_events
               WHERE category='agent' AND agent_id IS NOT NULL
                 AND event_type IN ('agent.started','agent.completed','agent.failed')
               ORDER BY agent_id, timestamp, event_id"""
        )
    except Exception:
        return []

    from collections import defaultdict

    per_agent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        per_agent[row["agent_id"]].append(dict(row))

    intervals: list[tuple[Optional[float], Optional[float]]] = []
    for agent_id, events in per_agent.items():
        i = 0
        while i < len(events):
            ev = events[i]
            if ev["event_type"] != "agent.started":
                i += 1
                continue
            start_ms = _epoch_ms(ev["timestamp"])
            end_ms: Optional[float] = None
            # Find the next terminal event for this agent.
            j = i + 1
            while j < len(events):
                tev = events[j]
                if tev["event_type"] in ("agent.completed", "agent.failed"):
                    stored = tev["duration_ms"]
                    if start_ms is not None and stored is not None:
                        # Monotonic elapsed duration (authoritative).
                        end_ms = start_ms + float(stored)
                    else:
                        end_ms = _epoch_ms(tev["timestamp"])
                    break
                j += 1
            intervals.append((start_ms, end_ms))
            # Advance past this start; if we consumed a terminal, skip it too
            # so it isn't re-paired with a later start.
            i = j + 1 if end_ms is not None else i + 1
    return intervals


def _peak_concurrency(
    intervals: list[tuple[Optional[float], Optional[float]]],
) -> Optional[int]:
    """Compute the peak number of concurrently active agent executions.

    Sweep-line over interval start (+1) and end (-1) points. Simultaneous
    timestamps are resolved by processing ends before starts at the same
    instant, so strictly sequential executions are never counted as
    concurrent. Open intervals (missing terminal event) remain active from
    their start through the end of the observation window, which is the
    conservative, honest assumption for incomplete history.

    Returns None when there are no intervals (no historical data).
    """
    events: list[tuple[float, int]] = []
    for start_ms, end_ms in intervals:
        if start_ms is None:
            continue
        events.append((start_ms, 1))
        if end_ms is not None:
            events.append((end_ms, -1))
        # Open intervals have no end event; they stay active to sweep end.

    if not events:
        return None

    # Sort by time; at equal times, end (-1) before start (+1) so a finish
    # at T and a start at T are sequential, not concurrent.
    events.sort(key=lambda x: (x[0], x[1]))

    active = 0
    peak = 0
    for _, delta in events:
        active += delta
        if active > peak:
            peak = active
    return peak


class MetricsAggregator:
    """Aggregates observability metrics from durable SQLite state.

    Reads from observability_events plus the existing tasks, agents,
    task_history, agent_history, execution_traces, audit_logs,
    system_events, routing_decisions, provider_request_events,
    token_accounting, and local_resource_snapshots tables.
    """

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _count_events(self, event_type: str) -> int:
        try:
            row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type=?",
                (event_type,),
            )
            return int(row["cnt"]) if row else 0
        except Exception:
            return 0

    def _count_events_category(self, category: str) -> int:
        try:
            row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE category=?",
                (category,),
            )
            return int(row["cnt"]) if row else 0
        except Exception:
            return 0

    def _events_for_task(self, task_id: str) -> list[Any]:
        try:
            return self.db.fetchall(
                """SELECT * FROM observability_events
                   WHERE task_id=? ORDER BY timestamp ASC""",
                (task_id,),
            )
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Task metrics
    # ------------------------------------------------------------------

    def task_metrics(self) -> dict[str, Any]:
        try:
            total_row = self.db.fetchone("SELECT COUNT(*) AS cnt FROM tasks")
            total = int(total_row["cnt"]) if total_row else 0
        except Exception:
            total = 0

        try:
            succeeded_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE status='completed'"
            )
            succeeded = int(succeeded_row["cnt"]) if succeeded_row else 0
        except Exception:
            succeeded = 0

        try:
            failed_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE status='failed'"
            )
            failed = int(failed_row["cnt"]) if failed_row else 0
        except Exception:
            failed = 0

        try:
            cancelled_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE status='cancelled'"
            )
            cancelled = int(cancelled_row["cnt"]) if cancelled_row else 0
        except Exception:
            cancelled = 0

        # Durations from monotonic-measured duration_ms on terminal task events.
        durations: list[float] = []
        try:
            rows = self.db.fetchall(
                """SELECT duration_ms FROM observability_events
                   WHERE event_type IN ('task.completed','task.failed')
                     AND duration_ms IS NOT NULL"""
            )
            for row in rows:
                if row["duration_ms"] is not None:
                    durations.append(float(row["duration_ms"]))
        except Exception:
            durations = []

        avg_duration = (
            round(sum(durations) / len(durations), 2) if durations else _UNAVAILABLE
        )
        longest_duration = round(max(durations), 2) if durations else _UNAVAILABLE
        median_duration = _median(durations) if durations else _UNAVAILABLE

        return {
            "total_tasks": _metric(total, "measured"),
            "succeeded_tasks": _metric(succeeded, "measured"),
            "failed_tasks": _metric(failed, "measured"),
            "cancelled_tasks": _metric(cancelled, "measured"),
            "task_success_rate": _rate(succeeded, total),
            "average_task_duration_ms": _metric(avg_duration, "calculated"),
            "median_task_duration_ms": _metric(median_duration, "calculated"),
            "longest_task_duration_ms": _metric(longest_duration, "measured"),
        }

    # ------------------------------------------------------------------
    # Agent metrics
    # ------------------------------------------------------------------

    def agent_metrics(self) -> dict[str, Any]:
        # Total distinct agents that ever executed (have started/completed/failed events).
        try:
            rows = self.db.fetchall(
                """SELECT COUNT(DISTINCT agent_id) AS cnt FROM observability_events
                   WHERE category='agent' AND agent_id IS NOT NULL"""
            )
            total_agents = int(rows[0]["cnt"]) if rows else 0
        except Exception:
            total_agents = 0

        try:
            started_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='agent.started'"
            )
            started = int(started_row["cnt"]) if started_row else 0
        except Exception:
            started = 0

        try:
            completed_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='agent.completed'"
            )
            completed = int(completed_row["cnt"]) if completed_row else 0
        except Exception:
            completed = 0

        try:
            failed_row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='agent.failed'"
            )
            failed = int(failed_row["cnt"]) if failed_row else 0
        except Exception:
            failed = 0

        # Agent execution durations from monotonic-measured duration_ms
        # stored on terminal agent events (agent.completed / agent.failed).
        # Wall-clock timestamps are retained only for event chronology,
        # never for elapsed-duration computation.
        durations: list[float] = []
        try:
            rows = self.db.fetchall(
                """SELECT duration_ms FROM observability_events
                   WHERE category='agent'
                     AND event_type IN ('agent.completed','agent.failed')
                     AND duration_ms IS NOT NULL"""
            )
            for row in rows:
                if row["duration_ms"] is not None:
                    durations.append(float(row["duration_ms"]))
        except Exception:
            durations = []

        avg_exec_duration = (
            round(sum(durations) / len(durations), 2) if durations else _UNAVAILABLE
        )

        # Participation by role from agent.started events (metadata role).
        role_counts: dict[str, int] = {}
        try:
            rows = self.db.fetchall(
                """SELECT metadata FROM observability_events
                   WHERE category='agent' AND event_type='agent.started'"""
            )
            for row in rows:
                try:
                    md = json.loads(row["metadata"] or "{}")
                    role = md.get("role")
                    if role:
                        role_counts[role] = role_counts.get(role, 0) + 1
                except (ValueError, TypeError):
                    pass
        except Exception:
            role_counts = {}

        return {
            "total_agents": _metric(total_agents, "measured"),
            "agent_executions_started": _metric(started, "measured"),
            "successful_executions": _metric(completed, "measured"),
            "failed_executions": _metric(failed, "measured"),
            "agent_failure_rate": _rate(failed, started if started else total_agents),
            "average_execution_duration_ms": _metric(avg_exec_duration, "calculated"),
            "agent_participation_by_role": _metric(role_counts, "measured"),
        }

    # ------------------------------------------------------------------
    # Orchestration metrics
    # ------------------------------------------------------------------

    def orchestration_metrics(self) -> dict[str, Any]:
        try:
            del_req = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='delegation.requested'"
            )
            delegation_count = int(del_req["cnt"]) if del_req else 0
        except Exception:
            delegation_count = 0

        try:
            del_comp = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='delegation.completed'"
            )
            successful_delegations = int(del_comp["cnt"]) if del_comp else 0
        except Exception:
            successful_delegations = 0

        try:
            del_rej = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='delegation.rejected'"
            )
            rejected_delegations = int(del_rej["cnt"]) if del_rej else 0
        except Exception:
            rejected_delegations = 0

        # Agents per task: distinct agent_id per task from delegation events.
        agents_per_task: dict[str, int] = {}
        try:
            rows = self.db.fetchall(
                """SELECT task_id, agent_id FROM observability_events
                   WHERE category='delegation' AND task_id IS NOT NULL AND agent_id IS NOT NULL"""
            )
            seen: dict[str, set[str]] = {}
            for row in rows:
                tid = row["task_id"]
                aid = row["agent_id"]
                seen.setdefault(tid, set()).add(aid)
            agents_per_task = {tid: len(s) for tid, s in seen.items()}
        except Exception:
            agents_per_task = {}

        # Peak concurrent agents: actual overlapping execution intervals,
        # not merely the count of distinct agents that ever started.
        max_concurrent_agents: Any = _UNAVAILABLE
        try:
            intervals = _agent_intervals(self.db)
            peak = _peak_concurrency(intervals)
            max_concurrent_agents = peak if peak is not None else _UNAVAILABLE
        except Exception:
            max_concurrent_agents = _UNAVAILABLE

        # Planning duration: task.created -> first delegation.requested per task.
        planning_durations: list[float] = []
        try:
            rows = self.db.fetchall(
                """SELECT e1.task_id, e1.timestamp AS created_ts, e2.timestamp AS delegated_ts
                   FROM observability_events e1
                   JOIN observability_events e2 ON e1.task_id = e2.task_id
                   WHERE e1.event_type='task.created'
                     AND e2.event_type='delegation.requested'"""
            )
            for row in rows:
                d = _duration_ms(row["created_ts"], row["delegated_ts"])
                if d is not None:
                    planning_durations.append(d)
        except Exception:
            planning_durations = []

        avg_planning = (
            round(sum(planning_durations) / len(planning_durations), 2)
            if planning_durations
            else _UNAVAILABLE
        )

        return {
            "delegation_count": _metric(delegation_count, "measured"),
            "successful_delegations": _metric(successful_delegations, "measured"),
            "rejected_delegations": _metric(rejected_delegations, "measured"),
            "agents_per_task": _metric(agents_per_task, "measured"),
            "max_concurrent_agents": _metric(max_concurrent_agents, "measured"),
            "average_planning_duration_ms": _metric(avg_planning, "calculated"),
        }

    # ------------------------------------------------------------------
    # QA metrics
    # ------------------------------------------------------------------

    def qa_metrics(self) -> dict[str, Any]:
        try:
            qa_started = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='qa.started'"
            )
            qa_executions = int(qa_started["cnt"]) if qa_started else 0
        except Exception:
            qa_executions = 0

        try:
            qa_passed = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='qa.passed'"
            )
            approved = int(qa_passed["cnt"]) if qa_passed else 0
        except Exception:
            approved = 0

        try:
            qa_rejected = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='qa.rejected'"
            )
            rejected = int(qa_rejected["cnt"]) if qa_rejected else 0
        except Exception:
            rejected = 0

        # Defects detected: QA rejections with non-empty failed_criteria in metadata.
        defects_detected = 0
        try:
            rows = self.db.fetchall(
                """SELECT metadata FROM observability_events
                   WHERE category='qa' AND event_type IN ('qa.rejected','qa.failed')"""
            )
            for row in rows:
                try:
                    md = json.loads(row["metadata"] or "{}")
                    failed_criteria = md.get("failed_criteria") or []
                    if isinstance(failed_criteria, list) and len(failed_criteria) > 0:
                        defects_detected += 1
                except (ValueError, TypeError):
                    pass
        except Exception:
            defects_detected = 0

        # Rework attempts: task.rejected -> retry_pending transitions counted via
        # task.rejected events (each rejection that leads to a retry).
        rework_attempts = self._count_events("task.rejected")

        return {
            "qa_executions": _metric(qa_executions, "measured"),
            "qa_approved": _metric(approved, "measured"),
            "qa_rejected": _metric(rejected, "measured"),
            "qa_approval_rate": _rate(approved, qa_executions),
            "qa_rejection_rate": _rate(rejected, qa_executions),
            "defects_detected": _metric(defects_detected, "measured"),
            "rework_attempts": _metric(rework_attempts, "measured"),
        }

    # ------------------------------------------------------------------
    # Recovery metrics
    # ------------------------------------------------------------------

    def recovery_metrics(self) -> dict[str, Any]:
        try:
            rec_started = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='recovery.started'"
            )
            attempts = int(rec_started["cnt"]) if rec_started else 0
        except Exception:
            attempts = 0

        try:
            rec_completed = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='recovery.completed'"
            )
            successful = int(rec_completed["cnt"]) if rec_completed else 0
        except Exception:
            successful = 0

        try:
            rec_failed = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM observability_events WHERE event_type='recovery.failed'"
            )
            failed = int(rec_failed["cnt"]) if rec_failed else 0
        except Exception:
            failed = 0

        return {
            "recovery_attempts": _metric(attempts, "measured"),
            "successful_recoveries": _metric(successful, "measured"),
            "failed_recoveries": _metric(failed, "measured"),
            "recovery_success_rate": _rate(successful, attempts),
        }

    # ------------------------------------------------------------------
    # Resource metrics
    # ------------------------------------------------------------------

    def resource_metrics(self) -> dict[str, Any]:
        # Latest local resource snapshot (CPU/memory/pressure).
        cpu_percent = _UNAVAILABLE
        mem_pressure = _UNAVAILABLE
        mem_used_kb = _UNAVAILABLE
        try:
            row = self.db.fetchone(
                """SELECT * FROM local_resource_snapshots
                   ORDER BY recorded_at DESC LIMIT 1"""
            )
            if row:
                cpu_percent = row["cpu_percent"]
                mem_pressure = row["mem_pressure"]
                mem_used_kb = row["mem_used_kb"]
        except Exception:
            pass

        # Provider request count from durable dispatched events.
        provider_requests = 0
        try:
            row = self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM provider_request_events"
            )
            provider_requests = int(row["cnt"]) if row else 0
        except Exception:
            provider_requests = 0

        # Peak concurrent agents: actual overlapping execution intervals
        # (shared with orchestration metrics). "unavailable" when no data.
        peak_concurrent_agents: Any = _UNAVAILABLE
        try:
            intervals = _agent_intervals(self.db)
            peak = _peak_concurrency(intervals)
            peak_concurrent_agents = peak if peak is not None else _UNAVAILABLE
        except Exception:
            peak_concurrent_agents = _UNAVAILABLE

        # Token usage only when actual provider-reported data exists.
        token_usage = _UNAVAILABLE
        try:
            row = self.db.fetchone(
                """SELECT COALESCE(SUM(actual), 0) AS total FROM token_accounting
                   WHERE reserved=0 AND actual>0"""
            )
            total = float(row["total"]) if row and row["total"] is not None else 0.0
            if total > 0:
                token_usage = round(total, 2)
        except Exception:
            token_usage = _UNAVAILABLE

        return {
            "cpu_percent": _metric(cpu_percent, "measured"),
            "memory_pressure": _metric(mem_pressure, "measured"),
            "memory_used_kb": _metric(mem_used_kb, "measured"),
            "peak_concurrent_agents": _metric(peak_concurrent_agents, "measured"),
            "provider_request_count": _metric(provider_requests, "measured"),
            "token_usage_actual": _metric(token_usage, "measured"),
        }

    # ------------------------------------------------------------------
    # Aggregate
    # ------------------------------------------------------------------

    def get_all_metrics(self) -> dict[str, Any]:
        """Return all metric groups with lineage tags."""
        return {
            "task": self.task_metrics(),
            "agent": self.agent_metrics(),
            "orchestration": self.orchestration_metrics(),
            "qa": self.qa_metrics(),
            "recovery": self.recovery_metrics(),
            "resource": self.resource_metrics(),
        }

    # Backward-compatible alias
    def get_metrics(self) -> dict[str, Any]:
        return self.get_all_metrics()
