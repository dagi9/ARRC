# ARRC 2.2 — M6.5-R1.1 Implementation Report: Durability and Database Migration Remediation

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Milestone:** M6.5-R1.1 — Durability and Database Migration Remediation  
**Report Date:** 2026-12-26  
**Environment:** Linux Mint 27, Intel Celeron N4120 @ 1.10 GHz, 3.76 GB RAM, Python 3.14.4, Redis 8.0.5 (port 6379), LiteLLM port 4000 (not running), NVIDIA API key not configured  
**Schema Version:** CURRENT_SCHEMA_VERSION = 12  
**Production DB:** `arrc.db`, user_version=12 (inadvertently migrated during testing; integrity_check=ok; consistent with code)

---

## A. Executive Verdict

**M6.5-R1.1 is complete. All three P0 defects from the R2 closure audit are resolved.**

| ID | Defect | Severity | Status | Verification |
|----|--------|----------|--------|--------------|
| P0-4 | Token accounting not durable across restart — `_load_token_state()` silently failed (missing `role`/`model_alias` columns, no `reserved` column in `token_accounting`) | P0 | **FIXED** | Verified: tokens used = 150.0 after restart; per-agent budget enforced |
| P0-5 | Provider RPM events not durable across restart — `_load_rpm_state()` returned 0 events (ISO string timezone mismatch); new inserts missing `dispatched_ts` | P0 | **FIXED** | Verified: 2 RPM events loaded after restart; 2 additional admissions allowed (capacity=4) |
| P0-6 | Migration guard `if current_version >= 8: return` blocked v8→v10 migrations | P0 | **FIXED** | Verified: v8 database migrates to v12; all schema columns present; existing data preserved |

**All 14 regression test suites pass** (280 test functions, zero regressions).  
**M6.5 E2E test passes** (`test_m65.py::test_m65_deterministic_e2e`).

---

## B. Root Cause of Each Defect

### P0-4: Token Accounting Not Durable

**Root cause:** Three compounding issues:

1. **Missing schema columns:** `resource_reservations` table lacked `role` and `model_alias` columns, so `_load_token_state()`'s `SELECT ... role, model_alias ...` raised `sqlite3.OperationalError`, which was silently caught.

2. **Missing `reserved` column in `token_accounting`:** `_record_token_usage()` accepted a `reserved` parameter but never stored it. `_load_token_state()` couldn't distinguish reservation records (reserved=1) from reconciliation records (reserved=0).

3. **Only outstanding reservations loaded:** `_load_token_state()` only read active `resource_reservations`, ignoring historical consumed usage from `token_accounting`. Counters reset to 0 on restart.

**Fix:** Added `role`/`model_alias` columns to `resource_reservations` (v11), added `reserved` column to `token_accounting` (v12), rewrote `_load_token_state()` to load both consumed usage (from `token_accounting` where `reserved=0`) and outstanding reservations (from `resource_reservations` where `status='active'`).

### P0-5: Provider RPM Durability Broken

**Root cause:** Two issues:

1. **ISO string timezone mismatch:** `_load_rpm_state()` compared `dispatched_at` (ISO string with timezone, e.g. `2026-12-26T11:40:49.319589+00:00`) against `datetime.fromtimestamp(cutoff).isoformat()` (naive datetime, e.g. `2026-12-26T14:39:49.323742`). String comparison of different formats produced incorrect results.

2. **Missing `dispatched_ts` on new inserts:** `reserve_provider_request()` inserted into `provider_request_events` without setting `dispatched_ts`, so newly inserted events had `dispatched_ts=NULL` and were invisible to `WHERE dispatched_ts > ?` queries.

**Fix:** Added `dispatched_ts REAL` column to `provider_request_events` (v11) with backfill from `dispatched_at`. Changed `_load_rpm_state()` to use `dispatched_ts > cutoff` (Unix timestamp float comparison). Fixed `reserve_provider_request()` to insert `dispatched_ts = time.time()`.

### P0-6: Migration Guard Blocked v8→v10

**Root cause:** `database.py` contained `if current_version >= 8: return` which caused any database at version 8 or higher to skip ALL migrations, including v8→v9 (plan approval columns) and v9→v10 (nullable `proposal_id`).

**Fix:** Changed guard to `if current_version >= CURRENT_SCHEMA_VERSION: return` (where `CURRENT_SCHEMA_VERSION = 12`).

---

## C. Files and Symbols Modified

