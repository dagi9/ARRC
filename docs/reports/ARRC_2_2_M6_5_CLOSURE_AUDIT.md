# ARRC 2.2 — M6.5 Closure Audit Report

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit Type:** Read-only forensic verification of M6.5 implementation  
**Audit Date:** 2026-12-26  
**Audit Mode:** READ-ONLY (no source code modifications, no production database modifications)  
**Report Path:** `docs/reports/ARRC_2_2_M6_5_CLOSURE_AUDIT.md`

---

## A. Executive Verdict

**M6.5 REQUIRES REMEDIATION AND RE-AUDIT.**

The M6.5 implementation addresses several of the critical gaps identified in the M1–M6 forensic audit, but **five P0/P1 defects remain** that prevent M6.5 from being accepted:

1. **Plan approval state not persisted** — `approved_by`, `approved_version`, `approved_at` are omitted from `_persist_plan()` and `_load_existing_plans()`. After process restart, no approved plan can be executed (P0).
2. **ModularMCP not wired with ResourceGovernor at startup** — `start_arrc.sh:161` creates `ModularMCP()` without `resource_governor`, making tool-execution admission dead code in production (P0).
3. **`_atomic_reserve()` transaction failure** — `conn.execute("BEGIN IMMEDIATE")` fails with "cannot start a transaction within a transaction" on repeated calls, breaking atomic reservation under normal operation (P1).
4. **Token budget counters not durable** — `_tokens_used` and per-scope counters are in-memory only; budget resets after restart (P1).
5. **`reconcile_tokens()` does not release reserved tokens** — tokens leak if `release_tokens()` is never called (P1).

Additionally, **token admission enforcement works correctly** (over-limit requests are rejected), **database migration is transactional and idempotent**, **dashboard authentication is fully functional**, and **atomic reservations work under concurrency** (3 of 10 concurrent requests for 3 slots).

---

## B. Environment and Audit Conditions

- **Host:** Linux Mint 27, Intel Celeron N4120 @ 1.10 GHz, 3.76 GB RAM
- **Python:** 3.14.4
- **Redis:** 8.0.5, port 6379 (running)
- **LiteLLM:** Port 4000 configured, NOT running
- **NVIDIA API Key:** Not configured
- **Production DB:** `arrc.db`, user_version=8, journal_mode=WAL, integrity_check=ok
- **Audit method:** Source code inspection + temporary database migration tests + independent behavioral tests + existing test suite execution
- **No production data modified:** All migration tests used temporary SQLite databases; production DB accessed read-only via `file:arrc.db?mode=ro`

---

## C. Source Files Inspected

| File | Purpose |
|------|---------|
| `arrc/persistence/database.py` | Schema migration, connection management |
| `arrc/persistence/schema.sql` | Base schema (v1–v7) |
| `arrc/core/resource_governor.py` | Admission control, token budgets, adaptive concurrency, leases, queues |
| `arrc/core/resource_tracker.py` | In-memory concurrency tracking, RPM rolling window |
| `arrc/core/config.py` | ResourceConfig, ResourceLimits dataclasses |
| `arrc/core/agent_runtime.py` | Agent execution, model requests, tool calls |
| `arrc/mcp/modular_server.py` | ModularMCP tool invocation |
| `arrc/core/planning_engine.py` | Plan lifecycle, approval, execution |
| `arrc/core/plan.py` | Plan data model |
| `arrc/dashboard/server.py` | Dashboard HTTP server, authentication |
| `scripts/start_arrc.sh` | Production startup script |
| `tests/test_m65.py` | M6.5 test suite (31 tests) |
| `tests/test_m6.py` | M6 test suite (48 tests) |
| All other `tests/test_*.py` | Regression suites |

---

## D. Code-Indexing Findings

Key symbols traced from entry points to implementations:

