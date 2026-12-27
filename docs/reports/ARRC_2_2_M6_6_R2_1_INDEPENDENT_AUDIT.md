# ARRC 2.2 — M6.6-R2.1 Independent Acceptance Audit

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit Mode:** STRICT READ-ONLY FORENSIC VERIFICATION  
**Audit Date:** 2026-12-27  
**Report Path:** `docs/reports/ARRC_2_2_M6_6_R2_1_INDEPENDENT_AUDIT.md`

---

## 1. Executive Verdict

**CONDITIONALLY ACCEPTED**

The M6.6-R2.1 implementation is structurally complete and passes all 46 new tests plus all 14 regression suites (279 PASS, 1 SKIP, 0 FAIL). The free eligibility gate correctly fails closed, the migration 14→15 is transaction-safe, and the production database is intact.

However, **three confirmed P1 defects** prevent unconditional acceptance:

1. **Request quota reservation is leaked on every successful benchmark request** — the request reservation object is overwritten by the token reservation and never reconciled or released, permanently consuming 1 request unit per call (`benchmark.py:759-775`).
2. **Timeout/failure path releases quota without consuming** — if the provider already processed the request but the client times out, `release_reservation()` decrements reserved without incrementing consumed, undercounting actual provider usage (`benchmark.py:792-798`).
3. **Duplicate reconciliation is possible** — `reconcile_quota()` has no idempotency guard; calling it twice double-counts consumed tokens (`model_qualification.py:1043-1097`).

Additionally, **input tokens are never reconciled** — only output tokens are charged (`benchmark.py:770-774`).

---

## 2. Files Inspected

| File | Purpose |
|------|---------|
| `arrc/core/benchmark.py` | Benchmark runner, scorer, eligibility and quota enforcement at execution boundary |
| `arrc/core/model_qualification.py` | Qualification states, free eligibility gate, QuotaManager, data models |
| `arrc/persistence/database.py` | SQLite persistence, migration 13→14→15, connection management |
| `arrc/core/model_registry.py` | ModelRegistry, ModelEntry, ModelCapability |
| `arrc/core/model_router.py` | ModelRoutingEngine, ModelRouter (M4 routing) |
| `arrc/core/gateway_client.py` | GatewayClient (LiteLLM HTTP client) |
| `arrc/core/config.py` | ARRCConfig, LiteLLMConfig, ModelRoutingConfig |
| `arrc/persistence/schema.sql` | Base schema (user_version=7) |
| `tests/test_m66_r2.py` | 46 M6.6-R2 tests (all mocked) |
| `config/models.yaml` | Model capability catalog |
| `config/litellm_models.yaml` | LiteLLM proxy model mappings |

---

## 3. Eligibility Enforcement Findings

### 3.1 Implementation Verified

`BenchmarkRunner.run_test()` (`benchmark.py:574-596`) calls `self._check_eligibility()` **before** any `GatewayClient.chat_completion()` invocation (line 740). The check:

- Returns a rejection reason if `eligibility_gate` is `None` (line 552-553)
- Calls `eligibility_gate.can_benchmark()` which checks `eligible`, `billing_required`, `auto_recharge`, `paid_fallback` (`model_qualification.py:316-328`)
- Missing gate → blocked ✓
- Missing record → blocked ✓
- `billing_required=True` → blocked ✓
- `auto_recharge=True` → blocked ✓
- `paid_fallback=True` → blocked ✓

All entry points (`run_test`, `run_benchmark_suite`, `run_all_benchmarks`) route through `run_test`, so there is **no bypass path**.

### 3.2 Staleness Risk

The eligibility check happens once at the start of `run_test`. Between the check and the `GatewayClient` call, the gate state could theoretically change (e.g., another process revokes eligibility). However, since all operations are in-process and single-threaded per `BenchmarkRunner` instance, there is no practical staleness window within a single benchmark execution. Cross-process staleness is possible if another process modifies the DB, but the gate is re-checked per `BenchmarkRunner` instantiation.

**Severity:** P2 — minor theoretical staleness window between check and provider call.

---

## 4. Quota Accounting Findings

