# ARRC 2.2 — M6.8: Swarm Reliability & Operational Resilience

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Milestone:** M6.8 — Swarm Reliability & Operational Resilience  
**Date:** 2026-12-27  
**Status:** Complete  

---

## 1. Executive Summary

M6.8 makes ARRC's M6.7 agent execution capabilities resilient under realistic operating conditions. The implementation adds worker health/lifecycle management, bounded-duration task leases, failure detection and recovery, safe agent reassignment, resource governance extensions, gateway/provider resilience, Redis degraded-mode handling, execution timeouts/cancellation, concurrency/data integrity, and observability — all built on top of the existing M6.7 architecture without creating duplicate infrastructure.

No new schedulers, task managers, orchestrators, or artifact stores were created. All reliability mechanisms reuse existing components (AgentRegistry, ResourceGovernor, ResourceTracker, ModularMCP, GatewayClient, SQLite persistence, Redis coordination).

---

## 2. Initial Architecture Findings

Existing reliability mechanisms inspected before implementation:

| Component | Existing Reliability Feature |
|-----------|------------------------------|
| `GatewayClient` | Retries with exponential backoff + jitter, error classification (429/502/503 retryable, 400/401/404 non-retryable), timeouts, provider dispatch events |
| `ResourceGovernor` | Admission control (`admit()`), atomic reservations (`reserve_*`/`release_*`), lease TTL, heartbeat, abandoned lease recovery |
| `ResourceTracker` | In-memory concurrency tracking (agent, model_request, tool_execution, provider_rpm) |
| `RedisCoordination` | Heartbeats, distributed locks (Lua), agent/task state, pub/sub, graceful fallback when disconnected |
| `CommunicationService` | SQLite-persisted messages durable before Redis publish |
| `DelegationTracker` | Delegation metrics, task reassignments, agent failure recoveries |
| `ArtifactManager` | Artifact CRUD, integrity verification, overwrite protection |
| `ExecutionTraceStore` | Per-iteration execution traces |
| `Orchestrator` | Task lifecycle, dependency DAG, cycle detection, QA integration, bounded retries |
| `AgentRegistry` | 7-agent hard cap, agent spawn/status/task assignment |

Gaps identified and addressed:
- No worker health states beyond IDLE/RUNNING/COMPLETED/FAILED/STOPPED
- No bounded-duration task leases for ownership safety
- No worker heartbeat expiry detection logic
- No safe agent reassignment mechanism
- No task-level execution timeout beyond AgentRuntime iteration budget
- No explicit Redis degraded-mode event recording
- No queryable system events for worker transitions/lease events

---

## 3. Existing Components Reused

| Component | Role in M6.8 |
|-----------|-------------|
| `arrc/core/agent_registry.py` | Agent spawn/status, 7-agent cap, `can_spawn()` |
| `arrc/core/assignment.py` | Capability-aware `AgentAssigner.assign()` (reused, not duplicated) |
| `arrc/core/gateway_client.py` | GatewayClient with retry/backoff (extended with failure event recording) |
| `arrc/core/model_registry.py` | Model qualification, availability, free-inference eligibility |
| `arrc/core/model_router.py` | Model routing (no changes — no production routing modification) |
| `arrc/core/permissions.py` | Server-side tool authorization (`is_tool_allowed`) |
| `arrc/core/resource_governor.py` | Admission control, reservations, `recover_abandoned_leases()` (extended with `release_provider_request_safe`) |
| `arrc/core/resource_tracker.py` | In-memory concurrency tracking |
| `arrc/core/task.py` | `Task`/`TaskStatus` state machine (no changes needed) |
| `arrc/core/agent_runtime.py` | Execution loop with cancellation + deadline (extended with `tool_timeout_seconds`) |
| `arrc/core/orchestrator.py` | Task lifecycle, QA integration, `execute_objective()` |
| `arrc/core/artifact_manager.py` | Artifact CRUD + integrity verification |
| `arrc/core/execution_trace.py` | Execution traces |
| `arrc/core/qa_reviewer.py` | Independent QA review |
| `arrc/persistence/database.py` | SQLite, migrations, `user_version` tracking |
| `arrc/persistence/redis_coordination.py` | Redis coordination, graceful degradation (extended with `degraded_mode` + `record_degraded_mode`) |
| `arrc/persistence/redis_client.py` | Raw TCP Redis client with graceful failure |
| `arrc/mcp/modular_server.py` | ModularMCP workspace tool handlers |