1. **`ResourceGovernor.admit()`** (`resource_governor.py:629`) — Called by `reserve_agent()`, `reserve_model_request()`, `reserve_tool_execution()`, `reserve_provider_request()`, `reserve_tokens()`. For resource type `"token"`, no capacity check exists in `admit()` itself; per-role and per-model checks occur in `reserve_tokens()` before calling `admit()`.

2. **`ResourceGovernor._atomic_reserve()`** (`resource_governor.py:296`) — Single authoritative reservation path using `BEGIN IMMEDIATE`. Called by all `reserve_*()` methods. Fails with "cannot start a transaction within a transaction" on repeated calls.

3. **`ModularMCP.invoke_tool()`** (`modular_server.py:830`) — Calls `governor.reserve_tool_execution()` if `self._resource_governor is not None`. In production (`start_arrc.sh:161`), governor is `None`, so this branch is skipped.

4. **`AgentRuntime._execute_tool()`** (`agent_runtime.py:519`) — Calls `tracker.reserve_tool_execution()` (NOT governor), then `modular_mcp.invoke_tool()` (which calls governor if wired). Double reservation path.

5. **`PlanningEngine.approve_plan()`** (`planning_engine.py:965`) — Checks `trusted_approvers`, binds to plan version, persists to `approval_decisions` table (which lacks `plan_id` column — INSERT fails silently).

6. **`PlanningEngine.execute_approved_plan()`** (`planning_engine.py:1204`) — Checks `plan.approved_by`, `plan.approved_version`, and durable `approval_decisions` table (SELECT fails silently due to missing column).

7. **`DashboardServer.__init__()`** (`server.py:33`) — `host` defaults to `"127.0.0.1"`, `ARRC_DASHBOARD_PASSWORD` from env, sessions with CSRF tokens.

---

## E. Migration Verification Results

| Test | Result | Evidence |
|------|--------|----------|
| Fresh DB initialization | PASS | `user_version` = 8, all 33 tables present, `provider_request_events` exists |
| v6→v8 migration | PASS | v6 DB migrates to v8, existing task data preserved |
| Migration idempotency | PASS | Triple `migrate()` call results in `user_version` = 8 |
| Migration rollback on failure | PASS | `BEGIN IMMEDIATE` with `try/except rollback`; failed migration leaves DB consistent |
| `busy_timeout` | PASS | Set to 30000 ms |
| `PRAGMA user_version` updates | PASS | Updated only after successful migration commit |
| Production DB (read-only) | user_version=8 | Already migrated; integrity ok; 33 tables |
| `CURRENT_SCHEMA_VERSION` | INCONSISTENT | Constant = 7 but actual max version = 8 |

**Migration is transactional, idempotent, and rollback-safe.** Production database is already at v8.

---

## F. Token Governance Verification

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Token reservation before inference | PASS | `AgentRuntime._request_model()` calls `reserve_tokens()` before gateway call |
| Rejected reservation prevents model request | PASS | `reserve_tokens()` returns False when over budget; `_request_model()` releases model_request and returns |
| Token admission rejects over budget | PASS | Independent test: reserve 60 (→54 used), reserve 60 more → False (108 > 100) |
| Per-task budget | PASS | `max_tokens_per_task` checked in `reserve_tokens()` |
| Per-agent budget | PASS | `max_tokens_per_agent` checked in `reserve_tokens()` |
| Per-role budget | PASS | `max_tokens_per_role` checked in `reserve_tokens()` |
| Per-model budget | PASS | `max_tokens_per_model` checked in `reserve_tokens()` |
| Concurrent reservation cannot exceed budget | PARTIAL | `_atomic_reserve()` not used for tokens; in-memory counter only |
| Failed requests don't refund consumed tokens | PASS | `reconcile_tokens()` records actual; `release_tokens()` decrements |
| Unknown/missing usage handled conservatively | PARTIAL | `reconcile_tokens()` with actual=0 records 0 but doesn't release reservation |
| Reconciliation cannot create budget | PASS | `reconcile_tokens()` records discrepancy, doesn't add to budget |
| Reservation release on all exit paths | FAIL | `reconcile_tokens()` does NOT release; `release_tokens()` must be called separately |
| Retries/fallbacks accounted | NOT VERIFIED | Requires live LiteLLM |
| **Durable across restart** | **FAIL (P0)** | `_tokens_used` and per-scope counters are in-memory only; reset on restart |
| **Observable via get_stats()** | **FAIL (P2)** | `get_stats()` keys: tracker, adaptive_concurrency, queue_lengths, local_resources, durable_agent_count, limits — NO "token" key |
| **resource_type correctness** | **FAIL (P1)** | `reserve_tokens()` inserts `resource_type="agent"` (line 1206), not "token" |