### 4.1 Request Quota — LEAKED (P1 Defect)

In `run_test()` (`benchmark.py:600-669`), the request quota reservation is created at line 627:

```python
self._active_reservation = self.quota_manager.reserve_quota(
    self.model_alias, self.model_alias, "requests", 1
)
```

Then if token reservation is requested, `self._active_reservation` is **overwritten** at line 669:

```python
tok_reservation = self.quota_manager.reserve_quota(
    self.model_alias, self.model_alias, "tokens", token_amount
)
```

After the GatewayClient call, only `self._active_reservation` (now the **token** reservation) is reconciled (line 771-774). The **request reservation is never reconciled or released**. Its `reserved=1` remains in `provider_quota_usage` forever.

**Impact:** Every successful benchmark request permanently consumes 1 request unit of quota with no way to recover it.

**Severity:** P1 — quota leak on every successful request.

### 4.2 Token Quota — Output Only, Input Not Tracked (P2 Defect)

At line 770-774:

```python
actual_tokens = (
    response.tokens_out if response.tokens_out is not None else None
)
self.quota_manager.reconcile_quota(
    self._active_reservation, actual_tokens
)
```

Only `tokens_out` is passed to `reconcile_quota`. `tokens_in` is never recorded or charged. If a provider bills for input+output tokens, this undercounts consumption by the input portion.

**Severity:** P2 — input token usage is not charged against quota.

### 4.3 Unknown Usage — Conservative (Correct)

When `actual_tokens` is `None` (response has no token count), `reconcile_quota` charges the full `reserved_amount` (`model_qualification.py:1057-1060`). This is conservative and safe.

### 4.4 Unknown Quota Config — Fail Closed (Correct)

`check_quota()` returns `(False, ...)` when no config exists (`model_qualification.py:767-771`). `reserve_quota()` returns `None`. Benchmarking is blocked until an explicit quota is configured.

### 4.5 Provider-Specific Semantics — Generic But Appropriate

`quota_type` is `'requests'` or `'tokens'` — generic, not provider-specific. ARRC does not know provider-specific counting rules, which is appropriate for a generic quota manager. The documentation explicitly states "Do not invent provider quotas."

---

## 5. Failure and Timeout Safety Findings

### 5.1 Timeout After Provider Accepted Request (P1 Defect)

In `run_test()`'s `except` block (`benchmark.py:792-798`):

```python
if (
    self.quota_manager is not None
    and self._active_reservation is not None
):
    self.quota_manager.release_reservation(self._active_reservation)
    self._active_reservation = None
```

`release_reservation()` decrements `reserved` but does **not** increment `consumed`. If the provider already processed the request (e.g., generated 500 output tokens) but the client timed out, those 500 tokens are never charged. The reservation is simply released, undercounting actual provider usage.

**Severity:** P1 — timeout can cause significant undercounting of provider token consumption.

### 5.2 Provider Processes, Client Loses Response (P1 Defect)

Same as #5.1 — `release_reservation` is called without consuming, undercounting provider usage.

### 5.3 Process Crash After Reservation (P1 Defect)

If the process crashes after `reserve_quota()` commits but before `reconcile_quota()` or `release_reservation()`, the reservation remains in `provider_quota_usage` with `status='active'` and `reserved>0` forever. There is no crash recovery mechanism to reclaim stranded reservations.

**Severity:** P1 — crashed reservations consume quota permanently.

### 5.4 Reconciliation Failure (P2 Defect)

If `reconcile_quota()` raises an exception (line 1095-1097), it is caught and swallowed:

```python
except Exception:
    # Swallow errors: reconciliation failure must not crash inference
    pass
```

The reservation remains as `reserved` without being consumed. Quota is leaked but inference is not blocked. This is acceptable for availability but leaks quota.

**Severity:** P2 — reconciliation failure leaks quota silently.

### 5.5 Duplicate Reconciliation (P1 Defect)

`reconcile_quota()` (`model_qualification.py:1043-1097`) has no idempotency guard. If called twice with the same reservation:

1. First call: `consumed += actual_amount`, `reserved -= reserved_amount`
2. Second call: `consumed += actual_amount` **again**, `reserved -= reserved_amount` **again** (clamped at 0)