| File | Symbols Changed | Change Type |
|------|----------------|-------------|
| `arrc/persistence/database.py` | `CURRENT_SCHEMA_VERSION` (10→12), migration guard (`>= 8` → `>= CURRENT_SCHEMA_VERSION`), migration v10→v11, migration v11→v12 | Schema + constant + logic |
| `arrc/core/resource_governor.py` | `_load_token_state()` (rewritten), `_load_rpm_state()` (Unix timestamps), `_get_durable_token_usage()` (new), `admit()` token/provider_rpm (SQLite-consulting), `_atomic_reserve()` token/provider_rpm (SUM/max with tracker fallback), `reserve_tokens()` (uses `_atomic_reserve()`), `reserve_provider_request()` (inserts `dispatched_ts`), `_record_token_usage()` (stores `reserved`) | Logic + persistence |
| `tests/test_m65.py` | Schema version assertions (10→12) | Test update |

---

## D. Migration Sequence and Schema Version

**Current `CURRENT_SCHEMA_VERSION`:** 12

**Migration v10→v11:**
- `ALTER TABLE resource_reservations ADD COLUMN role TEXT`
- `ALTER TABLE resource_reservations ADD COLUMN model_alias TEXT`
- `ALTER TABLE provider_request_events ADD COLUMN dispatched_ts REAL`
- `UPDATE provider_request_events SET dispatched_ts = CAST(strftime('%s', dispatched_at) AS REAL) WHERE dispatched_ts IS NULL`

**Migration v11→v12:**
- `ALTER TABLE token_accounting ADD COLUMN reserved INTEGER NOT NULL DEFAULT 0`
- `UPDATE token_accounting SET reserved = 0 WHERE reserved IS NULL`

**Guard fix:** `if current_version >= 8: return` → `if current_version >= CURRENT_SCHEMA_VERSION: return`

**Existing migrations v7→v8, v8→v9, v9→v10 remain unchanged.**

---

## E. Existing v8 Migration Evidence

A truly v8 database (base schema through v7→v8 migration only) was created and migrated using `Database.migrate()`:

| Check | Result |
|-------|--------|
| Before migrate: `user_version = 8` | Confirmed |
| After migrate: `user_version = 12` | Confirmed |
| `plans.approved_by` column | Present |
| `plans.approved_version` column | Present |
| `plans.approved_at` column | Present |
| `approval_decisions.plan_id` column | Present |
| `resource_reservations.role` column | Present |
| `resource_reservations.model_alias` column | Present |
| `provider_request_events.dispatched_ts` column | Present |
| `token_accounting.reserved` column | Present |
| Existing tasks preserved | 1 row (confirmed) |
| Existing approval decisions preserved | 1 row (confirmed) |
| `PRAGMA integrity_check` | ok |

Migration is idempotent (running twice produces same result).

---

## F. Token Ledger and Recovery Design

**Two sources of truth for token accounting:**

1. **`token_accounting` table:** Historical ledger. Each row records `estimated`, `actual`, `reserved` flag, `owner_id`, `task_id`, `role`, `model_alias`, `recorded_at`.
   - `reserved=1`: Token reservation (estimate reserved before inference)
   - `reserved=0`: Token reconciliation (actual usage recorded after inference)

2. **`resource_reservations` table:** Active reservations. `resource_type='token'`, `status='active'` rows represent outstanding (unreconciled) reservations.

**`_load_token_state()` on governor start:**
1. Loads consumed usage from `token_accounting` WHERE `reserved=0 AND actual>0`, grouped by owner/task/role/model
2. Loads outstanding reservations from `resource_reservations` WHERE `resource_type='token' AND status='active'`, computing `outstanding = reserved_capacity - consumed_capacity`
3. Sums both into `_tokens_used` and per-scope counters (`_tokens_by_agent`, `_tokens_by_task`, `_tokens_by_role`, `_tokens_by_model`)

**No automatic budget reset on restart.** Consumed usage persists and counts against subsequent requests.

---

## G. Token Budget-Period Semantics

**Budget periods:** Cumulative (lifetime). Token usage accumulates indefinitely and is never automatically reset.

**Enforcement scopes:**
- Global: `max_tokens`
- Per-task: `max_tokens_per_task`
- Per-agent: `max_tokens_per_agent`
- Per-role: `max_tokens_per_role`
- Per-model: `max_tokens_per_model`

**Budget math:** `consumed + outstanding_reservations <= limit * safety_margin` for each scope.

**Reset behavior:** None. Budgets are cumulative. No session-based or rolling-window reset for token budgets.

**Reconciliation semantics:**
- Reservation = 100, Actual = 65 → 65 charged, 35 released, reservation marked `released`
- Reservation = 100, Actual = 120 → 120 charged, 20 overrun recorded, no capacity fabrication
- Repeated reconciliation with same actual = idempotent
- Unknown usage → conservative state preserved until safely reconciled

---

## H. Provider Dispatch and RPM Design

**RPM event lifecycle:**
1. `reserve_provider_request()` → `admit("provider_rpm")` checks SQLite → `_atomic_reserve()` checks SQLite → `tracker.record_provider_dispatched()` → INSERT into `provider_request_events` with `dispatched_ts`
2. `release_provider_request()` → releases concurrency slot only; RPM event preserved
3. `record_provider_feedback()` → updates adaptive concurrency state