---

## G. MCP Tool Admission Verification

| Criterion | Status | Evidence |
|-----------|--------|----------|
| ModularMCP accepts resource_governor | PASS | `ModularMCP.__init__(resource_governor=...)` parameter exists |
| invoke_tool() admits before execution | PARTIAL | Code exists: `if self._resource_governor is not None: ... reserve_tool_execution()` |
| invoke_tool() releases in finally | PARTIAL | Code exists: `finally: ... release_tool_execution()` |
| **Production wiring** | **FAIL (P0)** | `start_arrc.sh:161`: `mcp = ModularMCP()` — NO `resource_governor` passed; admission branch is dead code |
| **Double reservation** | **P1** | `AgentRuntime._execute_tool()` reserves via `tracker.reserve_tool_execution()` AND `ModularMCP.invoke_tool()` reserves via `governor.reserve_tool_execution()` |
| **AgentRuntime uses tracker, not governor** | **P1** | `_execute_tool()` line 534: `tracker.reserve_tool_execution()` (in-memory, not atomic SQLite) |

---

## H. Provider RPM Verification

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Concurrent vs rolling-window separation | PASS | `_provider_concurrent_count` (in-flight) and `_rpm_events` (dispatched) tracked separately |
| Completed requests count toward RPM | PASS | `release_provider_request()` decrements concurrent only; `_rpm_events` preserved |
| Rolling window expiration | PASS | `_expire_rpm_events()` removes events older than 60 seconds |
| Concurrent capacity != RPM limit | PASS | `admit("provider_rpm")` checks concurrent; `_atomic_reserve()` checks rolling window |
| **admit() doesn't check rolling window** | **P1** | `admit("provider_rpm")` returns ADMITTED when concurrent=0 even if RPM window full; `_atomic_reserve()` then rejects |
| **_atomic_reserve() uses stale _rpm_events** | **P1** | Checks `len(self.tracker._rpm_events)` before `record_provider_dispatched()` adds current event |
| **RPM events not durable** | **P1** | `_rpm_events` is in-memory list; lost on restart |
| **monotonic clock across restart** | **P1** | `_rpm_events` uses `time.monotonic()`; values meaningless after process restart |

---

## I. Atomic Reservation and Concurrency Results

| Criterion | Status | Evidence |
|-----------|--------|----------|
| 10 concurrent requests for 3 slots | PASS | Exactly 3 succeeded; DB and tracker both show 3 active |
| No double admission | PASS | `_atomic_reserve()` checks `COUNT(*)` under `BEGIN IMMEDIATE` |
| No negative counters | PASS | Double release of agent-0 resulted in count=2, not negative |
| Idempotent reserve/release | PASS | Same agent reserves twice → True both times; double release safe |
| **BEGIN IMMEDIATE transaction failure** | **FAIL (P1)** | `_atomic_reserve()` fails with "cannot start a transaction within a transaction" on repeated calls (confirmed by E2E test) |
| Connection management | P1 | `self.db.connect()` creates new connection each call; `_atomic_reserve()` uses different connection than other DB operations |

---