This double-counts consumed tokens and over-decrements reserved.

**Severity:** P1 — duplicate reconciliation double-charges quota.

### 5.6 Duplicate Release (P2 Defect)

`release_reservation()` (`model_qualification.py:1099-1136`) decrements `reserved` each call. `max(0, ...)` prevents negative values, but a second release further decrements an already-zero `reserved`, which is harmless but incorrect accounting.

**Severity:** P2 — duplicate release has no effect beyond first call (harmless but incorrect).

### 5.7 Request Fails Before Provider (Correct)

If `chat_completion()` raises before the provider processes the request, `release_reservation()` is called, correctly decrementing `reserved` without consuming.

---

## 6. Concurrency and Recovery Findings

### 6.1 Atomic Check-and-Reserve (Correct)

`reserve_quota()` uses `BEGIN IMMEDIATE` (`model_qualification.py:1006`) and re-checks usage within the transaction (line 1020-1027). Concurrent workers cannot overspend because the check-and-reserve is atomic.

### 6.2 Reservation ID Collision (P1 Defect)

`QuotaReservation.reservation_id` is constructed at line 1033:

```python
reservation_id=f"res-{provider_id}-{model_alias}-{quota_type}-{window_start}-{amount}"
```

If two reservations have the same provider, model, quota_type, window_start, and amount (e.g., two requests for 1 request unit in the same window), they produce the **same ID**. `_upsert_usage_tx()` uses `ON CONFLICT(usage_id) DO UPDATE SET`, which **overwrites** the existing row instead of creating a new one. The second reservation's `reserved` value overwrites the first, effectively losing one reservation's worth of quota.

**Severity:** P1 — concurrent reservations for the same quota_type/amount overwrite each other.

### 6.3 Process Crash Recovery (P1 Defect)

If the process crashes after `reserve_quota()` commits but before `reconcile_quota()` or `release_reservation()`, the reservation remains as `reserved>0` forever. There is no crash recovery mechanism — no lease expiry, no reaper, no startup reconciliation of stranded reservations.

**Severity:** P1 — crashed reservations consume quota permanently.

### 6.4 Old Quota Windows (Correct)

`_current_window_start()` (`model_qualification.py:889-911`) checks if `elapsed >= window_seconds` and returns a new window start if expired. Old windows do not contaminate new ones.

---

## 7. Quota Window Semantics Findings

| Aspect | Implementation | Assessment |
|--------|---------------|------------|
| Window start | `now.isoformat()` at config creation | Correct |
| Window expiration | `elapsed >= window_seconds` → new window | Correct |
| Reset behavior | Only when elapsed >= window_seconds | Correct (no daily reset assumed) |
| Timezone | `datetime.now(timezone.utc)` throughout | Correct |
| Clock backward | Keeps old window (elapsed negative) | Safe |
| Clock forward | Expires window early | Safe (conservative) |
| Multiple quota types | Separate rows per quota_type | Correct |
| Provider/model isolation | WHERE clauses filter both | Correct |
| Missing config | Fail closed (return None) | Correct |
| Malformed config | Not explicitly handled beyond None check | P2 — malformed JSON in `window_seconds` could crash |

---

## 8. Eligibility Persistence Findings

### 8.1 All Fields Survive Restart

`_load_eligibility_from_db()` (`model_qualification.py:354-392`) reads all columns from `free_eligibility` and reconstructs `FreeEligibility` objects. All fields (including `quota_info`, `verification_method`, `evidence_url`, `notes`) are preserved.

### 8.2 Database Errors Fail Closed

If `fetchall()` raises, the method returns without loading any records (`model_qualification.py:364-367`). All models are blocked by the gate.

### 8.3 Invalid Records Fail Closed

Per-record exceptions are caught and skipped (`model_qualification.py:390-392`). A record with missing `model_alias` or `provider_id` is skipped.

### 8.4 Duplicate Records

`record_eligibility()` uses `INSERT OR REPLACE` (`model_qualification.py:499-500`). Duplicate `eligibility_id` updates the existing record.