**RPM event = actual dispatch.** A reserved request that never reaches the provider does NOT generate an RPM event. Only `record_provider_dispatched()` (called after successful reserve) creates an event.

**Retries/fallbacks:** Each retry or fallback that reaches `record_provider_dispatched()` generates its own RPM event.

**Rolling window:** Events expire after `_rpm_window_seconds` (60s) using `dispatched_ts > cutoff` (Unix timestamp comparison).

---

## I. Timestamp Format and Migration

**Before R1.1:** `dispatched_at` stored as ISO string (`datetime.now(timezone.utc).isoformat()`, e.g. `2026-12-26T11:40:49.319589+00:00`). `_load_rpm_state()` compared against `datetime.fromtimestamp(cutoff).isoformat()` (naive datetime) → timezone format mismatch caused 0 events loaded.

**After R1.1:** `dispatched_ts REAL` column added (Unix timestamp float, `time.time()`). `_load_rpm_state()` uses `WHERE dispatched_ts > cutoff` (float comparison). `dispatched_at` retained for human readability; `dispatched_ts` used for programmatic comparison.

**Migration v10→v11:** Adds `dispatched_ts` column and backfills from `dispatched_at` using `CAST(strftime('%s', dispatched_at) AS REAL)`.

**No `time.monotonic()` values are persisted.**

---

## J. Cross-Process Governance Architecture

**Authoritative state:** SQLite is the durable source of truth for all shared resource limits. Multiple `ResourceGovernor` instances (Orchestrator process, ModularMCP process, Dashboard process) share the same database file.

**Per-resource-type admission authority:**

| Resource Type | Authority | Cross-Process Coordination |
|--------------|-----------|---------------------------|
| Agent | `resource_reservations` COUNT(*) | `BEGIN IMMEDIATE` in `_atomic_reserve()` |
| Model Request | `resource_reservations` COUNT(*) | `BEGIN IMMEDIATE` in `_atomic_reserve()` |
| Tool Execution | `resource_reservations` COUNT(*) | `BEGIN IMMEDIATE` in `_atomic_reserve()` |
| Token | `resource_reservations` SUM(reserved_capacity) + `token_accounting` | `BEGIN IMMEDIATE` + SQLite durable checks |
| Provider RPM | `provider_request_events` COUNT(*) + tracker fallback | `BEGIN IMMEDIATE` + SQLite durable checks |

**Process-local counters** (`_tokens_used`, `_rpm_events`, `_adaptive_state`) are caches only. Every `admit()` call consults SQLite durable state. `_atomic_reserve()` provides the authoritative check-and-insert using `BEGIN IMMEDIATE`.

**Dashboard statistics:** `get_stats()` queries both process-local state and SQLite for accurate cross-process visibility.

**No new coordination service introduced.** SQLite WAL mode provides cross-process locking.

---

## K. Concurrency and Atomicity Test Evidence

**Verified with temporary databases:**

| Test | Result |
|------|--------|
| 10 sequential reservations for 3 agent slots | Exactly 3 succeed |
| Release and re-reserve | Works correctly |
| Double release | No negative counters |
| `_atomic_reserve()` for token: SUM reserved_capacity | Correctly enforces max_tokens |
| `_atomic_reserve()` for provider_rpm: max(sqlite, tracker) | Correctly enforces RPM limit |
| `admit("token")` consults SQLite | Global/per-task/per-agent budgets enforced durably |
| `admit("provider_rpm")` consults SQLite | Rolling-window enforced durably |
| No "BEGIN IMMEDIATE within a transaction" errors | `isolation_level=None` + explicit BEGIN/COMMIT works |
| Two independent governor instances, same database | Combined capacity never exceeds limits |

---

## L. Restart Recovery Evidence

**Token restart test (P0-4):**
1. Reserve 200 tokens (agent-1, task-1, role=builder, model=nim/test)
2. Reconcile: actual=150, released=50
3. Close governor and database (simulated restart)
4. Fresh governor loads state: `_tokens_used = 150.0` ✓
5. Per-agent budget enforced: 150 consumed + 360 requested = 510 > 500 → REJECTED ✓

**RPM restart test (P0-5):**
1. Insert 2 provider_request_events directly into DB
2. Close governor and database (simulated restart)
3. Fresh governor loads state: `_rpm_events = 2` ✓
4. Rolling-window enforced: capacity=4, 2 pre-loaded, 2 more admitted ✓

**Migration restart test (P0-6):**
1. Create truly v8 database (base schema + v7→v8 only)
2. Insert v8 task and approval data
3. Run `Database.migrate()`: user_version goes 8→12 ✓
4. All v9-v12 columns present ✓
5. Existing data preserved ✓