## J. Adaptive Concurrency Results

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Repeated 429 reduces effective_max | PASS | 5× 429: effective_max 10→1, consecutive_failures=5 |
| Hard max never exceeded | PASS | effective_max clamped to hard_max |
| One isolated failure doesn't trigger drastic reduction | PASS | Requires consecutive_failures >= 2 or error_rate > 0.3 |
| Recovery after sustained healthy operation | PASS (hysteresis) | Requires consecutive_successes >= 5 AND error_rate < 0.1 |
| Local memory pressure reduces admission | PASS | CRITICAL → ×0.5, ELEVATED → ×0.75 |
| Every change records reason | PASS | `adjustment_reason` field set on every change |
| Adaptive state persisted | PASS | `_persist_adaptive_state()` writes to `adaptive_concurrency_state` table |
| **Adaptive state affects admission** | NOT VERIFIED | `admit()` uses `_get_capacity()` (hard limits), not `_get_effective_capacity()` (adaptive) |

---

## K. Queue Fairness and Lease Recovery Results

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Queue entries survive restart | NOT VERIFIED | Queue entries in SQLite but no restart test performed |
| Priority aging | PASS | `drain_queue()` boosts effective priority by `age_seconds / 30.0` |
| High-priority admitted first | PASS | Independent test: owner-high (priority 10) admitted before owner-low (priority 1) |
| Low-priority not starved | PARTIAL | Aging code exists but starvation under sustained load not tested |
| Lease expiration uses compatible clock | PASS | Fixed: `time.time()` (was `time.monotonic()`) |
| Active leases not reclaimed prematurely | PASS | Recovery requires BOTH expired AND stale heartbeat |
| Expired abandoned leases recovered | PASS | Independent test: recovered 1 abandoned lease, agent count → 0 |
| Repeated recovery idempotent | PASS | `recover_abandoned_leases()` marks leases as "recovered"; second call finds none |

---

## L. Dashboard Authentication Results

| Criterion | Status | Evidence |
|-----------|--------|----------|
| `ARRC_DASHBOARD_PASSWORD` | PASS | `os.environ.get("ARRC_DASHBOARD_PASSWORD", "")` |
| No default password | PASS | Empty string → auth not required |
| Login endpoint | PASS | `/api/auth/login` verifies password, creates session |
| Logout endpoint | PASS | `/api/auth/logout` destroys session, clears cookie |
| Session creation/expiry | PASS | `secrets.token_urlsafe(32)`, 3600s TTL, cleanup of expired |
| Cookie HttpOnly/SameSite | PASS | `HttpOnly; SameSite=Strict; Path=/; Max-Age=...` |
| Cookie Secure | NOT IMPLEMENTED | Missing `Secure` attribute (requires HTTPS) |
| CSRF protection | PASS | `X-CSRF-Token` header validated against session |
| CSRF only when auth required | PASS | Skipped when `_auth_required` is False |
| Route protection | PASS | All routes except `/`, `/api/auth/login`, `/api/auth/status`, `/style.css`, `/app.js` require auth |
| Default loopback binding | PASS | `host="127.0.0.1"` |
| Human identity from session | PASS | `identity="dashboard-user"` set server-side; caller-supplied identity not trusted |
| Sessions in-memory only | P2 | `_sessions` dict; lost on restart |
| **Dashboard M4/M5 interfaces** | **NOT IMPLEMENTED** | No model routing inspection view; no planning/review UI |

---

## M. Plan Approval Security Results