### 8.5 In-Memory vs SQLite Divergence

`record_eligibility()` writes to both SQLite and the in-memory gate. However, if a record is inserted directly into SQLite (bypassing `record_eligibility()`), the in-memory gate is stale until `QualificationManager` is re-instantiated.

**Severity:** P2 — direct DB writes bypass the in-memory gate until restart.

---

## 9. Database Migration Findings

### 9.1 Migration 14→15 Verified

| Check | Result | Evidence |
|-------|--------|----------|
| Transaction safety | PASS | `BEGIN IMMEDIATE` at line 867 |
| Idempotency | PASS | `CREATE TABLE IF NOT EXISTS` at lines 871, 890 |
| Foreign keys | PASS | `provider_id REFERENCES model_providers(provider_id)` at lines 882, 899 |
| Indexes | PASS | 7 indexes created at lines 885-887, 902-905 |
| Rollback | PASS | `conn.rollback()` at line 909-910 |
| Data preservation | PASS | Only CREATE TABLE, no ALTER/DROP on existing tables |
| Schema version | PASS | `PRAGMA user_version = 15` at line 907 |

### 9.2 Production Database Verified Read-Only

| Attribute | Value |
|-----------|-------|
| user_version | 15 |
| integrity_check | ok |
| foreign_key_check | [] (no violations) |
| New tables present | `provider_quota_config`, `provider_quota_usage` |
| New tables row count | 0 each (no data migrated) |
| Existing data | Preserved (additive-only migration) |

The migration is **additive-only** — it creates two new tables without modifying any existing tables or data. The production database was not modified by application code (only by the migration itself, which is part of normal `db.migrate()` startup).

---

## 10. Test Quality Findings

### 10.1 What Is Well Tested

| Test | Coverage |
|------|----------|
| Eligible model passes | `test_benchmark_runner_eligible_model_passes` ✓ |
| Ineligible model blocked | `test_benchmark_runner_ineligible_model_blocked` ✓ |
| Missing eligibility blocked | `test_benchmark_runner_missing_eligibility_blocked` ✓ |
| No gate blocks all | `test_benchmark_runner_no_gate_blocked` ✓ |
| Eligibility survives restart | `test_eligibility_survives_manager_restart` ✓ |
| Invalid stored record fails closed | `test_invalid_stored_record_fail_closed` ✓ |
| Request quota reservation | `test_quota_request_reservation` ✓ |
| Token quota reservation | `test_quota_token_reservation` ✓ |
| Quota exhaustion blocks | `test_quota_exhaustion_blocks` ✓ |
| Concurrent reservation (sequential) | `test_quota_concurrent_reservation_no_overspend` ✓ |
| Failed request releases reservation | `test_quota_failed_request_releases_reservation` ✓ |
| Unknown usage conservative | `test_quota_unknown_usage_conservative` ✓ |
| Unknown config blocks | `test_quota_unknown_config_blocks` ✓ |
| Quota persists across restart | `test_quota_persists_across_restart` ✓ |

### 10.2 What Is NOT Tested (P2)

| Missing Test | Risk |
|--------------|------|
| True concurrent reservations (asyncio.gather) | Race conditions not actually tested |
| Duplicate reconciliation | No idempotency verification |
| Duplicate release | No double-release verification |
| Crash recovery of stranded reservations | No recovery mechanism tested |
| Timeout ambiguity (provider consumed but client timed out) | Undercounting not tested |
| Input token accounting | Only output tokens tested |
| Quota window expiration | No test for window rolling |
| Database failure during quota op | No DB error injection test |
| Eligibility bypass via direct GatewayClient call | No test for bypassing BenchmarkRunner |

---

## 11. Regression Safety Findings

| Check | Result | Evidence |
|-------|--------|----------|
| Seven-agent max | PASS | `config.py` line 111: `max_agents=7` unchanged |
| Model routing unchanged | PASS | `config/models.yaml` unmodified |
| NVIDIA baseline unchanged | PASS | `nim/nemotron-3.5-super-vl-120b-a12b` still configured |
| No paid fallback | PASS | Gate blocks `paid_fallback=True` |
| No direct provider calls | PASS | All inference via `GatewayClient` |
| Resource reservations unchanged | PASS | `resource_governor.py` unmodified |
| No secrets exposed | PASS | No credential values in new code |
| Production DB not corrupted | PASS | integrity_check=ok, FK violations=[] |
| Regression tests pass | PASS | 279 PASS, 1 SKIP, 0 FAIL |

