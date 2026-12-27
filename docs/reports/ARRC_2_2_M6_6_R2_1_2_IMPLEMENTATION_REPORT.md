# ARRC 2.2 — M6.6-R2.1.2: Invalid Accounting Policy Safety Remediation

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Milestone:** M6.6-R2.1.2  
**Date:** 2026-12-27  
**Mode:** Targeted implementation (read-only audit predecessor)  
**Status:** Complete  

---

## 1. Summary

Eliminated the quota-under-accounting vulnerability identified in the independent post-fix forensic audit (`ARRC_2_2_POSTFIX_QUOTA_INTEGRITY_FORENSIC_AUDIT.md`).

The vulnerability: `QuotaManager.reconcile_quota()` called `release_reservation()` when an invalid/unknown accounting policy was supplied, recording **zero consumption** for a request that may already have been dispatched to the provider. The policy was never validated before `GatewayClient.chat_completion()` dispatch, so an already-dispatched request's reservation could be released without charging.

Remediation enforces the mandatory safety invariant:

> **ARRC must never release a quota reservation for a request that may have reached the provider unless non-dispatch is positively established. When provider consumption is uncertain, conservatively charge the full reserved amount.**

No live provider inference. No paid API calls. No automatic fallback changes. No unrelated refactoring.

---

## 2. Files Modified

| File | Change |
|------|--------|
| `arrc/core/model_qualification.py` | Added `_VALID_QUOTA_ACCOUNTING_POLICIES` constant; added `QuotaManager.is_valid_quota_accounting_policy()` helper; validate policy in `set_quota_config()` before persisting; rewrote `reconcile_quota()` invalid-policy path to conservatively charge to `UNCERTAIN_CHARGED` instead of releasing |
| `arrc/core/benchmark.py` | Added pre-dispatch policy validation in `BenchmarkRunner.run_test()` that blocks `GatewayClient.chat_completion()` and releases reservations when the policy is invalid/missing |
| `tests/test_m66_r2.py` | Added 6 new tests; corrected 1 existing test (`test_quota_unknown_policy_blocks` -> conservative-charge behavior); registered all in `main()` |

No other files modified. Migrations, schema, LiteLLM config, routing, eligibility, and the $0-only inference policy are unchanged.

---

## 3. Exact Behavior Changed

### 3.1 `arrc/core/model_qualification.py`

**New module-level constant** (after `QuotaAccountingPolicy` class):

```python
_VALID_QUOTA_ACCOUNTING_POLICIES: set[str] = {
    QuotaAccountingPolicy.INPUT_ONLY,
    QuotaAccountingPolicy.OUTPUT_ONLY,
    QuotaAccountingPolicy.INPUT_PLUS_OUTPUT,
}
```

**New `QuotaManager.is_valid_quota_accounting_policy()` static helper:**

```python
@staticmethod
def is_valid_quota_accounting_policy(policy: str | None) -> bool:
    if policy is None:
        return False
    return policy in _VALID_QUOTA_ACCOUNTING_POLICIES
```

**`set_quota_config()`** now validates `quota_accounting_policy` before persisting (after existing `quota_type`/`limit_value`/`window_seconds` checks):

```python
if not self.is_valid_quota_accounting_policy(quota_accounting_policy):
    raise ValueError(
        f"Invalid quota_accounting_policy: {quota_accounting_policy}"
    )
```

Invalid values are rejected with `ValueError`; they are never persisted. No silent conversion.

**`reconcile_quota()`** invalid-policy path rewritten. The old code:

```python
# OLD (vulnerable):
if quota_accounting_policy not in (...):
    self.release_reservation(reservation)   # records ZERO consumption
    return
```

The new code performs the policy check **inside** the `BEGIN IMMEDIATE` transaction, after the idempotency (ACTIVE-state) guard, and never releases:

```python
# NEW (safe):
if not self.is_valid_quota_accounting_policy(quota_accounting_policy):
    consumed_amount = reservation.reserved_amount   # conservative charge
    terminal_status = ReservationState.UNCERTAIN_CHARGED
elif actual_amount is None:
    consumed_amount = reservation.reserved_amount
    terminal_status = ReservationState.RECONCILED
else:
    consumed_amount = max(0, actual_amount)
    terminal_status = ReservationState.RECONCILED

new_consumed = usage["consumed"] + consumed_amount
new_reserved = max(0, usage["reserved"] - reservation.reserved_amount)
self._update_usage_tx(..., new_consumed, new_reserved, terminal_status)
conn.commit()
```

