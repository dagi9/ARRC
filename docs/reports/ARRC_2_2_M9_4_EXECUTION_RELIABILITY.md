# ARRC 2.2 — M9.4: Execution Reliability & Failure Recovery

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`
**GitHub:** https://github.com/dagi9/ARRC
**Branch:** `main`
**Version:** 2.2.0
**Milestone:** M9.4 (scope M9.4.1 through M9.4.6)
**Phase:** M9 — Operational Intelligence & Real-World Agent Performance
**Date:** 2026-12-29

---

## Final verdict

**EXECUTION RELIABILITY IMPLEMENTED.**

ARRC now detects failures, classifies them consistently, applies bounded
recovery strategies, preserves completed work, and resumes interrupted
workflows after restart. Failures are handled without endless retries or
silent misreporting.

Architectural constraints preserved: seven-agent cap (including orchestrator),
existing agent roles, existing PermissionService, existing ResourceGovernor,
existing EventRecorder, existing MetricsAggregator, existing task/subtask
lifecycle, existing Kilo stdio MCP ownership. No paid providers, no paid
fallback, no second orchestrator/MCP server, no Docker/Kubernetes, no
architecture rewrite.

Builds directly on M9.3 (intelligent orchestration) and M9.2/M9.2.1
(observability with measured/calculated/unavailable lineage).

---

## A. Executive summary

M9.4 engineers a resilient execution and recovery system for ARRC. The
objective is reliable task completion, not endless retries. When a failure
occurs, ARRC:

1. **Detects** it and classifies it into one of six categories (agent,
   execution, provider, dependency, infrastructure, quality).
2. **Decides** a bounded recovery action (RETRY / REASSIGN / RESUME /
   REPLAN / WAIT / ESCALATE / FAIL) based on retryability, severity, and
   resource constraints.
3. **Preserves** completed artifacts and execution history.
4. **Resumes** from validated checkpoints after restart.
5. **Reports** every decision observably.

92 tests pass across M9.3 + M9.4 + M9.2 observability + MCP regression.
All failure-injection tests use mocked failures (clearly distinguished from
real infrastructure failure testing).

---

## B. Failure classification architecture (M9.4.1)

New file: `arrc/core/failure_classifier.py`.

### `FailureClassifier`

Deterministic, rule-based classification (no model inference, $0 policy
preserved). Classifies raw exceptions, provider errors, agent failures,
execution failures, dependency failures, infrastructure failures, and quality
failures into a `FailureRecord` containing:

| Field | Meaning |
|-------|---------|
| failure_id | Unique identifier |
| task_id / subtask_id / agent_id | Scope of failure |
| failure_category | AGENT / EXECUTION / PROVIDER / DEPENDENCY / INFRASTRUCTURE / QUALITY |
| failure_code | Specific code (e.g. `timeout`, `rate_limit`, `agent_crash`) |
| severity | LOW / MEDIUM / HIGH / CRITICAL |
| retryability | RETRYABLE / RECOVERABLE_WITH_ALTERNATIVE / PERMANENT / UNKNOWN |
| correlation_id | Trace key |
| details | Secret-redacted, bounded (<2000 chars) diagnostic |
| timestamp | Wall-clock ISO-8601 |

### Classification rules (representative)

| Failure | Category | Code | Retryability | Severity |
|---------|----------|------|--------------|----------|
| Provider 429 rate limit | PROVIDER | rate_limit | RETRYABLE | HIGH |
| Provider 504 timeout | PROVIDER | timeout | RETRYABLE | HIGH |
| Provider 401 auth failure | PROVIDER | authentication_failure | PERMANENT | CRITICAL |
| Provider 400 bad request | PROVIDER | bad_request | PERMANENT | HIGH |
| Agent crash | AGENT | agent_crash | RECOVERABLE_WITH_ALTERNATIVE | HIGH |
| Agent invalid output | AGENT | invalid_output | RECOVERABLE_WITH_ALTERNATIVE | MEDIUM |
| Tool/command failure | EXECUTION | tool_invocation_failure | RECOVERABLE_WITH_ALTERNATIVE | MEDIUM |
| Permission denial | EXECUTION | permission_denied | PERMANENT | HIGH |
| Workspace violation | EXECUTION | workspace_violation | PERMANENT | CRITICAL |
| Prerequisite failed | DEPENDENCY | prerequisite_task_failed | RECOVERABLE_WITH_ALTERNATIVE | HIGH |
| QA rejection | QUALITY | qa_rejected | RECOVERABLE_WITH_ALTERNATIVE | MEDIUM |
| Redis/LiteLLM/SQLite down | INFRASTRUCTURE | * | RETRYABLE | CRITICAL |

### Secret-free diagnostics

`_sanitize_details` redacts `nvapi_*`, `rc_live_*`, `sk-*`, `AIza*`, and
`Bearer *` patterns, and bounds all payloads to 2000 chars. No API keys or
full provider error bodies are stored.

Transient failures are RETRYABLE; permanent failures (auth, validation) are
PERMANENT and are never automatically retried. UNKNOWN defaults to
conservative (no blind retry).

---

## C. Recovery policy (M9.4.2)

New file: `arrc/core/recovery_policy.py`.

### `RecoveryPolicyEngine`

Maps a `FailureRecord` + retry count to a `RecoveryDecisionResult` with
action, decision, reason, retry count, backoff, and retries remaining.

### `RecoveryAction`

`RETRY`, `REASSIGN`, `RESUME`, `REPLAN`, `WAIT`, `ESCALATE`, `FAIL`.

### Retryability → action mapping

| Retryability / category | Action | Decision |
|-------------------------|--------|----------|
| PERMANENT | FAIL | PERMANENT_FAILURE |
| UNKNOWN | ESCALATE | UNSAFE_TO_RETRY |
| Retry budget exhausted | FAIL | RETRY_EXHAUSTED |
| INFRASTRUCTURE | WAIT (bounded backoff) | SAFE_TO_RETRY |
| PROVIDER transient (rate_limit/timeout/unavailable) | RETRY (backoff) | SAFE_TO_RETRY |
| Agent crash/invalid_output/unavailable | REASSIGN (if agent+resource available) | SAFE_TO_RETRY |
| DEPENDENCY / QUALITY | REPLAN | SAFE_TO_RETRY |
| EXECUTION | REASSIGN (avoid repeating side effects) | SAFE_TO_RETRY |

### Bounded retry & exponential backoff

- `max_attempts` default 3 (configurable via `RetryPolicy`).
- `backoff = base * 2^retry_count`, capped at `backoff_max` (default 60s).
- Retry budget enforced: `retry_count >= max_attempts` → RETRY_EXHAUSTED.
- Permanent errors never retried, regardless of budget.
- No retry storms: infrastructure failures WAIT with backoff rather than
  immediate retry.
- No retry of completed/cancelled tasks.
- Concurrent recovery of the same task prevented via an in-memory guard
  (cross-process safety via the existing lease system).

### `RetryPolicy`

Bounded configuration: `max_attempts`, `backoff_base_seconds`,
`backoff_max_seconds`, `retryable_codes`, `reassign_codes`.

---

## D. Retry behavior

Verified by tests:
- Retryable provider error → RETRY with positive backoff, retries_remaining decrements.
- Permanent error → FAIL, retries_remaining = 0.
- Retry limit exceeded → RETRY_EXHAUSTED.
- Exponential backoff monotonic and capped (1s → 2s → 4s ... capped at 30s for provider, 60s for infra).
- Unknown failure → ESCALATE / UNSAFE_TO_RETRY (not blindly retried).

---

## E. Reassignment strategy (M9.4.3)

New file: `arrc/core/reassignment_manager.py`.

### `ReassignmentManager`

When an agent fails, evaluates whether work can continue and safely
reassigns to another qualified existing agent.

### Evaluation steps

1. **Concurrency guard** — never reassign the same subtask twice at once.
2. **Task completion check** — if QA passed, reassignment NOT required.
3. **Artifact & history preservation** — gathers completed artifacts and
   execution history from SQLite.
4. **Permanent failure check** — permanent failures are not reassigned.
5. **Agent cap check** — refuses if at the 7-agent cap.
6. **ResourceGovernor check** — refuses if resources unavailable.
7. **Qualified agent selection** — reuses an existing idle qualified agent
   (via `AgentAssigner.select_existing_agent`) before spawning.
8. **Capability & permission check** — role must be authorized for required
   tools via `PermissionService` (server-side, never bypassed).
9. **File-ownership coordination** — via `DelegationPlanner.owners()`;
   conflicting concurrent writes prevent reassignment (work serialized).

### Preserved across reassignment

Parent task identity, subtask identity, correlation ID, completed artifacts,
acceptance criteria, execution history.

### Decisions

`REASSIGN`, `NO_QUALIFIED_AGENT`, `RESOURCE_DENIED`, `UNSAFE_CONCURRENT`,
`NOT_REQUIRED`, `CONTINUE_SAME`.

---

## F. Checkpoint architecture (M9.4.4)

Migration v20: new `task_checkpoints` table (additive, preserves existing
data; `CURRENT_SCHEMA_VERSION` 19→20).

New file: `arrc/core/checkpoint_manager.py`.

### `CheckpointRecord`

| Field | Meaning |
|-------|---------|
| checkpoint_id | Unique |
| task_id / subtask_id | Scope |
| correlation_id | Trace key |
| checkpoint_stage | planning / delegation / execution / qa / finalizing |
| task_state / subtask_state | JSON state |
| completed_workstreams | JSON list |
| dependency_completion_state | JSON map |
| artifact_references | JSON list |
| assigned_agent_id | Owner |
| recovery_attempt_count | Int |
| created_at / valid_until | Timestamps |

### Guarantees

- Atomic writes (single `INSERT OR IGNORE` per checkpoint).
- Stale checkpoints never overwrite newer state (each call writes a new
  row keyed by unique `checkpoint_id`; restoration picks latest valid by
  `created_at`).
- Consistency validated before resume: task exists, correlation_id matches,
  task not terminal.
- No sensitive prompt content stored (state JSON is structural only).
- `find_resumable_tasks()` identifies interruptible tasks after restart
  without blindly replaying completed operations.
- Does not claim exactly-once execution; prefers idempotent recovery +
  explicit duplicate detection.

---

## G. Restart recovery behavior

`RecoveryManager.recover_on_startup()` (existing, M6.8/M9.2) expires stale
leases, finds RUNNING/ASSIGNED/retry_pending tasks, and evaluates each via
`evaluate_recovery()`. Tasks with active leases are left alone (worker may
still be alive); tasks with expired leases and no artifacts are SAFE_TO_RETRY;
tasks with persisted artifacts are UNSAFE_TO_RETRY (side effects may exist).
Completed tasks are PRESERVE_COMPLETED (never retried).

`CheckpointManager.find_resumable_tasks()` complements this by finding
tasks with valid checkpoints that can safely resume from their last stage.

---

## H. Infrastructure resilience (M9.4.5)

New file: `arrc/core/infrastructure_resilience.py`.

### `InfrastructureResilienceManager`

Health-aware behavior on top of `GatewayClient` (LiteLLM → NVIDIA NIM):

- **Bounded health probing** — cooldown between probes (default 30s); cached
  snapshot returned within cooldown; no repeated probing of healthy services.
- **Health states** — HEALTHY / DEGRADED / UNAVAILABLE / UNKNOWN.
- **No service restarts** — RuntimeSupervisor owns Redis/LiteLLM lifecycle;
  this manager only observes and guides degradation.
- **No paid provider switch** — only the configured free NIM model is used.
- **No secret exposure** — error messages sanitized (`_sanitize` redacts
  API keys/tokens).
- **Distinguishes startup failures from temporary request failures** —
  health probe vs. per-request error classification.

### `should_retry_request`

Decides retry + backoff for provider requests:
- Permanent errors (auth, bad request) → no retry.
- Budget exhausted → no retry.
- Provider unavailable → wait with longer backoff, retry if budget remains.
- Otherwise → retry with exponential backoff if budget remains.

### `classify_infrastructure_error`

Classifies Redis/SQLite/LiteLLM/gateway errors into safe diagnostic dicts
without exposing secrets.

---

## I. Observability integration

All recovery components emit events via the existing M9.2 `EventRecorder`
(best-effort, never breaks execution, secret-redacted, bounded metadata).
Every event carries `correlation_id` for end-to-end traceability.

| Event | Source | When |
|-------|--------|------|
| recovery.started | RecoveryManager / RecoveryPolicyEngine | Recovery evaluation begins |
| recovery.completed | RecoveryManager | Decision recorded |
| checkpoint.created | CheckpointManager | Checkpoint persisted |
| checkpoint.restored | CheckpointManager | Valid checkpoint restored |
| infrastructure.health_probed | InfrastructureResilienceManager | Provider health probed |
| agent.selection_completed | ReassignmentManager | Agent reassigned |
| task.assessed / orchestration.* / delegation.* | M9.3 | Assessment, strategy, delegation |

Recovery attempts are recorded via `system_events` + `audit_logs` (existing
tables) and are **not** counted as separate successful parent tasks.

---

## J. Desktop and MCP integration

M9.4 reuses existing Desktop modules (no new dashboard):

- **Command Center** — existing M9.2 metric cards now reflect recovery
  workflows (task success rate, QA approval rate, recovery attempts).
- **Tasks View** — double-click fetches lifecycle history including recovery
  and checkpoint events via `get_task_history`.
- **Agents View** — agent stats + workload via `get_agent_stats`.
- **Resources View** — QA/recovery metric cards.
- **Audit Center** — existing system_events/audit_logs table includes
  recovery events (task_recovery) and checkpoint events.

MCP (existing ModularMCP, `arrc-observability` module, no new server):
read-only tools `orchestration.get_task_assessment`,
`get_orchestration_plan`, `get_subtask_assignments` plus the M9.2
observability tools. All permission-gated (`observability:read`, `auditor`
role); no write/delete/exec; no unrestricted DB access. MCP diagnostics
cannot bypass `PermissionService`.

---

## K. Test scenarios and results (M9.4.6)

All tests use **mocked failure injection** (clearly distinguished from real
infrastructure failure testing). Real SQLite used for persistence. Run under
plain pytest via `asyncio.run()`.

| Scenario | Description | Result |
|----------|-------------|--------|
| A | Agent crashes during execution | Reassigned to qualified agent |
| B | Agent returns invalid output | RECOVERABLE_WITH_ALTERNATIVE → replan/reassign |
| C | Tool execution fails | RECOVERABLE_WITH_ALTERNATIVE |
| D | Model provider times out | RETRYABLE, retries with backoff |
| E | Provider rate-limit (429) | RETRYABLE, bounded backoff |
| F | Redis temporarily unavailable | RETRYABLE infrastructure |
| G | LiteLLM unavailable | RETRYABLE infrastructure, WAIT action |
| H | QA rejects artifact | RECOVERABLE_WITH_ALTERNATIVE → REPLAN |
| I | Dependency fails | RECOVERABLE_WITH_ALTERNATIVE → REPLAN |
| J | Application restart during task | Resumable tasks identified via checkpoints |
| K | ResourceGovernor denies assignment | RESOURCE_DENIED |
| L | Recovery attempts exceed limits | RETRY_EXHAUSTED → FAIL |

Additional test coverage: failure classification (all categories), retryability
decisions, exponential backoff (monotonic + capped), retry limits,
cancellation-aware retries, duplicate recovery prevention (concurrency guard),
agent reassignment, capability validation, checkpoint persistence/restoration,
stale checkpoint rejection (correlation mismatch, terminal task), latest
checkpoint wins, interrupted task recovery, provider/infrastructure errors,
recovery observability events, migration v20 safety.

```
tests/test_m94.py:          34 passed
tests/test_m93.py:          22 passed
tests/test_observability.py: 30 passed
tests/test_stdio_mcp.py:     6 passed
---------------------------------------------------------------
Total:                     92 passed
```

`tests/test_core.py` async tests remain unrunnable without pytest-asyncio
(pre-existing limitation, not introduced by M9.4).

---

## L. Reliability measurements

Measurements are deterministic code behavior; no live provider inference was
run for M9.4 because M9.1 established that the configured free provider
(NIM via LiteLLM) fails on multi-turn tool loops (`bad_request`,
non-retryable). Reliability is validated via deterministic tests, not
provider-dependent runtime measurement.

| Measurement | Value | Basis |
|-------------|-------|-------|
| Max retry attempts | 3 | RetryPolicy default |
| Backoff base | 1.0 s | RetryPolicy default |
| Backoff cap | 60 s (infra) / 30 s (provider) | RetryPolicy default |
| Health probe cooldown | 30 s | InfrastructureResilienceManager default |
| Agent cap | 7 | Existing constraint |
| Test scenarios passing | 34/34 | M9.4 test suite |
| Full regression passing | 92/92 | M9.3+M9.4+M9.2+MCP |

No CPU/memory load testing performed (avoid unnecessary load on dev machine;
Intel Celeron N4120, 8 GB RAM per ARCHITECTURE.md).

---

## M. Known limitations

1. **Live multi-agent end-to-end reliability benchmark** not executed because
   the configured free provider (NIM via LiteLLM) returns non-retryable
   `bad_request` on multi-turn tool loops (M9.1 finding). Recovery code paths
   are validated deterministically; provider-dependent completion is not
   claimed.
2. **Async test suite** (`test_core.py` et al.) cannot run without
   `pytest-asyncio` (pre-existing limitation).
3. **Agent accumulation** toward the 7-agent cap (pre-existing, M9.1). M9.4
   reassignment reuses idle agents but does not remove idle agents from the
   registry.
4. **Model catalog** (`config/models.yaml`) not auto-loaded at project root
   (pre-existing configuration gap).
5. **File-ownership conflict prevention** is in-memory per orchestrator
   instance; ownership re-derived after restart (acceptable within a single
   orchestration run).
6. **Checkpoint state JSON is structural only** — no prompt content stored;
   resumption re-derives context from persisted task/subtask state.

---

## N. Remaining technical debt

- `test_pse.py` and other pre-existing async tests unrunnable without
  `pytest-asyncio` (out of M9.4 scope).
- Agent accumulation toward the 7-agent cap (pre-existing).
- Model catalog not auto-loaded (pre-existing).
- Desktop views could be enhanced with dedicated recovery-status columns;
  currently exposed via event history + metrics (compatible, not rewritten).

---

## O. Files changed

| File | Change |
|------|--------|
| `arrc/persistence/database.py` | Migration v20: `task_checkpoints` table + indexes; `CURRENT_SCHEMA_VERSION` 19→20; `PRAGMA foreign_keys=ON` |
| `arrc/core/failure_classifier.py` | NEW: FailureClassifier + FailureRecord (M9.4.1) |
| `arrc/core/recovery_policy.py` | NEW: RecoveryPolicyEngine + RecoveryAction + RetryPolicy (M9.4.2) |
| `arrc/core/reassignment_manager.py` | NEW: ReassignmentManager (M9.4.3) |
| `arrc/core/checkpoint_manager.py` | NEW: CheckpointManager (M9.4.4) |
| `arrc/core/infrastructure_resilience.py` | NEW: InfrastructureResilienceManager (M9.4.5) |
| `tests/test_m94.py` | NEW: 34 M9.4 reliability tests |
| `tests/test_observability.py` | Updated migration tests for v20 + checkpoint table |
| `tests/test_m93.py` | Updated migration test for v20 + checkpoint table |

**No commits or pushes were made** (per restrictions). Working tree contains
M9.1/M9.2/M9.2.1/M9.3 changes plus the M9.4 implementation above.