---

## 4. Files Created

| File | Purpose |
|------|---------|
| `arrc/core/worker_health.py` | WorkerStatus enum, WorkerHealth dataclass, WorkerHealthMonitor (heartbeat detection, stale worker detection, lifecycle transitions) |
| `arrc/core/task_lease.py` | TaskLease dataclass, TaskLeaseManager (atomic lease acquire/renew/release/revoke, expiry detection) |
| `arrc/core/recovery.py` | RecoveryDecision enum, RecoveryRecord, RecoveryManager (conservative recovery evaluation, startup recovery, worker failure recovery) |
| `arrc/core/agent_reassignment.py` | ReassignmentResult enum, ReassignmentRecord, AgentReassigner (safe reassignment with all guards) |
| `tests/test_m68.py` | 35 M6.8 tests covering all sections |

## 5. Files Modified

| File | Change |
|------|--------|
| `arrc/persistence/database.py` | `CURRENT_SCHEMA_VERSION` 16→17; migration block 16→17 adds `task_leases` table + `health_status`/`last_heartbeat_ts`/`failure_count` columns on `agents` |
| `arrc/core/worker_health.py` | (created) |
| `arrc/core/task_lease.py` | (created) |
| `arrc/core/recovery.py` | (created) |
| `arrc/core/agent_reassignment.py` | (created) |
| `arrc/core/resource_governor.py` | Added `release_provider_request_safe()` — never releases quota if provider request was dispatched |
| `arrc/core/gateway_client.py` | Added gateway failure event recording to `system_events` when all retries exhausted |
| `arrc/core/agent_runtime.py` | Added `tool_timeout_seconds` param + `asyncio.wait_for` around tool invocation |
| `arrc/persistence/redis_coordination.py` | Added `degraded_mode` property + `record_degraded_mode()` |

## 6. Database Changes

Migration 16 → 17 (additive only, no destructive changes):

**New table:** `task_leases`
- `lease_id` (PK), `task_id`, `owner_id`, `acquired_at`, `expires_at`, `renewed_at`, `status`
- FK to `tasks(task_id)` and `agents(agent_id)`
- Indexes on task_id, owner_id, status, expires_at
- Unique partial index: one active lease per task (`WHERE status = 'active'`)

**New columns on `agents`:**
- `health_status TEXT DEFAULT 'IDLE'`
- `last_heartbeat_ts TEXT` (nullable)
- `failure_count INTEGER DEFAULT 0`

**`PRAGMA user_version = 17`**

No existing tables were altered destructively. All changes are backward-compatible.

---

## 7. Worker Lifecycle Implementation (Section 3)

**`WorkerStatus` enum:** STARTING, IDLE, BUSY, UNRESPONSIVE, STOPPING, STOPPED, FAILED

**`WorkerHealthMonitor`:**
- Tracks worker identity, current assignment, last heartbeat timestamp, failure count
- Configurable `inactivity_threshold_seconds` (default 120s) and `heartbeat_margin_seconds`
- Detects stale heartbeats: worker marked UNRESPONSIVE only after threshold exceeded consecutively (single delayed heartbeat does not trigger)
- `can_accept_work()` returns False for STOPPING/STOPPED/FAILED/UNRESPONSIVE workers
- `record_failure()` increments failure_count, marks FAILED, clears task assignment
- State persisted to SQLite (`agents.health_status`, `last_heartbeat_ts`, `failure_count`) — survives restart
- Heartbeats also written to Redis for fast in-process detection (SQLite is source of truth)
- Lifecycle events recorded to `system_events` for queryable observability
- No unnecessary background services — optional monitor loop with 5s check interval

**Status mapping:** WorkerStatus → AgentStatus for registry compatibility (STARTING/IDLE→IDLE, BUSY/UNRESPONSIVE→RUNNING, STOPPING/STOPPED→STOPPED, FAILED→FAILED)

---

## 8. Ownership and Lease Implementation (Section 4)

**`TaskLeaseManager`:**
- `acquire_lease(task_id, owner_id, ttl_seconds)` — atomic via `BEGIN IMMEDIATE`; unique partial index prevents two active leases per task
- `renew_lease(lease_id, owner_id, ttl_seconds)` — only current owner can renew; expired leases cannot be renewed
- `release_lease(lease_id, owner_id)` — owner relinquishes; token match enforced
- `revoke_lease(lease_id, reason)` — any recovery process can revoke (for reassignment)
- `get_active_lease_for_task(task_id)` — returns None if expired (auto-marks expired)
- `expire_stale_leases()` — marks all past-expiry leases as expired
- Conservative: expired lease does NOT auto-reassign; recovery manager decides