Behavior for invalid policy discovered after dispatch:
- Never calls `release_reservation()`.
- Transitions the token reservation to `UNCERTAIN_CHARGED`.
- Charges the full reserved amount to consumed.
- Reduces outstanding reserved usage to zero.
- Atomic (single `BEGIN IMMEDIATE` transaction) and idempotent (terminal-state guard makes duplicate reconcile a no-op).
- DB failure: the `try/except/rollback` swallows the error; the reservation remains `ACTIVE` (unresolved) so crash recovery (`recover_stranded_reservations`) can conservatively charge it later. It does **not** pretend the reservation was reconciled.

### 3.2 `arrc/core/benchmark.py`

`BenchmarkRunner.run_test()` pre-dispatch validation, inserted immediately after resolving `quota_accounting_policy` and **before** `GatewayClient.chat_completion()`:

```python
if not self.quota_manager.is_valid_quota_accounting_policy(quota_accounting_policy):
    # Release reservations (dispatch has not occurred; non-dispatch established)
    if self._active_request_reservation is not None:
        self.quota_manager.release_reservation(self._active_request_reservation)
        self._active_request_reservation = None
    if self._active_token_reservation is not None:
        self.quota_manager.release_reservation(self._active_token_reservation)
        self._active_token_reservation = None
    return BenchmarkExecution(
        ...,
        details={..., "quota_blocked": True, "policy_blocked": True,
                 "rejection_reason": f"Invalid or missing quota accounting policy: {policy}"},
        error_message=f"Invalid quota accounting policy: {policy}; provider dispatch blocked",
    )
```

This guarantees invalid or missing (legacy) configuration cannot reach provider dispatch. Both reservations are released because dispatch has not occurred — non-dispatch is positively established.

---

## 4. Tests Added / Updated

All in `tests/test_m66_r2.py`. Each uses an isolated temporary SQLite database (no production DB touched).

### New tests

| # | Test | What it proves |
|---|------|----------------|
| 1 | `test_quota_invalid_policy_rejected_on_set` | `set_quota_config()` raises `ValueError` for an invalid policy; nothing persisted |
| 2 | `test_quota_unknown_policy_conservatively_charges` | Legacy/persisted invalid policy → conservative charge (consumed=full, reserved=0) → `UNCERTAIN_CHARGED`, never `RELEASED` |
| 3 | `test_quota_invalid_policy_duplicate_reconcile_no_double_charge` | Duplicate conservative reconcile (invalid policy) is idempotent; consumed stays at full reserved |
| 4 | `test_quota_db_failure_during_conservative_reconcile_preserves_active` | DB write failure during conservative reconcile does not raise, does not release; reservation stays `ACTIVE` with unchanged accounting |
| 5 | `test_benchmark_runner_invalid_policy_blocks_dispatch` | Legacy invalid policy blocks provider dispatch: `GatewayClient.chat_completion()` never called (`call_count == 0`); `policy_blocked`/`quota_blocked` result; both reservations released |

### Updated test

| Test | Change | Reason |
|------|--------|--------|
| `test_quota_unknown_policy_blocks` -> `test_quota_unknown_policy_conservatively_charges` | Rewrote setup (manual legacy row insert, since `set_quota_config` now rejects invalid policy). Assertions changed from `consumed==0/reserved==0` to `consumed==50/reserved==0/UNCERTAIN_CHARGED` | **Expectation strengthened**, not weakened. The old assertion encoded the unsafe behavior (zero consumption on invalid policy). The new assertion requires conservative charging, which is the safety invariant. |

### Existing tests preserved (unchanged behavior)
- `test_quota_definitely_not_sent_releases` — definitely-not-dispatched requests still release safely (consumed=0, reserved=0, `RELEASED`).
- `test_quota_ambiguous_timeout_charges_full` — ambiguous dispatch remains conservatively charged.
- All input-only / output-only / input-plus-output accounting tests retain correct behavior.

---

## 5. Full Regression Results

Command: `cd /home/dagmawi/Documents/projects/swarm_gateway && python3 tests/test_m66_r2.py`

Each test opens its own isolated temporary SQLite database; no production database, Redis, or provider is touched.

**Result: All tests pass.**

Complete pass list (48 tests, 0 failures):