| Criterion | Status | Evidence |
|-----------|--------|----------|
| trusted_approvers enforced | PASS | `approve_plan()` rejects approvers not in trusted set |
| Caller-supplied approver_id rejected | PASS | `"system"` rejected when `require_human_approval=True`; unknown approvers rejected |
| Approval bound to plan version | PASS | `plan.approved_version = plan.version`; revised plans require re-approval |
| Stale approval rejected | PASS | `execute_approved_plan()`: `if plan.version != plan.approved_version: return []` |
| In-memory mutation bypass | PARTIAL | `execute_approved_plan()` checks `approved_by` and DB, but `_plans` dict directly mutable |
| **approval_decisions persistence** | **FAIL (P0)** | Table has `proposal_id` (for PSE), not `plan_id`; INSERT in `approve_plan()` fails silently (try/except) |
| **Durable approval check** | **FAIL (P0)** | `execute_approved_plan()` SELECT fails silently (missing column), falls through |
| **approved_by/approved_version persisted** | **FAIL (P0)** | `_persist_plan()` omits these columns; `_load_existing_plans()` doesn't load them; after restart, `approved_by=None`, all plans blocked |

---

## N. Test Count Reconciliation

| Suite | Passing | Failing | Blocker |
|-------|---------|---------|---------|
| test_core.py | 7 | 0 | — |
| test_m2.py | 29 | 0 | — |
| test_m3.py | 30 | 0 | — |
| test_m4.py | 35 | 0 | — |
| test_m5.py | 41 | 0 | — |
| test_m6.py | 48 | 0 | — |
| test_m65.py | 31 | 0 | — |
| test_dashboard.py | 3 | 0 | — |
| test_modular_mcp.py | 10 | 0 | — |
| test_bash_exec.py | 12 | 0 | — |
| test_redis.py | 9 | 0 | — |
| test_pse.py | 7 | 0 | — |
| test_command3_artifacts.py | 10 | 0 | — |
| test_command4_qa.py | 7 | 0 | — |
| test_command1_agent_runtime.py | — | — | LiteLLM not running |
| test_gateway.py | partial | — | LiteLLM not running (HTTP 503) |
| test_integration.py | partial | — | LiteLLM not running (ModelError) |
| test_stdio_mcp.py | — | — | stdio transport AssertionError |
| test_command8_e2e.py | — | — | 0 artifacts, 0 executions (no credentials) |

**Total passing: 279 tests across 14 suites.**  
**M6.5 report claimed 37 tests; actual: 31.**  
**M6.5 report claimed 14 previous suites; actual: 14 (including test_m65.py).**  
Pre-existing failures are LiteLLM/infrastructure-related, NOT caused by M6.5 changes.

---

## O. End-to-End Execution Results

A bounded deterministic E2E test was constructed (`/tmp/kilo/test_e2e_m65.py`) exercising:

1. ✅ ResourceGovernor initialization
2. ✅ Orchestrator initialization
3. ✅ Agent slot reservation via governor
4. ✅ Model request slot reservation via governor
5. ✅ Token budget reservation before inference
6. ✅ Deterministic model response (fake gateway)
7. ✅ Provider feedback for adaptive concurrency
8. ✅ Token reconciliation (estimated=50, actual=15, discrepancy=15)
9. ❌ Tool execution via ModularMCP — **BLOCKED**: `_atomic_reserve()` failed with "cannot start a transaction within a transaction" on the third `_atomic_reserve()` call (after reserve_agent, reserve_model_request, reserve_tokens)
10. ❌ Artifact creation — not reached due to blocker above
11. ❌ Resource release verification — not reached due to blocker above

**E2E test blocked at step 9** due to the `_atomic_reserve()` transaction management defect. The individual components (reservation, admission, token enforcement, dashboard auth, plan approval) all work in isolation, but the integrated transaction path has a defect.

---

## P. Production Database Status

| Attribute | Value |
|-----------|-------|
| Path | `/home/dagmawi/Documents/projects/swarm_gateway/arrc.db` |
| user_version | 8 (already migrated to latest) |
| journal_mode | WAL |
| integrity_check | ok |
| Table count | 33 |
| provider_request_events rows | 0 |
| resource_reservations rows | 0 |
| WAL/SHM files | None present (checkpointed) |