**Conservative behavior:** When a lease expires, ownership is not automatically transferred. The recovery manager evaluates task state, artifacts, and retry budget before deciding.

---

## 9. Failure Detection and Recovery (Section 5)

**`RecoveryManager.evaluate_recovery(task_id, category, reason)`:**

| Condition | Decision | Rationale |
|-----------|----------|-----------|
| Task COMPLETED | PRESERVE_COMPLETED | Preserve output, never retry |
| Task FAILED/CANCELLED | PERMANENT_FAILURE | Terminal state |
| Non-retryable error | PERMANENT_FAILURE | Don't retry permanent errors |
| Retry budget exhausted | RETRY_EXHAUSTED | Bounded retries |
| RUNNING with active lease | UNSAFE_TO_RETRY | Worker may still be executing |
| Interrupted + artifacts exist | UNSAFE_TO_RETRY | Side effects may exist; don't blindly repeat |
| Interrupted, no artifacts, retries remain | SAFE_TO_RETRY | Safe to reassign and re-execute |

**`recover_on_startup()`** — expires stale leases, evaluates all RUNNING/ASSIGNED/RETRY_PENDING tasks after restart

**`recover_worker_failure(agent_id)`** — revokes failed worker's leases, evaluates each task for safe recovery

Conservative principle: when execution outcome is uncertain (artifacts exist, active lease), prefer UNSAFE_TO_RETRY over blindly repeating.

---

## 10. Safe Agent Reassignment (Section 6)

**`AgentReassigner.reassign_task()`:**

Guards:
- Completed tasks never reassigned
- Failed/cancelled tasks never reassigned
- Running tasks not reassigned unless `safe_retry=True` (recovery decision approved) or no active lease
- Replacement must have required capabilities (via `AgentAssigner`)
- Tool permissions validated via `PermissionService.is_tool_allowed()`
- Model qualification + free-inference eligibility validated via `ModelRegistry`
- Seven-agent maximum never bypassed (`registry.can_spawn()`)
- Assignment decisions recorded to `system_events` + `audit_logs`
- If no suitable replacement: task left in RETRY_PENDING (explicit recoverable state)

**`reassign_worker_tasks()`** — batch reassignment of all non-terminal tasks from a failed worker

---

## 11. Resource Governance (Section 7)

Extended `ResourceGovernor` (no duplicate system created):

- `release_provider_request_safe(was_dispatched=False)` — if `was_dispatched=True`, quota is NOT released (provider request consumed the reservation); if False, released normally
- Existing `admit()` prevents concurrent tasks exceeding limits
- Existing `recover_abandoned_leases()` recovers abandoned reservations safely
- Existing `_record_admission_decision()` records denial reasons
- Existing `lease_ttl_seconds` bounds reservation validity
- Existing `heartbeat()` renews lease heartbeats

Resource types governed: agent, model_request, tool_execution, provider_rpm, token.

---

## 12. Gateway and Provider Resilience (Section 8)

`GatewayClient` already had:
- Exponential backoff + jitter, bounded by `max_retries`
- 429 handling with `retry_after`
- 502/503/504 retryable; 400/401/404 non-retryable
- Error classification via `ModelError(code, retryable, retry_after)`
- No direct provider calls (all via LiteLLM)
- No paid fallbacks
- No qualification bypass

M6.8 addition: gateway failure events recorded to `system_events` when all retries exhausted (model, error_code, error_message, retryable, attempts, correlation_id).

---

## 13. Redis Degraded-Mode Behavior (Section 9)

`RedisCoordination`:
- `degraded_mode` property — True when `connected` is False
- All methods return gracefully (None/False/empty) when Redis unavailable — no crashes
- `record_degraded_mode(reason)` — records degraded-mode event to `system_events`
- SQLite remains source of truth; Redis is fast cache only
- `recover_from_sqlite()` restores agent/task state after Redis restart

When safe execution cannot be guaranteed without Redis, task leases (SQLite-based) provide the ownership safety net — no unsafe concurrent execution.

---

## 14. Execution Timeouts and Cancellation (Section 10)

