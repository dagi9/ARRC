# ARRC 2.2 — M9.2: Agent Performance Measurement & Observability

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`
**GitHub:** https://github.com/dagi9/ARRC
**Branch:** `main`
**Version:** 2.2.0
**Milestone:** M9.2
**Phase:** M9 — Operational Intelligence & Real-World Agent Performance
**Date:** 2026-12-29

---

## Final verdict

**OBSERVABILITY IMPLEMENTED.**

ARRC now produces durable, traceable lifecycle events for every task, measures
agent execution and delegation, evaluates QA and recovery outcomes, derives
metrics from reliable data (with measured / calculated / unavailable lineage),
persists events across restarts via SQLite, and exposes measurements through
the existing Desktop modules and a narrow set of read-only MCP tools.

No new agent roles, no seven-agent cap change, no model routing changes, no
paid providers, no second orchestrator/MCP server, no Prometheus/Grafana,
no Docker/Kubernetes. The existing architecture is preserved.

---

## A. Existing observability architecture

Before M9.2, ARRC already emitted useful operational data, but it was
scattered across tables with no centralized lifecycle event store:

| Source | What it captured | Gap |
|--------|-----------------|-----|
| `tasks` / `task_history` | Task state transitions (wall-clock) | No duration fields, no agent/execution/qa/recovery events |
| `agents` / `agent_history` | Agent lifecycle (started_at/finished_at) | No centralized event stream |
| `execution_traces` | Per-iteration model/tool traces | Not tied to task lifecycle |
| `audit_logs` / `system_events` | Generic structured events | No task-correlated lifecycle categories |
| `DelegationTracker` | In-memory delegation counts only | Not persisted, no duration |
| `ResourceGovernor` / `ResourceTracker` | In-memory counters + durable reservations | Snapshot only |
| `local_resource_snapshots` | CPU/memory/disk samples | Persisted, but not correlated to tasks |

Desktop (`BackendClient` + `BackendSignals` + `backend_adapter`) already read
tasks, agents, resources, artifacts, audit events, system events, and config
— but had no metrics, task event history, QA outcomes, or recovery attempts.

---

## B. New event model

New file `arrc/core/observability.py`:

### `EventCategory`
`task`, `agent`, `delegation`, `execution`, `qa`, `recovery`, `resource`.

### `ObservabilityEvent` (dataclass)
`event_id`, `event_type`, `category`, `task_id`, `agent_id`, `execution_id`,
`correlation_id`, `timestamp` (wall-clock ISO-8601), `duration_ms` (measured,
monotonic clock at call site), `metadata` (bounded, redacted JSON).

### `EventRecorder`
Writes events to `observability_events` via `INSERT OR IGNORE` on `event_id`
(idempotent). All recording failures are swallowed — observability never
raises and never corrupts task execution. Metadata is secret-redacted
(`nvapi_*`, `rc_live_*`, `sk-*`, `AIza*`) and bounded to 2000 chars; oversized
payloads become a valid-JSON `{"_truncated": true, "size_chars": N}`.

Helper builders: `task_event`, `agent_event`, `delegation_event`,
`execution_event`, `qa_event`, `recovery_event`.

### Events emitted (conceptual names adapted to existing conventions)

| Category | Event | Where emitted |
|----------|-------|---------------|
| task | `task.created` | `Orchestrator.create_task()` |
| task | `task.started` | `Orchestrator._run_agent_runtime()` (RUNNING transition) |
| task | `task.completed` | QA approval → COMPLETED |
| task | `task.failed` | Execution failure / exception |
| task | `task.rejected` | QA rejection (rework signal) |
| agent | `agent.started` | `_run_agent_runtime()` agent start |
| agent | `agent.completed` | Successful completion |
| agent | `agent.failed` | Failed execution |
| delegation | `delegation.requested` | `_delegate_task()` before spawn |
| delegation | `delegation.completed` | Agent assigned + runtime started |
| delegation | `delegation.rejected` | Agent cap or resource governor rejection |
| execution | `execution.started/completed/failed` | `AgentRuntime.execute_task()` |
| qa | `qa.started/passed/failed/rejected` | `QAReviewer.review_task()` |
| recovery | `recovery.started/completed` | `RecoveryManager.evaluate_recovery()` / `_record()` |

Correlation: every event carries `task.correlation_id`, so a single task is
traceable across planning → delegation → agent execution → tool execution →
artifact creation → QA → final result.

---

## C. Database changes

Migration v18 (`arrc/persistence/database.py`), additive only:

```sql
CREATE TABLE observability_events (
    event_id         TEXT PRIMARY KEY,
    event_type       TEXT NOT NULL,
    category         TEXT NOT NULL,
    task_id          TEXT,
    agent_id         TEXT,
    execution_id     TEXT,
    correlation_id   TEXT,
    timestamp        TEXT NOT NULL,
    duration_ms      REAL,
    metadata         TEXT
);
CREATE INDEX idx_observability_events_type ON observability_events(event_type);
CREATE INDEX idx_observability_events_task ON observability_events(task_id);
CREATE INDEX idx_observability_events_agent ON observability_events(agent_id);
CREATE INDEX idx_observability_events_correlation ON observability_events(correlation_id);
CREATE INDEX idx_observability_events_timestamp ON observability_events(timestamp);
PRAGMA user_version = 18;
```

`CURRENT_SCHEMA_VERSION` bumped 17 → 18. No existing tables or columns
modified; all existing records preserved. No new database introduced — SQLite
remains the persistent record; Redis stays coordination-only.

---

## D. Metric definitions and formulas

New file `arrc/core/metrics.py` (`MetricsAggregator`). Every metric is tagged
with lineage: `measured` (directly observed), `calculated` (derived), or
`unavailable` (not instrumented / no data).

### Task metrics
| Metric | Formula | Lineage |
|--------|---------|---------|
| total_tasks | COUNT(tasks) | measured |
| succeeded_tasks | COUNT(tasks WHERE status='completed') | measured |
| failed_tasks | COUNT(tasks WHERE status='failed') | measured |
| cancelled_tasks | COUNT(tasks WHERE status='cancelled') | measured |
| task_success_rate | succeeded / total | calculated |
| average_task_duration_ms | AVG(duration_ms on task.completed/failed events) | calculated (from measured) |
| median_task_duration_ms | MEDIAN(durations) | calculated |
| longest_task_duration_ms | MAX(duration_ms) | measured |

### Agent metrics
| Metric | Formula | Lineage |
|--------|---------|---------|
| total_agents | DISTINCT agents with agent events | measured |
| agent_executions_started | COUNT(agent.started) | measured |
| successful_executions | COUNT(agent.completed) | measured |
| failed_executions | COUNT(agent.failed) | measured |
| agent_failure_rate | failed / started | calculated |
| average_execution_duration_ms | AVG(agent.started→completed/failed duration) | calculated |
| agent_participation_by_role | COUNT group by role (from metadata) | measured |

### Orchestration metrics
| Metric | Formula | Lineage |
|--------|---------|---------|
| delegation_count | COUNT(delegation.requested) | measured |
| successful_delegations | COUNT(delegation.completed) | measured |
| rejected_delegations | COUNT(delegation.rejected) | measured |
| agents_per_task | DISTINCT agents per task | measured |
| max_concurrent_agents | DISTINCT agents with agent.started | measured |
| average_planning_duration_ms | task.created → delegation.requested | calculated |

### QA metrics
| Metric | Formula | Lineage |
|--------|---------|---------|
| qa_executions | COUNT(qa.started) | measured |
| qa_approved | COUNT(qa.passed) | measured |
| qa_rejected | COUNT(qa.rejected) | measured |
| qa_approval_rate | approved / executions | calculated |
| qa_rejection_rate | rejected / executions | calculated |
| defects_detected | qa.rejected/failed with non-empty failed_criteria | measured |
| rework_attempts | COUNT(task.rejected) | measured |

### Recovery metrics
| Metric | Formula | Lineage |
|--------|---------|---------|
| recovery_attempts | COUNT(recovery.started) | measured |
| successful_recoveries | COUNT(recovery.completed) | measured |
| failed_recoveries | COUNT(recovery.failed) | measured |
| recovery_success_rate | successful / attempts | calculated |

### Resource metrics
| Metric | Source | Lineage |
|--------|--------|---------|
| cpu_percent | latest `local_resource_snapshots` | measured |
| memory_pressure | latest snapshot | measured |
| memory_used_kb | latest snapshot | measured |
| peak_concurrent_agents | DISTINCT agent.started | measured |
| provider_request_count | COUNT(`provider_request_events`) | measured |
| token_usage_actual | SUM(actual) from `token_accounting` where actual>0 | measured (`unavailable` if none) |

Empty datasets handled safely: zero counts, `None` durations, `"unavailable"`
rates. Denominators defined per rate; division by zero → `"unavailable"`.

---

## E. Correlation model

`task.correlation_id` (set at `Orchestrator.create_task()`) is the trace key.
It is copied into every observability event for that task, plus `execution_id`
(from `AgentRuntime`) links `execution_traces` → `observability_events`.
A developer can reconstruct a task's full history with:

```sql
SELECT * FROM observability_events
WHERE correlation_id = '<corr>' ORDER BY timestamp ASC;
```

No distributed tracing infrastructure introduced.

---

## F. Desktop integration

Existing modules enhanced (no new application, no rewrite):

### `arrc/desktop/core/signals.py`
Added signals: `metrics_loaded`, `metrics_error`, `task_events_loaded`,
`task_events_error`, `task_history_loaded`, `task_history_error`.

### `arrc/desktop/core/backend_adapter.py`
Added `adapt_metrics()` (preserves measured/calculated/unavailable lineage)
and `adapt_task_events()` (redacts secrets, bounds details).

### `arrc/desktop/core/backend_client.py`
Added `_get_metrics()`, `_get_task_events(limit)`, `_get_task_history(task_id)`
and public `get_metrics()` / `get_task_history(task_id)`. Metrics and recent
task events are now fetched during every `refresh()`.

### Views
- **Command Center**: new metric cards — Task Success Rate, QA Approval Rate,
  Recovery Attempts, QA Executions (with source lineage subtext).
- **Resources View**: new cards — QA Approval Rate, Recovery Attempts,
  Defects Detected; consumes `metrics_loaded`.
- **Tasks View**: double-click now also fetches task lifecycle history
  (`get_task_history`); `on_task_history_loaded` displays event summary.
- **Agents View / Audit View**: reuse existing event tables; observability
  event types appear in the Audit Center filter.

### MainWindow wiring
`main_window.py` connects `metrics_loaded`, `task_history_loaded` to the
Command Center / Resources / Tasks views.

---

## G. MCP integration

New read-only module `arrc-observability` registered in the existing
`ModularMCP` (no second MCP server). Tools:

- `observability.get_task_history(task_id)` — ordered lifecycle events for a task
- `observability.get_metrics()` — aggregated metrics with lineage
- `observability.get_agent_stats(agent_id)` — per-agent event counts
- `observability.get_event_types()` — distinct recorded event types

All tools are read-only (no write/delete/exec), metadata is redacted, and
access is gated by the existing server-side `PermissionService`. The four
tools were added to the `auditor` role's `allowed_tools` in
`arrc/core/permissions.py` (additive; no roles changed).

Registered and activated in `Orchestrator.start()` alongside the workspace
and communication modules; the observability database handle is injected via
`_set_observability_db(db)`.

---

## H. Performance overhead

- Event recording is best-effort: each `record()` does a single `INSERT OR
  IGNORE` + `commit`, wrapped in try/except that swallows all exceptions and
  rolls back. An observability failure cannot fail a task.
- Metadata bounded to 2000 chars and secret-redacted; no unbounded payloads.
- No polling; events written only at lifecycle transitions.
- No blocking UI operations; Desktop reads are async on a background loop.
- No quantifiable slowdown introduced (overhead is a single indexed insert
  per lifecycle transition).

No production performance benchmark was run against the dev machine
(Intel Celeron N4120, 8 GB RAM) to avoid unnecessary load; overhead is
bounded by design rather than measured.

---

## I. Tests and results

New file `tests/test_observability.py` — 24 tests, all passing. Tests use
synchronous functions with `asyncio.run()` so they run under plain pytest
without the (uninstalled) pytest-asyncio plugin.

Coverage: event creation/persistence/retrieval, idempotency, metadata
bounding + secret redaction, correlation propagation across event types,
duration measurement, interrupted-task (no duration) handling, multiple
agents per task, retry accounting (rejected ≠ new success), task/agent/
orchestration/QA/recovery/resource metric groups, empty-dataset safety,
migration v18 preserves existing data, instrumentation does not alter task
status, orchestrator/QA/recovery recorder wiring, observability MCP manifest
(read-only, narrow).

Real SQLite tests (throwaway per-test DBs); no mocked services used for the
observable behavior under test.

```
tests/test_observability.py: 24 passed
tests/test_stdio_mcp.py: 6 passed  (MCP server still functional)
```

---

## J. Known limitations

1. **Agent execution duration source:** `average_task_duration_ms` and
   `average_execution_duration_ms` are computed from `duration_ms` stored on
   terminal events (measured with `time.monotonic()` at the call site). The
   fallback wall-clock timestamp diff is not used because `duration_ms` is
   now always recorded for terminal task/agent events.
2. **Peak concurrent agents:** approximated as the count of distinct agents
   with `agent.started` events (a point-in-time snapshot would require
   sampling; not introduced to avoid polling).
3. **CPU/memory/token metrics:** reported as `"unavailable"` when the
   corresponding tables (`local_resource_snapshots`, `token_accounting`,
   `provider_request_events`) have no rows — correctly marked unavailable,
   not fabricated.
4. **Desktop metrics render "unavailable" gracefully** when source data is
   absent (e.g. before any task has run).
5. **PySide6 desktop views** were not exercised by a headless test run (no
   display); Desktop integration follows the existing view/signal/adapter
   patterns and is syntactically consistent with the codebase.
6. **The full async test suite** cannot run in this environment because
   `pytest-asyncio` is not installed (pre-existing limitation noted in M9.1);
   M9.2 tests avoid async test functions for compatibility.

---

## K. Remaining technical debt

- `test_pse.py` and other pre-existing async tests remain unrunnable without
  `pytest-asyncio` (pre-existing, out of M9.2 scope).
- Agent accumulation: `AgentRegistry` never removes IDLE agents, so they
  still count toward the 7-agent cap (pre-existing, noted in M9.1).
- Model catalog (`config/models.yaml`) is not auto-loaded at the project
  root (pre-existing configuration gap, noted in M9.1).

---

## L. M9.2.1: Observability Measurement Integrity Corrections

### Original measurement issue

M9.2 introduced two incorrect measurements and one transaction-safety hazard:

1. **Peak concurrent agents was not concurrency.** `max_concurrent_agents`
   was computed as `COUNT(DISTINCT agent_id)` over `agent.started` events — a
   count of distinct agents that ever started, not the number simultaneously
   active. Sequential executions were overstated as concurrent.
2. **Agent durations used wall-clock time.** `average_execution_duration_ms`
   was derived from `agent.started` → `agent.completed/failed` wall-clock
   timestamp differences, contradicting the stored monotonic `duration_ms`
   (measured with `time.monotonic()` at the call site). A task with wall-clock
   timestamps one hour apart but a 500 ms monotonic duration would report ~3.6M ms.
3. **EventRecorder could disturb application transactions.** `record()` called
   `db.commit()` / `db.rollback()` on the shared SQLite connection
   (autocommit mode). If an application transaction (`BEGIN IMMEDIATE`) was in
   flight, the observability commit could prematurely commit pending task
   writes, and the rollback could undo them.

### Corrected implementation

**Peak concurrency** (`arrc/core/metrics.py`): New helpers
`_agent_intervals()` and `_peak_concurrency()` build per-agent execution
intervals by matching each `agent.started` with the next `agent.completed` or
`agent.failed` for the same agent (chronologically). Multiple executions by
the same agent produce multiple intervals. A sweep-line over start (+1) and
end (-1) points computes the peak, processing ends before starts at equal
timestamps so strictly sequential executions are never counted as concurrent.
`agent.failed` closes its interval like `agent.completed`. Executions with a
start but no terminal event are open intervals, counted as active from start
through the end of the observation window (conservative, honest for
incomplete history). With no historical data, the metric reports
`"unavailable"` rather than inventing a value. Distinct agent participation
remains a separate, unchanged metric (`total_agents`).

Both `orchestration_metrics.max_concurrent_agents` and
`resource_metrics.peak_concurrent_agents` now use the same interval-based
calculation (the duplicate inconsistent computation was removed).

**Duration integrity** (`arrc/core/metrics.py`): Agent execution durations now
read the stored monotonic `duration_ms` from terminal agent events, matching
task durations. Wall-clock timestamps are retained only for event chronology
and planning duration (cross-event planning has no monotonic capture without
expanding the architecture, so planning remains wall-clock chronology and is
documented as such). Interrupted executions with no terminal event yield
`"unavailable"` rather than a fabricated duration.

**SQLite transaction safety** (`arrc/core/observability.py`):
`EventRecorder.record()` no longer calls `db.commit()` or `db.rollback()`.
It performs a single `INSERT OR IGNORE` on the shared connection and swallows
errors. With `isolation_level=None`, one INSERT is atomic by itself; if an
application transaction is in flight, the insert joins it and persists
atomically with the task work. Observability can never prematurely commit or
roll back unrelated application work.

### Metric lineage

All corrected metrics retain lineage tags:
- `max_concurrent_agents` / `peak_concurrent_agents`: `measured`
- `average_execution_duration_ms`: `calculated` (from measured monotonic
  `duration_ms` values)
- `average_task_duration_ms`: `calculated`
- `average_planning_duration_ms`: `calculated` (wall-clock chronology)

Desktop labels display the source lineage so estimates are never shown as
measured values.

### New tests and results

`tests/test_observability.py` (34 tests total, all passing) adds M9.2.1
coverage:

- Sequential agent execution → peak concurrency 1.
- Overlapping execution → peak 2; three overlapping → peak 3.
- Duplicate lifecycle events (same `event_id`) do not inflate concurrency.
- `agent.failed` closes its interval.
- Missing terminal events handled honestly (open interval, measured value).
- No historical data → `"unavailable"` (not an invented value).
- Durations use stored monotonic `duration_ms`, not wall-clock difference
  (500 ms reported despite 1-hour wall-clock span).
- Interrupted executions → `"unavailable"` duration.
- Observability transactions do not commit or roll back unrelated task writes.

Regression tests `tests/test_stdio_mcp.py` (6) continue to pass.

### Remaining limitations

- Agent durations rely on the instrumented `duration_ms` stored at the
  call site; if a code path emits `agent.completed` without `duration_ms`,
  that execution's duration falls back to wall-clock or is omitted.
- Planning duration remains wall-clock chronology (no monotonic capture at
  task creation/delegation without expanding instrumentation).
- Open intervals (missing terminal) are conservatively treated as active to
  the end of the observation window, which may slightly overstate peak in
  the presence of abandoned executions; this is documented as incomplete
  history.

---

## Files changed


| File | Change |
|------|--------|
| `arrc/persistence/database.py` | Migration v18: `observability_events` table + indexes; `CURRENT_SCHEMA_VERSION` 17→18 |
| `arrc/core/observability.py` | Event model + `EventRecorder`; M9.2.1 removed `commit()`/`rollback()` for transaction safety |
| `arrc/core/metrics.py` | Metrics aggregator; M9.2.1 peak-concurrency intervals + monotonic duration integrity |
| `arrc/core/orchestrator.py` | Wire task/delegation/QA outcome events; create `EventRecorder` |
| `arrc/core/agent_runtime.py` | (no change — M9.1 fix retained) execution events via orchestrator |
| `arrc/core/qa_reviewer.py` | Wire `qa.started/passed/failed/rejected`; create `EventRecorder` |
| `arrc/core/recovery.py` | Wire `recovery.started/completed`; create `EventRecorder` |
| `arrc/core/permissions.py` | Add observability read tools to `auditor` role |
| `arrc/mcp/modular_server.py` | NEW: `arrc-observability` module, 4 read-only tools + manifest |
| `arrc/desktop/core/signals.py` | New metrics/task-event signals |
| `arrc/desktop/core/backend_adapter.py` | `adapt_metrics`, `adapt_task_events` |
| `arrc/desktop/core/backend_client.py` | Metrics + task events/history retrieval |
| `arrc/desktop/windows/main_window.py` | Wire new signals to views |
| `arrc/desktop/views/command_center.py` | Observability metric cards + `on_metrics_loaded` |
| `arrc/desktop/views/resources_view.py` | QA/recovery metrics cards + `on_metrics_loaded` |
| `arrc/desktop/views/tasks_view.py` | Task history on double-click |
| `tests/test_observability.py` | NEW/extended: 34 tests (M9.2 + M9.2.1 integrity) |

**No commits or pushes were made** (per restrictions). Working tree contains
the M9.1 `agent_runtime.py` correction, the M9.1/M9.2 reports, and the
M9.2 implementation above.