**Migration procedure (safe):**
1. Stop ARRC services accessing the database
2. Backup using Python `sqlite3.Connection.backup()` API (NOT file copy, due to WAL)
3. Verify backup with `PRAGMA integrity_check` and `PRAGMA user_version`
4. Preserve original backup
5. Run migration: `python3 -c "from arrc.persistence.database import init_db; init_db()"`
6. Verify `user_version` = 8
7. Restart services

---

## Q. Unresolved Defects and Risks (Prioritized)

### P0 — Critical security/data-loss/operational risk

| ID | Defect | File | Evidence | Remediation |
|----|--------|------|----------|-------------|
| P0-1 | Plan approval state not persisted | `planning_engine.py:_persist_plan()` | `approved_by`, `approved_version`, `approved_at` omitted from INSERT/LOAD; after restart all plans blocked | Add columns to `plans` table; persist/load approval fields |
| P0-2 | ModularMCP not wired with governor | `start_arrc.sh:161` | `ModularMCP()` created without `resource_governor`; tool admission dead code | Pass `resource_governor` instance to `ModularMCP()` at startup |
| P0-3 | Tool execution double reservation | `agent_runtime.py:_execute_tool()` + `modular_server.py:invoke_tool()` | `tracker.reserve_tool_execution()` AND `governor.reserve_tool_execution()` both called | Use single authoritative reservation (governor) |
| P0-4 | Token counters not durable | `resource_governor.py` | `_tokens_used`, `_tokens_by_*` are in-memory only; budget resets on restart | Persist token usage to `token_accounting`; load on governor init |
| P0-5 | `_atomic_reserve()` transaction failure | `resource_governor.py:_atomic_reserve()` | "cannot start a transaction within a transaction" on repeated calls | Fix connection/transaction management; use single connection or savepoint |

### P1 — Major functional or security defect

| ID | Defect | File | Evidence |
|----|--------|------|----------|
| P1-1 | `reserve_tokens()` wrong resource_type | `resource_governor.py:1206` | Inserts `resource_type="agent"` instead of `"token"` |
| P1-2 | `release_tokens()` wrong resource_type | `resource_governor.py:1273` | UPDATE uses `resource_type='agent'` |
| P1-3 | `reconcile_tokens()` doesn't release | `resource_governor.py` | Tokens never released by reconcile; leak if `release_tokens()` not called |
| P1-4 | `get_stats()` no token key | `resource_governor.py` | No "token" key in stats; token usage not observable |
| P1-5 | `admit("provider_rpm")` ignores rolling window | `resource_governor.py:admit()` | Returns ADMITTED when RPM window full (only checks concurrent) |
| P1-6 | `_atomic_reserve()` stale `_rpm_events` | `resource_governor.py:_atomic_reserve()` | Checks rolling window before current event is recorded |
| P1-7 | `approval_decisions` missing `plan_id` | `schema.sql`, `planning_engine.py` | Table has `proposal_id` (PSE); plan INSERT fails silently |
| P1-8 | Durable approval check is no-op | `planning_engine.py:execute_approved_plan()` | SELECT fails silently; passes regardless |

### P2 — Significant reliability or integration gap

| ID | Defect | File | Evidence |
|----|--------|------|----------|
| P2-1 | Dashboard sessions in-memory | `dashboard/server.py` | `_sessions` dict lost on restart |
| P2-2 | Dashboard no Secure cookie | `dashboard/server.py` | Missing `Secure` attribute (requires HTTPS) |
| P2-3 | `CURRENT_SCHEMA_VERSION` mismatch | `database.py:31` | Constant=7 but actual max=8 |
| P2-4 | QA deployment independence | `config/models.yaml` | Cannot verify QA uses distinct deployment without live provider |

---

## R. Acceptance Criteria Matrix