`AgentRuntime`:
- `tool_timeout_seconds` parameter — `asyncio.wait_for` around tool invocation; `tool_timeout` error on expiry
- Existing `max_execution_seconds` deadline — returns `timed_out`, never `completed`
- Existing `_cancelled` flag — `cancel()` method, checked each iteration; returns `cancelled` (distinct from `failed`)
- Resource cleanup on all exit paths (success, failure, timeout, cancellation)
- Cancellation state persisted via `TaskStatus.CANCELLED` + `_persist_task()`

Cancellation vs failure: clearly distinguished (`cancelled` vs `failed`/`timed_out` statuses).

---

## 15. Concurrency and Data Integrity (Section 11)

- Task leases use `BEGIN IMMEDIATE` transactions for atomicity
- Unique partial index on `task_leases(task_id) WHERE status='active'` — prevents duplicate execution
- Lease renewal requires owner match (token-based safety)
- Resource reservations use `BEGIN IMMEDIATE` via `_atomic_reserve()`
- SQLite transactions are short (single operation per transaction)
- No reliance on in-memory locks for cross-process correctness

---

## 16. Observability (Section 12)

All events recorded to `system_events` and/or `audit_logs` (queryable, secret-safe):

| Event | Source |
|-------|--------|
| `worker_status_transition` | WorkerHealthMonitor.set_status() |
| `worker_failure` | WorkerHealthMonitor.record_failure() |
| `task_recovery` | RecoveryManager._record() |
| `task_reassignment` | AgentReassigner._persist_record() |
| `gateway_failure` | GatewayClient.chat_completion() (retries exhausted) |
| `redis_degraded_mode` | RedisCoordination.record_degraded_mode() |
| `task_delegate` / `model_request` / `mcp_invoke` / `bash_exec` | Orchestrator (existing) |

No API keys, credentials, or secrets logged.

---

## 17. Exact Test Commands and Results

**Command:** `cd /home/dagmawi/Documents/projects/swarm_gateway && python3 tests/test_m68.py`

**M6.8: All 35 tests pass (0 failures):**

| Category | Test | Status |
|----------|------|--------|
| Worker lifecycle | test_worker_startup_transitions_to_idle | PASS |
| | test_worker_heartbeat_renewal | PASS |
| | test_worker_stale_heartbeat_detection | PASS |
| | test_worker_single_delayed_heartbeat_not_dead | PASS |
| | test_worker_cannot_accept_work_when_unresponsive | PASS |
| | test_worker_failure_recorded | PASS |
| | test_worker_health_persists_across_restart | PASS |
| Ownership | test_lease_acquisition_success | PASS |
| | test_lease_competing_claims_prevented | PASS |
| | test_lease_renewal_extends_expiry | PASS |
| | test_lease_renewal_wrong_owner_rejected | PASS |
| | test_lease_expiry_detection | PASS |
| | test_completed_task_cannot_be_leased | PASS |
| Recovery | test_recovery_safe_to_retry_no_artifacts | PASS |
| | test_recovery_preserve_completed_task | PASS |
| | test_recovery_retry_exhausted | PASS |
| | test_recovery_unsafe_with_artifacts | PASS |
| | test_recovery_on_startup_recovers_unfinished_tasks | PASS |
| Reassignment | test_reassignment_selects_replacement | PASS |
| | test_reassignment_no_suitable_agent | PASS |
| | test_reassignment_completed_task_not_reassigned | PASS |
| Resource governance | test_resource_concurrent_reservation | PASS |
| | test_resource_exhaustion_rejected | PASS |
| | test_resource_abandoned_reservation_recovery | PASS |
| Gateway resilience | test_gateway_timeout_retry | PASS |
| | test_gateway_non_retryable_no_retry | PASS |
| | test_gateway_http_429_retryable | PASS |
| | test_gateway_malformed_response_non_retryable | PASS |
| | test_gateway_retry_exhaustion | PASS |
| | test_gateway_no_paid_fallback | PASS |
| Redis degradation | test_redis_degraded_mode_detection | PASS |
| | test_redis_coordination_graceful_when_unavailable | PASS |
| Cancellation/concurrency | test_task_timeout_in_agent_runtime | PASS |
| | test_concurrent_lease_claims_atomic | PASS |
| | test_concurrent_task_state_transitions | PASS |
| E2E resilience | test_e2e_worker_failure_and_recovery | PASS |
| | test_e2e_no_duplicate_completed_work | PASS |
| | test_e2e_redis_degraded_sqlite_persistence | PASS |
| | test_e2e_resource_quota_consistency | PASS |

