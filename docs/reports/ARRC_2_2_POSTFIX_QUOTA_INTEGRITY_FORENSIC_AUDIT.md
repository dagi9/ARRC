# ARRC 2.2 — Independent Forensic Audit: Post-Fix Quota Integrity and Runtime Routing

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit mode:** STRICT READ-ONLY FORENSIC VERIFICATION  
**Date:** 2026-12-27  
**Auditor:** Kilo (debug agent)  
**Status:** Complete  

---

## Objective

Independently verify the recent source and test changes documented in the ARRC 2.2 Implementation Fixes Report, specifically quota accounting integrity in `arrc/core/model_qualification.py` and `arrc/core/benchmark.py`.

This is an audit, not an implementation task. No source files, tests, databases, configuration, migrations, or documentation were modified. No live provider inference was run and no API credits were consumed.

## Scope

- `arrc/core/model_qualification.py` — `QuotaManager` (reserve, reconcile, release, recover, usage helpers)
- `arrc/core/benchmark.py` — `BenchmarkRunner.run_test` (dispatch + reconciliation wiring)
- `tests/test_m66_r2.py` — quota integrity and recovery test suite
- `arrc/persistence/database.py` — migration 15→16 schema for `provider_quota_usage` / `provider_quota_config`

## Method

1. Read the full source of `model_qualification.py` (1475 lines) and `benchmark.py` (916 lines).
2. Read the full `test_m66_r2.py` (2351 lines), focusing on the D2 / D2.1 quota integrity tests.
3. Inspected migration 15→16 schema in `database.py`.
4. Executed `tests/test_m66_r2.py` against isolated temporary databases (each test creates its own temp SQLite file; no production DB touched).
5. Performed a critical policy check on `reconcile_quota()` invalid-accounting-policy behavior.

No repairs were applied. All findings below are observations of the actual code and test behavior.

---

## Itemized Verification Results (Audit Items 1–12)

### 1. Each reservation inserts only its own reserved amount, not a cumulative amount. — PASS