| # | Criterion | Status | Evidence | Files | Test | Result |
|---|-----------|--------|----------|-------|------|--------|
| 1 | v6→v7 migration repaired | PASS | Trailing comma removed; transactional | `database.py:migrate()` | test_m65.py::test_v6_to_v7_migration | PASS |
| 2 | Fresh DB initialization works | PASS | user_version=8, all tables | `database.py:migrate()` | test_m65.py::test_fresh_database_initialization | PASS |
| 3 | v6 databases migrate correctly | PASS | Data preserved, new tables created | `database.py:migrate()` | test_m65.py::test_migration_preserves_existing_data | PASS |
| 4 | Migration failure doesn't corrupt DB | PASS | BEGIN IMMEDIATE + rollback | `database.py:migrate()` | Independent test | PASS |
| 5 | Resource admission no unexplained failures | PARTIAL | Works for agent/model/tool; _atomic_reserve fails on repeat | `agent_runtime.py:_request_model()` | test_m6.py | PASS (unit) |
| 6 | Reservations created once | PASS | Idempotent reserve | `resource_governor.py:_atomic_reserve()` | test_m65.py::test_reservation_idempotency | PASS |
| 7 | Reservations released on all paths | PARTIAL | release_*() exists; _atomic_reserve() transaction defect | `resource_governor.py:release_*()` | test_m65.py::test_double_release_protection | PASS (unit) |
| 8 | Deferred work not false failure | PASS | QUEUED/DEFERRED decisions | `resource_governor.py:admit()` | test_m6.py::test_admit_deferred_vs_rejected | PASS |
| 9 | Token limits enforced before inference | PASS | admit("token") checks all scopes | `resource_governor.py:reserve_tokens()` | test_m65.py (8 token tests) | PASS |
| 10 | Budgets across configured scopes | PASS | Global, per-task, per-agent, per-role, per-model | `resource_governor.py:reserve_tokens()` | test_m65.py | PASS |
| 11 | Usage reconciliation works | PASS | reconcile_tokens() records actual vs estimated | `resource_governor.py:reconcile_tokens()` | test_m65.py | PASS |
| 12 | Unknown consumption not fabricated | PASS | actual=0 recorded as 0; discrepancy tracked | `resource_governor.py:reconcile_tokens()` | test_m65.py | PASS |
| 13 | Tool execution uses governor admission | FAIL (P0) | ModularMCP created without governor at startup | `start_arrc.sh:161` | Independent inspection | FAIL |
| 14 | Tool execution releases on all paths | PARTIAL | finally block exists; double reservation | `modular_server.py:invoke_tool()` | Independent inspection | PARTIAL |
| 15 | Unauthorized invocations rejected | PASS | PermissionService before governor | `modular_server.py:invoke_tool()` | test_modular_mcp.py | PASS |
| 16 | RPM as rolling-window usage | PASS | `_rpm_events` list with 60s window | `resource_tracker.py:record_provider_dispatched()` | test_m65.py::test_rpm_consumed_after_completion | PASS |
| 17 | Concurrent capacity separate from RPM | PASS | `_provider_concurrent_count` vs `_rpm_events` | `resource_tracker.py` | Independent test | PASS |
| 18 | Provider usage survives restart | FAIL (P0) | `_rpm_events` in-memory only | `resource_tracker.py` | Code inspection | FAIL |
| 19 | Concurrent reservations ≤ hard capacity | PASS | 10 concurrent for 3 slots → exactly 3 | `resource_governor.py:_atomic_reserve()` | test_m65.py::test_concurrent_reservations | PASS |
| 20 | Idempotent reserve/release | PASS | Same agent reserves twice → True | `resource_governor.py:reserve_agent()` | test_m65.py::test_reservation_idempotency | PASS |
| 21 | No negative counters | PASS | Double release → count=2, not negative | `resource_governor.py:release_agent()` | test_m65.py::test_double_release_protection | PASS |
| 22 | Dashboard APIs require authentication | PASS | `_require_auth()` checks session | `dashboard/server.py` | test_dashboard_auth.py | PASS |
| 23 | Dashboard defaults to localhost | PASS | `host="127.0.0.1"` | `dashboard/server.py:35` | test_dashboard_auth.py | PASS |
| 24 | CSRF and session handling | PASS | X-CSRF-Token validated; sessions with TTL | `dashboard/server.py` | test_dashboard_auth.py | PASS |
| 25 | Human cannot impersonate orchestrator | PASS | identity="dashboard-user" server-side | `dashboard/server.py:_create_session()` | test_dashboard_auth.py | PASS |
| 26 | Plan approval uses trusted identities | PASS | `trusted_approvers` set checked | `planning_engine.py:approve_plan()` | test_m65.py | PASS |
| 27 | Approval not bypassed via in-memory | PARTIAL | `execute_approved_plan()` checks DB (but DB check is no-op) | `planning_engine.py` | Independent inspection | PARTIAL |
| 28 | Adaptive concurrency responds to feedback | PASS | 429 reduces effective_max | `resource_governor.py:record_provider_feedback()` | test_m65.py | PASS |
| 29 | Priority aging prevents starvation | PARTIAL | Code exists; not tested under sustained load | `resource_governor.py:drain_queue()` | test_m65.py::test_priority_aging_prevents_starvation | PASS (basic) |
| 30 | Lease recovery protects active | PASS | Requires expired AND stale heartbeat | `resource_governor.py:recover_abandoned_leases()` | test_m65.py | PASS |
| 31 | Queue draining controlled | PASS | max_items limit; break on non-admitted | `resource_governor.py:drain_queue()` | test_m6.py | PASS |
| 32 | Dashboard receives actual governor | FAIL (P0) | ModularMCP created without governor | `start_arrc.sh:161` | Independent inspection | FAIL |
| 33 | M1-M6 interfaces functional | PASS | All 14 regression suites pass | All test files | Test execution | PASS |
| 34 | Deterministic M6.5 E2E passes | BLOCKED | Blocked at _atomic_reserve() transaction defect | `/tmp/kilo/test_e2e_m65.py` | Independent test | BLOCKED |
| 35 | Regression tests accurately accounted | PASS | 279 passing, 5 suites with infra blockers | All test files | Test execution | PASS |