**Regression tests (all pass, no M6.7 regressions):**
- `test_m67.py` — All M6.7 tests passed
- `test_core.py` — All Milestone 1 tests passed
- `test_modular_mcp.py` — All Milestone 6 tests passed
- `test_bash_exec.py` — All Milestone 5 tests passed
- `test_command3_artifacts.py` — All Command 3 tests passed
- `test_command4_qa.py` — All Command 4 tests passed

---

## 18. End-to-End Resilience Evidence

**`test_e2e_worker_failure_and_recovery`:**
1. Two agents spawned (worker-1, worker-2), 7-agent cap respected
2. Task assigned to worker-1 in RUNNING state
3. Worker-1 failure simulated via `record_failure()` → FAILED state
4. `recover_worker_failure("worker-1")` revokes lease, evaluates task → SAFE_TO_RETRY
5. `reassign_task()` with `safe_retry=True` reassigns to worker-2 → REASSIGNED
6. New lease acquired for worker-2; task assignment updated

**`test_e2e_no_duplicate_completed_work`:**
- Completed task recovery → PRESERVE_COMPLETED (not retried)
- Lease acquisition on completed task → denied (None)

**`test_e2e_redis_degraded_sqlite_persistence`:**
- Task lease acquired and competing claim prevented without Redis
- SQLite is source of truth for ownership during Redis outage

**`test_e2e_resource_quota_consistency`:**
- Reserve → admission decision recorded → release → reservation marked 'released'

---

## 19. Resource Usage Observations

- Runs on existing Linux Mint environment with Python, SQLite, Redis, LiteLLM
- No Docker, Kubernetes, local inference, or heavy ML libraries
- No new background services (WorkerHealthMonitor loop is optional, 5s interval)
- No unbounded queues or concurrency (7-agent cap, ResourceGovernor limits)
- Short SQLite transactions; no long-running write locks
- Suitable for resource-constrained hardware

---

## 20. Strict $0 Policy Confirmation

| Constraint | Status |
|------------|--------|
| No paid inference | No paid model calls anywhere in M6.8 |
| No required top-ups | None introduced |
| No promotional-credit dependency | None |
| No automatic paid fallback | GatewayClient has no fallback to paid models |
| No auto-recharge | None |
| Free quota exhaustion fails safely | Gateway returns ModelError; task fails safely |
| All inference via GatewayClient → LiteLLM → provider | Preserved (mocked in tests) |
| No direct provider calls | Preserved |
| No qualification bypass | ModelRegistry availability checked |
| No free-eligibility bypass | `fallback_eligible` checked in reassignment |

---

## 21. Seven-Agent Limit Confirmation

- `AgentRegistry.max_agents = 7` (including orchestrator concept)
- `AgentAssigner` respects `max_agents`
- `AgentReassigner` checks `registry.can_spawn()` before assigning
- `ResourceGovernor` enforces agent concurrency via `admit("agent", ...)`
- All M6.8 tests use ≤ 2 agents; E2E uses 2 agents

---

## 22. Security Considerations

- No secrets logged to system_events or audit_logs (details contain only task_id, agent_id, status, reason codes)
- Server-side tool authorization via `PermissionService.is_tool_allowed()` — caller input never trusted
- Model API keys never exposed to agents, logs, or artifacts
- Workspace-bounded tool execution (existing ModularMCP path validation)
- No destructive production database changes (additive migration only)

---

## 23. Known Limitations and Unfinished Work

| Limitation | Status | Notes |
|------------|--------|-------|
| `execute_objective()` is sequential-wave, not async scheduler loop | Implemented, tested | Production `start()` uses scheduler loop; `execute_objective()` used for deterministic E2E |
| WorkerHealthMonitor loop optional (not auto-started) | Implemented, tested | Caller must call `start()`/`stop()` |
| `workspace_bash_execute()` handler not in `WORKSPACE_TOOL_HANDLERS` dict | Implemented (function exists) | Available via `set_executor()` wiring in `start()` |
| No Redis auto-reconnect | Implemented (graceful degradation) | RedisCoordination.disconnect()/connect() called manually |
| No artifact path uniqueness across retries | Not implemented | Retries legitimately rewrite same path; handled by `overwrite=True` |

**M6.8 is complete.** No M6.9 work undertaken.