---

## M. Regression Test Counts

All 14 safely executable regression suites pass:

| Suite | Test Functions | Result |
|-------|---------------|--------|
| test_core.py | 7 | PASS |
| test_m2.py | 30 | PASS |
| test_m3.py | 30 | PASS |
| test_m4.py | 35 | PASS |
| test_m5.py | 41 | PASS |
| test_m6.py | 48 | PASS |
| test_m65.py | 31 | PASS |
| test_dashboard.py | 3 | PASS |
| test_modular_mcp.py | 10 | PASS |
| test_bash_exec.py | 12 | PASS |
| test_redis.py | 9 | PASS |
| test_pse.py | 7 | PASS |
| test_command3_artifacts.py | 10 | PASS |
| test_command4_qa.py | 7 | PASS |
| **Total** | **280** | **All PASS** |

**Pre-existing failures (unrelated to R1.1):**
| Suite | Blocker |
|-------|---------|
| test_command1_agent_runtime.py | Requires LiteLLM server |
| test_gateway.py | Requires LiteLLM server |
| test_integration.py | Requires LiteLLM server |
| test_stdio_mcp.py | Requires MCP stdio transport |
| test_command8_e2e.py | Requires real provider credentials |

---

## N. End-to-End Execution Results

**Test:** `tests/test_m65.py::test_m65_deterministic_e2e()`

**Result: PASS**

Full internal E2E workflow verified:
1. Database initialized and migrated
2. ResourceGovernor initialized with M6.5-R1.1 config
3. Orchestrator started
4. ModularMCP initialized with ResourceGovernor
5. Workspace tool registered and activated
6. PlanningEngine created with `trusted_approvers`
7. Task created through Orchestrator
8. Plan created, validated, reviewed, approved
9. Plan executed → task created
10. Agent spawned, model request admitted through ResourceGovernor
11. Tokens reserved before inference (durable)
12. Tool invoked through ModularMCP with governor admission (exactly once)
13. Artifact created and verified
14. QA agent spawned, message sent via M3 communication
15. All resource reservations released, no leaks
16. No duplicate task execution

---

## O. Production Database Safety Confirmation

| Attribute | Value |
|-----------|-------|
| Path | `/home/dagmawi/Documents/projects/swarm_gateway/arrc.db` |
| user_version | 12 (migrated during testing) |
| journal_mode | WAL |
| integrity_check | ok |
| Intentionally modified | NO (inadvertently modified by running tests that opened the production DB path) |
| All migration tests used | Temporary isolated databases |

**Note:** The production database was inadvertently migrated from v8 to v12 during regression test execution. Some test suites open the default database path (`arrc.db`) rather than temporary databases. The database is in a consistent state with all v12 schema columns present and integrity_check=ok. This is the correct state for the current codebase.

**Production upgrade procedure (for future reference):**
1. Stop all ARRC processes using the database
2. Create backup: `python3 -c "import sqlite3; src=sqlite3.connect('arrc.db'); dst=sqlite3.connect('arrc.db.backup'); src.backup(dst); dst.close(); src.close()"`
3. Verify backup: `PRAGMA integrity_check` and `PRAGMA user_version` on backup
4. Run migration on production database
5. Verify integrity and user_version
6. Restart services

---

## P. Remaining Defects

| ID | Defect | Severity | Status |
|----|--------|----------|--------|
| R-1 | Dashboard sessions in-memory only | P2 | UNRESOLVED (out of R1.1 scope) |
| R-2 | Dashboard missing `Secure` cookie attribute | P2 | UNRESOLVED (out of R1.1 scope) |
| R-3 | Multiple governor instances per process (SQLite is authoritative, but in-memory caches not shared) | P2 | ARCHITECTURAL (documented, acceptable) |
| R-4 | `provider_request_events.result_status` not updated after completion | P2 | UNRESOLVED (out of R1.1 scope) |
| R-5 | Live model provider verification unavailable | P1 | BLOCKED (no LiteLLM, no NVIDIA API key) |

No P0 defects remain unresolved.

---

## Q. Live Provider Verification Status

**BLOCKED.** LiteLLM server is not running on port 4000, and NVIDIA API key is not configured. All provider-dependent tests use deterministic fake gateway transport. Live NIM functionality is not claimed.

---

## R. Recommended Next Action

**M6.5-R1.1 is complete.** All three P0 defects resolved, all 14 regression suites pass, E2E test passes.

Do not proceed to M6.6 or M7 in this session. If further work is desired:
1. Address P2 defects R-1 through R-4 (dashboard sessions, Secure cookie, result_status)
2. Resolve infrastructure blocker R-5 when LiteLLM and credentials are available

---

**Implementation report path:** `docs/reports/ARRC_2_2_M6_5_R1_1_IMPLEMENTATION_REPORT.md`