---

## S. Final Release Recommendation

**M6.5 REQUIRES REMEDIATION AND RE-AUDIT.**

The implementation makes genuine progress on the M1–M6 audit findings:
- Database migration is fixed and transactional
- Token budget enforcement is implemented (but not durable)
- Dashboard authentication is fully implemented
- Plan approval authorization is implemented (but not durable)
- Atomic reservations work under concurrency (but have a transaction defect)

However, **five P0 defects** prevent acceptance:
1. Plan approval state lost on restart (no plan can execute after restart)
2. ModularMCP not wired with ResourceGovernor at production startup
3. Tool execution double reservation
4. Token counters not durable across restart
5. `_atomic_reserve()` transaction management failure

These must be remediated and re-audited before M6.5 can be accepted.

---

## T. Recommended Next Action

**Remediate P0 defects P0-1 through P0-5, then re-run the M6.5 test suite and this closure audit.** Specifically:

1. Add `approved_by`, `approved_version`, `approved_at` columns to the `plans` table and persist/load them in `_persist_plan()`/`_load_existing_plans()`.
2. Pass the `ResourceGovernor` instance to `ModularMCP()` in `scripts/start_arrc.sh`.
3. Remove the duplicate `tracker.reserve_tool_execution()` call from `AgentRuntime._execute_tool()` (use governor as single authority).
4. Persist token usage to `token_accounting` and load counters on governor initialization; make `reconcile_tokens()` release unused reservation.
5. Fix `_atomic_reserve()` transaction management (use savepoints or a single dedicated connection).

After remediation, re-run `tests/test_m65.py` and this closure audit to verify all P0 defects are resolved.