`reserve_quota()` → `_insert_usage_tx()` (model_qualification.py:1417-1448) inserts a single row with `reserved=amount` (the reservation's own amount), `consumed=0`, status `ACTIVE`. It does not read or add to any existing reserved total.

### 2. `_get_usage()` calculates reserved and consumed amounts correctly across multiple reservations. — PASS

`_get_usage_tx()` with no `reservation_id` (model_qualification.py:1393-1415) runs `SUM(consumed)` / `SUM(reserved)` grouped by provider/model/quota_type/window_start, aggregating all rows in that window. Verified by `test_quota_two_concurrent_reservations_separate` (two 50-token reservations → `reserved==100`).

### 3. Request and token reservations have independent identities and lifecycles. — PASS

Separate `quota_type` values (`requests` vs `tokens`), separate rows, separate `reservation_id`s, separate `window_start` handling. `BenchmarkRunner` tracks `_active_request_reservation` and `_active_token_reservation` independently (benchmark.py:545-546). Verified by `test_quota_request_and_token_both_reconciled`.

### 4. Both reservations are reconciled correctly after successful requests. — PASS

`BenchmarkRunner.run_test()` (benchmark.py:806-825) reconciles the request reservation (charge 1) and the token reservation (charge actual resolved token amount). Verified by `test_quota_request_and_token_both_reconciled` (consumed=1/reserved=0 for requests; consumed=50/reserved=0 for tokens).

### 5. Partial reservation failures do not leave untracked reservations. — PASS

If token reservation fails after request reservation succeeds, `run_test()` releases the request reservation (benchmark.py:689-691). Verified by `test_quota_token_reservation_failure_after_request` (request row remains ACTIVE with reserved=1, consumed=0 — not leaked, not consumed).

### 6. Duplicate reconciliation cannot double-count consumption. — PASS

`reconcile_quota()` checks `usage["status"] != ReservationState.ACTIVE` (model_qualification.py:1198) and returns early if already terminal. Verified by `test_quota_duplicate_reconciliation_no_double_charge` (second reconcile of 30 keeps consumed=30, not 60).

### 7. Duplicate release cannot corrupt accounting. — PASS

`release_reservation()` checks the same terminal-state guard (model_qualification.py:1256). Verified by `test_quota_duplicate_release_no_double_release` (second release keeps reserved=0, consumed=0).

### 8. Invalid state transitions are rejected or safely ignored. — PASS

Terminal states (`RECONCILED`, `RELEASED`, `UNCERTAIN_CHARGED`) map to empty transition sets (model_qualification.py:104-107). Reconcile-after-release and release-after-reconcile are no-ops. Verified by `test_quota_reconcile_after_release_rejected` and `test_quota_release_after_reconcile_rejected`.

### 9. Reservation IDs cannot collide or overwrite active reservations. — PASS

`reserve_quota()` builds `reservation_id` with a `uuid.uuid4().hex[:8]` suffix (model_qualification.py:1116-1119). `_update_usage_tx()` filters by `reservation_id` (model_qualification.py:1467), so updates target exactly one row. Verified by `test_quota_unique_reservation_ids` and `test_quota_two_concurrent_reservations_separate`.

### 10. Quota windows remain correctly isolated. — PASS

`_current_window_start()` (model_qualification.py:984-1006) returns a new window start only when the existing window has elapsed; all queries filter by `window_start`. Verified by `test_quota_window_isolation` and `test_quota_persists_across_restart`.

### 11. Concurrent reservations cannot exceed configured limits. — PASS

`reserve_quota()` uses `BEGIN IMMEDIATE` (model_qualification.py:1098) and re-checks usage inside the transaction before inserting (model_qualification.py:1101-1113). Verified by `test_quota_concurrent_reservation_no_overspend` (limit=3, 4th reservation returns None).

### 12. Database errors do not silently permit unaccounted requests. — PASS

`reserve_quota()` returns None on exception (model_qualification.py:1144); `reconcile_quota()`/`release_reservation()` swallow exceptions (model_qualification.py:1227-1229, 1277-1278) so a DB failure does not crash inference, but the reservation remains ACTIVE (tracked, not silently consumed or released). Verified by `test_quota_db_failure_during_reservation` and `test_quota_db_failure_during_reconciliation`.

**Result: All 12 accounting-integrity items PASS. All 31 quota tests in test_m66_r2.py pass.**

---

## Critical Policy Check — INVALID ACCOUNTING POLICY

### Finding: SAFETY REQUIREMENT NOT MET

### The defect

`reconcile_quota()` at `arrc/core/model_qualification.py:1171-1178`:

```python
# Unknown/invalid policy: fail closed (release reservation, no consumption)
if quota_accounting_policy not in (
    QuotaAccountingPolicy.INPUT_ONLY,
    QuotaAccountingPolicy.OUTPUT_ONLY,
    QuotaAccountingPolicy.INPUT_PLUS_OUTPUT,
):
    self.release_reservation(reservation)
    return
```

When an invalid/unknown accounting policy is supplied, `reconcile_quota()` calls `release_reservation()`, which:
- decrements `reserved` by `reserved_amount` (→ 0),
- leaves `consumed` unchanged (→ 0),
- sets status to `RELEASED` (model_qualification.py:1260-1271).

If the request was already dispatched to the provider, the provider's actual consumption is recorded as zero — an unaccounted-consumption / quota-under-accounting safety leak.

### Contributing factor: no policy validation at config time

`set_quota_config()` (model_qualification.py:899-948) validates `quota_type`, `limit_value`, and `window_seconds`, but does **not** validate `quota_accounting_policy`. An invalid policy string can be persisted to `provider_quota_config.quota_accounting_policy`.

### Exact execution path of the safety violation

`BenchmarkRunner.run_test()` (`arrc/core/benchmark.py`):

| Step | Location | Action |
|------|----------|--------|
| 1 | benchmark.py:750-757 | Read `quota_accounting_policy` from token config (no validity check) |
| 2 | benchmark.py:778 | **`GatewayClient.chat_completion()` called → request dispatched to provider** |
| 3 | benchmark.py:820-824 | `reconcile_quota(tok_res, actual_tokens, quota_accounting_policy)` with the possibly-invalid policy |
| 4 | model_qualification.py:1172-1178 | Invalid policy detected → `release_reservation(reservation)` |
| 5 | model_qualification.py:1260-1271 | `reserved -= reserved_amount` (→ 0), `consumed` unchanged (→ 0), status = `RELEASED` |

**Outcome:** The provider may have consumed tokens, but quota accounting records zero consumption. The reservation is released without establishing that non-dispatch occurred.

### Safety requirement violations (per audit spec)

| Requirement | Met? | Evidence |
|---|---|---|
| Validate accounting policy before provider dispatch | **No** | Policy read at benchmark.py:750-757 but never validated before `chat_completion()` at line 778 |
| If request may have reached provider, never release reservation on policy failure | **No** | `release_reservation()` called unconditionally on invalid policy (model_qualification.py:1177) |
| If consumption cannot be determined, conservatively charge the reserved amount | **No** | Invalid-policy path charges zero (release), not reserved |
| Release only when non-dispatch is positively established | **No** | No dispatch-status check before release |

### Test gap

`test_quota_unknown_policy_blocks` (`tests/test_m66_r2.py:1471-1505`) asserts `consumed==0` and `reserved==0` after an invalid-policy reconcile — which **is exactly the problematic behavior** the safety requirement forbids. It does not assert a conservative charge or a no-release-when-dispatched guarantee.

---

## Summary

| Category | Status |
|---|---|
| Reservation insertion (own amount only) | PASS |
| `_get_usage()` aggregation | PASS |
| Request/token independence | PASS |
| Dual reconciliation on success | PASS |
| Partial-failure cleanup | PASS |
| Duplicate reconciliation idempotency | PASS |
| Duplicate release idempotency | PASS |
| Invalid state-transition rejection | PASS |
| Reservation-ID collision resistance | PASS |
| Window isolation | PASS |
| Concurrency limit enforcement | PASS |
| DB-error fail-closed behavior | PASS |
| **Invalid accounting policy safety** | **FAIL — critical** |

**Overall:** The quota accounting mechanics (reservation uniqueness, idempotency, window isolation, concurrency limits, crash recovery, DB error handling) are sound and all 31 quota tests pass. However, the **critical safety requirement for invalid accounting policies is not met**: `reconcile_quota()` releases an already-dispatched request's reservation without charging consumption when the policy is invalid, and policy is never validated before provider dispatch.

### Recommended remediation (not applied, audit is read-only)

1. Validate `quota_accounting_policy` in `set_quota_config()` so invalid policies cannot be persisted.
2. In `reconcile_quota()`, replace the invalid-policy `release_reservation()` with a conservative charge (full reserved amount → `UNCERTAIN_CHARGED`) when the request may have reached the provider.
3. Validate the policy before `GatewayClient.chat_completion()` in `BenchmarkRunner.run_test()`; if invalid, block dispatch rather than release post-dispatch.
4. Update `test_quota_unknown_policy_blocks` to assert conservative charging rather than zero-consumption release.