- State machine: valid transitions, invalid transitions
- Free eligibility gate: allows free, blocks non-eligible, unknown, billing-required, auto-recharge, paid-fallback
- Qualification manager: provider registration, qualification registration/retrieval, state transition, invalid transition rejected, rejection terminal, list by state, free eligibility persistence
- Benchmark runner D1: eligible model passes, ineligible blocked, missing eligibility blocked, no gate blocked, invalid policy blocks dispatch (**new**)
- Eligibility persistence D3: survives restart, invalid stored record fail-closed
- Quota enforcement D2: request reservation, token reservation, exhaustion blocks, concurrent no overspend, failed request releases, unknown usage conservative, unknown config blocks, persists across restart
- Quota integrity/recovery D2.1: both reconciled, token failure after request releases, definitely-not-sent releases, ambiguous timeout charges full, duplicate reconcile no double-charge, duplicate release no double-release, reconcile-after-release rejected, release-after-reconcile rejected, concurrent reconcile idempotent, unique reservation IDs, two concurrent reservations separate, process restart stranded reservation, crash recovery idempotent, input-only/output-only/input-plus-output accounting, **invalid policy rejected on set (new)**, **unknown policy conservatively charges (new)**, **invalid policy duplicate reconcile no double-charge (new)**, **DB failure during conservative reconcile preserves ACTIVE (new)**, missing usage charges reserved, window isolation, DB failure during reservation, DB failure during reconciliation
- Benchmark scoring: reasoning, tool-calling, structured-output, invalid JSON, reliability
- Benchmark runner: mocked success, mocked failure, compute overall, all suites exist

**Output tail:**
```
============================================================
All M6.6-R2 tests passed.
============================================================
```

### Regression constraints verified unchanged
- NVIDIA baseline model: untouched
- Provider routing behavior: untouched
- Model qualification requirements: untouched
- Free-eligibility enforcement: untouched
- Seven-agent maximum: untouched
- Existing quota limits and windows: untouched
- LiteLLM gateway architecture: untouched
- `$0`-only inference requirement: untouched (fail-closed eligibility gate intact)

---

## 6. Evidence: Invalid Legacy Configuration Cannot Reach Provider Dispatch

**Path 1 — Prevention at config time.** `set_quota_config()` rejects any `quota_accounting_policy` outside `{INPUT_ONLY, OUTPUT_ONLY, INPUT_PLUS_OUTPUT}` with `ValueError` before the `INSERT OR REPLACE`. Invalid values can no longer be persisted through the public configuration method. (Proven by `test_quota_invalid_policy_rejected_on_set`.)

**Path 2 — Pre-dispatch check catches legacy records.** `get_quota_config()` can still return a legacy row with an invalid policy (persisted before this fix). `BenchmarkRunner.run_test()` resolves the policy and calls `is_valid_quota_accounting_policy()` **before** `chat_completion()`. On failure it returns a `policy_blocked`/`quota_blocked` result and never calls the provider. (Proven by `test_benchmark_runner_invalid_policy_blocks_dispatch`, which asserts `gateway.call_count == 0`.)

**Path 3 — Defense in depth at reconcile.** If an invalid policy nevertheless reaches `reconcile_quota()` (e.g., direct API use), it conservatively charges the full reserved amount to `UNCERTAIN_CHARGED` instead of releasing. Consumption is never recorded as zero. (Proven by `test_quota_unknown_policy_conservatively_charges`.)

---

## 7. Evidence: Ambiguous Consumption Is Conservatively Accounted For

- Invalid policy after dispatch → `UNCERTAIN_CHARGED`, consumed increased by full reserved amount, reserved reduced to zero (`test_quota_unknown_policy_conservatively_charges`).
- Unknown usage (`actual_amount=None`) with a valid policy → `RECONCILED`, full reserved charged (`test_quota_missing_usage_charges_reserved`, `test_quota_unknown_usage_conservative`).
- Ambiguous timeout → full reserved charged (`test_quota_ambiguous_timeout_charges_full`).
- Stranded ACTIVE reservations after crash → `recover_stranded_reservations()` conservatively charges full reserved to `UNCERTAIN_CHARGED` (existing `test_quota_process_restart_stranded_reservation`, unchanged).
- DB failure during conservative reconcile → reservation stays `ACTIVE`, no release, no false reconciliation; recoverable later (`test_quota_db_failure_during_conservative_reconcile_preserves_active`).

---

## 8. Deliverable

Implementation report saved to:
`docs/reports/ARRC_2_2_M6_6_R2_1_2_IMPLEMENTATION_REPORT.md`

**STOP.** No further milestone or unrelated refactoring undertaken.