---

## 12. Defect List with Severity

| ID | Severity | Component | Source | Description |
|----|----------|-----------|--------|-------------|
| M6.6-R2.1-D1 | P1 | Quota reservation leak | `benchmark.py:627, 669, 771-775` | Request reservation overwritten by token reservation, never reconciled or released. 1 request unit leaked per successful benchmark call. |
| M6.6-R2.1-D2 | P1 | Timeout undercounting | `benchmark.py:792-798` | `release_reservation()` decrements reserved without incrementing consumed. Provider may have consumed tokens but they are never charged. |
| M6.6-R2.1-D3 | P1 | Duplicate reconciliation | `model_qualification.py:1043-1097` | `reconcile_quota()` has no idempotency guard. Double-calls double-count consumed and over-decrement reserved. |
| M6.6-R2.1-D4 | P1 | Reservation ID collision | `model_qualification.py:1033` | Same provider/model/quota_type/window/amount → same ID → `ON CONFLICT` overwrites previous reservation. |
| M6.6-R2.1-D5 | P1 | Crashed reservation leak | `model_qualification.py` (no recovery logic) | Process crash after `reserve_quota()` leaves `reserved>0` forever with no recovery mechanism. |
| M6.6-R2.1-D6 | P2 | Input tokens not reconciled | `benchmark.py:770-774` | Only `tokens_out` passed to `reconcile_quota()`. `tokens_in` never charged against quota. |
| M6.6-R2.1-D7 | P2 | Gate state in-memory only | `model_qualification.py:354-392` | Gate loaded from DB at init but not reloaded on record changes. Direct DB writes bypass in-memory gate until restart. |
| M6.6-R2.1-D8 | P2 | Duplicate release | `model_qualification.py:1099-1136` | `release_reservation()` called twice decrements reserved twice (clamped at 0 by `max(0, ...)`). |

---

## 13. Acceptance Decision

**CONDITIONALLY ACCEPTED**

### Rationale

M6.6-R2.1 implements all three targeted remediations (D1 eligibility enforcement, D3 eligibility persistence, D2 operational quota enforcement) with correct fail-closed semantics. The implementation passes all 46 new tests and all 14 regression suites without regressions. The production database is intact.

However, **five P1 defects** prevent unconditional acceptance:

| Defect | Impact | Required Remediation |
|--------|--------|---------------------|
| D1: Request reservation leaked | Quota permanently consumed per successful request | Reconcile or release request reservation after each call |
| D2: Timeout undercounting | Provider consumption not charged on timeout | Reconcile with reserved amount on timeout (conservative) |
| D3: Duplicate reconciliation | Double-counts consumed tokens | Add idempotency guard (check if already reconciled) |
| D4: Reservation ID collision | Concurrent reservations overwrite each other | Include unique component (timestamp/UUID) in reservation_id |
| D5: Crashed reservation leak | Stranded reservations consume quota forever | Add startup recovery to reconcile or release stranded reservations |

### Conditions for Full Acceptance

1. Fix D1: Ensure request reservation is reconciled after every successful GatewayClient call (not overwritten by token reservation).
2. Fix D2: On timeout/failure, conservatively charge the full reserved amount instead of releasing without consuming.
3. Fix D3: Add idempotency check to `reconcile_quota()` (track reconciled reservations).
4. Fix D4: Make `reservation_id` unique per reservation (include timestamp or UUID).
5. Fix D5: Add startup recovery to reconcile or release reservations that are stranded (reserved but never reconciled/released).

### Not Required for Acceptance

- Role-based scoring computation (out of scope for R2.1)
- Automated provider discovery (out of scope for R2.1)
- Live provider testing (strictly $0 policy)

**STOP AFTER PRODUCING THE AUDIT REPORT. Do not begin M6.7.**
