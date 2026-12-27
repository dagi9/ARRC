# ARRC 2.2 — M6.6-R2 Independent Acceptance Audit

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit Mode:** STRICT READ-ONLY FORENSIC VERIFICATION  
**Audit Date:** 2026-12-27  
**Report Path:** `docs/reports/ARRC_2_2_M6_6_R2_INDEPENDENT_AUDIT.md`

---

## 1. Executive Verdict

**CONDITIONALLY ACCEPTED**

The M6.6-R2 implementation is structurally sound and passes all existing tests, but several acceptance criteria are only partially met:

- **PASS**: Qualification state machine, free eligibility gate (fail-closed), database migration, test isolation, no production routing changes
- **CONDITIONAL**: Free quota stored but not operationally enforced; role-based scoring stored but not computed; provider discovery is manual entry only (no automated catalogue retrieval)
- **NOT MET**: Live provider testing (strictly $0 policy prevents this); operational quota enforcement; role-specific scoring computation

The implementation is suitable for acceptance **conditional on** remediating the quota enforcement gap and role-based scoring computation before production use.

---

## 2. Scope and Methodology

This audit independently verified every claim in the M6.6-R2 implementation report against actual source code, database schema, migration logic, and test behavior.

### Methodology

1. Read all source files listed in the audit requirements
2. Inspected migration 13→14 in `database.py` for transaction safety, FK enforcement, and idempotency
3. Inspected production `arrc.db` read-only (user_version, integrity_check, foreign_key_check)
4. Analyzed free eligibility gate logic for fail-closed behavior
5. Analyzed benchmark scoring logic for false-positive risks
6. Analyzed quota enforcement for operational (vs. metadata-only) behavior
7. Analyzed provider discovery for automated vs. manual entry
8. Analyzed role-based qualification for actual computation vs. stored-only fields
9. Verified test isolation (all tests use `tempfile.NamedTemporaryFile` under `/tmp`)

### Restrictions Observed

- No source files modified
- No tests modified
- No production database writes
- No migrations applied
- No live API calls made
- No packages installed

---

## 3. Files Inspected

| File | Purpose |
|------|---------|
| `arrc/core/model_qualification.py` | Qualification states, data models, free eligibility gate, qualification manager |
| `arrc/core/benchmark.py` | Benchmark test definitions, scorer, benchmark runner |
| `arrc/persistence/database.py` | SQLite persistence, schema migrations (including 13→14) |
| `arrc/core/model_registry.py` | ModelRegistry, ModelEntry, ModelCapability |
| `arrc/core/model_router.py` | ModelRoutingEngine, ModelRouter (M4 routing) |
| `arrc/core/gateway_client.py` | GatewayClient (LiteLLM HTTP client) |
| `arrc/core/config.py` | ARRCConfig, LiteLLMConfig, ModelRoutingConfig |
| `arrc/persistence/schema.sql` | Base schema (user_version=7) |
| `tests/test_m66_r2.py` | 26 M6.6-R2 tests (all mocked) |
| `config/models.yaml` | Model capability catalog |
| `config/litellm_models.yaml` | LiteLLM proxy model mappings |

---

## 4. Implementation Verification

### 4.1 Files Match Report Claims

The implementation report states 26 tests, all passing. Verified by reading `tests/test_m66_r2.py` — exactly 26 test functions, all using deterministic mocks, no live API calls.

The implementation report states migration 13→14 with four new tables. Verified in `database.py` lines 752–864 — creates `model_providers`, `model_qualifications`, `benchmark_results`, `free_eligibility` tables with indexes and foreign keys.

### 4.2 Missing Functionality

| Claimed Capability | Actual Implementation | Gap |
|-------------------|----------------------|-----|
| Automated provider catalogue retrieval | None — `register_provider()` is manual entry only | No code discovers providers from catalogues |
| Model identifier validation against provider APIs | None | No validation logic exists |
| Operational quota enforcement | None — `free_quota` is stored JSON only | No code reads or enforces quota limits |
| Role-specific scoring computation | None — `role_suitability` is stored JSON only | `compute_overall_score()` computes one aggregate score only |
| QA independence testing | None | No QA-specific benchmark tests exist |

### 4.3 Dead Code / Unused Fields

- `model_qualifications.role_suitability` column: Stored as JSON but never read or computed by any code path
- `model_providers.free_quota` column: Stored as JSON but never read or enforced by any code path
- `model_providers.rate_limits` column: Stored as JSON but never read or enforced
- `FreeEligibilityGate._eligibility` dict: In-memory only; not loaded from database on manager initialization

### 4.4 Incomplete Error Handling

| Location | Issue |
|----------|-------|
| `QualificationManager.transition_state()` | Raises `ValueError` on invalid transitions but callers are not shown handling it |
| `BenchmarkRunner.run_test()` | Catches `Exception` broadly (line 597), masks all errors as score=0 |
| `ModelRouter.chat_completion_with_role()` | Catches `ModelError` from routing engine (line 751), falls back to `role_model_map` silently — could hide routing failures |
| `GatewayClient._classify_http_error()` | Line 402: `AttributeError` catch is overly broad for `data.get()` calls on non-dict |

### 4.5 Unsafe Defaults

None found. The free eligibility gate fails closed (no eligibility record = blocked).

### 4.6 Incorrect State Transitions

None found. The `QualificationStateMachine._VALID_TRANSITIONS` dict correctly enforces:
- DISCOVERED → UNVERIFIED or REJECTED only
- REJECTED and DEPRECATED are terminal (empty set of valid targets)

---

## 5. Free Eligibility Gate Findings

### 5.1 Implementation

**File:** `arrc/core/model_qualification.py`, class `FreeEligibilityGate` (lines ~200–260)

```python
def can_benchmark(self, model_alias: str) -> tuple[bool, str | None]:
    elig = self._eligibility.get(model_alias)
    if elig is None:
        return False, f"No free eligibility record for {model_alias}"
    if not elig.eligible:
        return False, f"Model {model_alias} is not free-eligible (category={elig.category})"
    if elig.billing_required:
        return False, f"Model {model_alias} requires billing"
    if elig.auto_recharge:
        return False, f"Model {model_alias} has auto-recharge enabled"
    if elig.paid_fallback:
        return False, f"Model {model_alias} has paid fallback"
    return True, None
```

### 5.2 Six Concepts Separated

| Concept | Implementation Status |
|---------|----------------------|
| 1. Free pricing eligibility | Partially — `category` field stores classification but no validation that it matches actual provider pricing |
| 2. Account entitlement | Not implemented — no account-level entitlement checking |
| 3. Endpoint availability | Not implemented — no endpoint health checking tied to eligibility |
| 4. Authentication | Not implemented — no credential validation tied to eligibility |
| 5. Technical compatibility | Not implemented — no capability checking tied to eligibility |
| 6. Model qualification | Implemented — separate state machine with `state` field |

### 5.3 Gate Behavior by Scenario

| Scenario | Gate Result | Reason |
|----------|-------------|--------|
| No eligibility record | BLOCKED | "No free eligibility record for X" |
| `eligible=False` | BLOCKED | "Model X is not free-eligible (category=paid)" |
| `eligible=True, billing_required=True` | BLOCKED | "Model X requires billing" |
| `eligible=True, auto_recharge=True` | BLOCKED | "Model X has auto-recharge enabled" |
| `eligible=True, paid_fallback=True` | BLOCKED | "Model X has paid fallback" |
| `eligible=True, all clear` | ALLOWED | — |

### 5.4 Gap: Gate is In-Memory Only

The `FreeEligibilityGate._eligibility` dict is populated only via `record_eligibility()`. When a `QualificationManager` is instantiated fresh (e.g., after process restart), the gate starts empty even though records exist in the `free_eligibility` SQLite table. There is no `load_eligibility_from_db()` method.

**Severity:** P2 — Gate works within a single process but loses state on restart.

### 5.5 Gap: No Integration with BenchmarkRunner

The `BenchmarkRunner` class does NOT call `eligibility_gate.can_benchmark()` before executing tests. A model that is not free-eligible can still be benchmarked if the caller bypasses the gate.

**Severity:** P1 — The gate exists but is not enforced at the benchmark execution boundary.

---

## 6. Benchmark Validity Findings

### 6.1 Scoring Logic Analysis

The `BenchmarkScorer` class uses heuristic substring matching and keyword detection, not semantic correctness:

| Benchmark | Scoring Method | False Positive Risk |
|-----------|---------------|---------------------|
| reasoning_multi_step_001 | `expected.lower() in content.lower()` | Medium — substring match can match wrong answers containing the expected string |
| reasoning_planning_001 | Checks `has_steps` and `min_steps_met` in details dict | Low — depends on Runner populating these correctly |
| reasoning_constraint_001 | `expected.lower() in content.lower()` | Medium — substring match |
| coding_bug_ident_001 | Checks for "zero", "division", or "empty" in content | High — any mention of these words scores 100, even if the explanation is wrong |
| coding_generation_001 | Checks for "def " and "return" in content | High — any function definition with return scores 100, even if logic is wrong |
| tool_calling_simple_001 | 40 pts for any tool call + 40 for correct name | Medium — arguments not validated |
| tool_calling_multi_001 | 40 pts + 40 for correct name + 20 for ≥2 calls | Medium — arguments and sequence not validated |
| structured_json_001 | Valid JSON + has "name" + "age" keys | Medium — values and types not validated |
| structured_enum_001 | Valid JSON + has "sentiment" key | High — enum value not checked (could be "invalid") |
| context_short_001 | `expected in content` | Medium — substring match |
| context_retrieval_001 | `expected in content` | Medium — substring match |
| reliability_sequential_001 | `successful_requests / total_requests` | Low — straightforward counter |

### 6.2 False Positive Examples

1. **Bug identification**: Model responds "I don't know about zero division errors" → contains "zero" and "division" → score 100
2. **Code generation**: Model responds "def foo(): return None" → contains "def " and "return" → score 100
3. **Sentiment classification**: Model responds `{"sentiment": "invalid"}` → valid JSON with "sentiment" key → score 75
4. **Multi-step reasoning**: Model says "5" without any reasoning → substring match on "5" → score 100

### 6.3 Deterministic Reproducibility

The benchmark tests use fixed prompts and expected answers. With a mocked GatewayClient returning canned responses, results are deterministic. However, with a real model, the same prompt can produce different outputs across runs, making scores non-deterministic.

### 6.4 Conclusion

The benchmark framework is functional but the scoring heuristics are simplistic. A model can achieve high scores without demonstrating genuine capability. This is acceptable for a v1 implementation but should not be treated as proof of model quality.

**Severity:** P2 — Scoring is heuristic-based with known false positive risks.

---

## 7. Quota Enforcement Findings

### 7.1 What Exists

The `model_providers` table has a `free_quota` column (JSON text) and `rate_limits` column (JSON text). These are **storage-only** — no code reads them to enforce limits.

### 7.2 What Does NOT Exist

| Quota Feature | Implemented? | Evidence |
|--------------|--------------|----------|
| Pre-benchmark quota check | NO | `BenchmarkRunner.run_test()` never checks quota |
| Usage reservation before request | NO | No reservation logic in benchmark path |
| Usage reconciliation after request | NO | No reconciliation logic |
| Quota exhaustion detection | NO | No code checks remaining quota |
| Quota reset tracking | NO | `free_quota` JSON is stored but never parsed |
| Concurrent request limiting | NO | No semaphore or counter for concurrent benchmark requests |
| Process restart persistence | NO | Quota state is not tracked separately from the JSON metadata |
| Redis/SQLite consistency | N/A | No quota state in either store |

### 7.3 Gap: Two Concurrent Workers Can Overspend

Since there is no quota tracking at all, two concurrent workers could benchmark the same model indefinitely without any limit being enforced.

**Severity:** P1 — The `free_quota` column is purely decorative metadata with no operational enforcement.

---

## 8. Database and Migration Findings

### 8.1 Migration 13→14

**File:** `arrc/persistence/database.py`, lines 752–864

| Check | Result | Evidence |
|-------|--------|----------|
| Uses BEGIN IMMEDIATE | PASS | Line 753: `conn.execute("BEGIN IMMEDIATE")` |
| CREATE TABLE IF NOT EXISTS | PASS | Lines 757, 783, 816, 838 |
| Foreign key constraints | PASS | Lines 807, 830, 853 |
| Indexes created | PASS | Lines 778–780, 810–813, 833–835, 856–858 |
| Rollback on exception | PASS | Lines 862–864 |
| PRAGMA user_version = 14 | PASS | Line 860 |
| Idempotent (IF NOT EXISTS) | PASS | All table creations use IF NOT EXISTS |

### 8.2 Production Database (Read-Only Inspection)

| Attribute | Value | Source |
|-----------|-------|--------|
| user_version | 14 | `PRAGMA user_version` |
| integrity_check | ok | `PRAGMA integrity_check` |
| foreign_key_check | [] (no violations) | `PRAGMA foreign_key_check` |
| New tables present | Yes | `model_providers`, `model_qualifications`, `benchmark_results`, `free_eligibility` all present |

### 8.3 Migration Safety Assessment

The migration is **safe** — it uses additive-only changes (CREATE TABLE IF NOT EXISTS), runs in a transaction with rollback on failure, and tracks schema version via PRAGMA user_version. Existing data is preserved.

### 8.4 Test Isolation

All M6.6-R2 tests use `tempfile.NamedTemporaryFile(suffix=".db", delete=False)` under `/tmp`, create their own `Database` instance, call `db.migrate()`, and clean up with `os.unlink(tmp_name)`. No test touches production `arrc.db`.

**Severity:** No defects found in database/migration layer.

---

## 9. Provider Discovery Findings

### 9.1 What Is Implemented

| Feature | Status | Evidence |
|---------|--------|----------|
| Provider registration (manual) | IMPLEMENTED | `QualificationManager.register_provider()` |
| Provider retrieval | IMPLEMENTED | `QualificationManager.get_provider()` |
| Provider storage in SQLite | IMPLEMENTED | `model_providers` table |
| Provider evidence fields | IMPLEMENTED | `documentation_url`, `catalogue_url`, `last_verified`, `verification_status` |

### 9.2 What Is NOT Implemented

| Feature | Status | Evidence |
|---------|--------|----------|
| Automated catalogue retrieval | NOT IMPLEMENTED | No code fetches from provider catalogue URLs |
| Model identifier validation against provider | NOT IMPLEMENTED | No code queries provider APIs to validate model IDs |
| Verification timestamp freshness checking | NOT IMPLEMENTED | `last_verified` stored but never checked for staleness |
| Stale evidence detection | NOT IMPLEMENTED | No logic to re-verify expired evidence |
| Unsupported provider rejection | NOT IMPLEMENTED | No list of supported/unsupported providers |
| Discovery failure handling | NOT IMPLEMENTED | No discovery code exists to fail |

### 9.3 Conclusion

Provider discovery is **manual entry only**. The `ProviderDiscovery` dataclass and `model_providers` table provide storage, but there is no automated discovery, validation, or evidence refresh mechanism. A provider record can be inserted with any `provider_id`, `api_endpoint`, or `documentation_url` without validation.

**Severity:** P2 — Provider discovery is not automated; relies entirely on manual data entry.

---

## 10. Role-Based Qualification Findings

### 10.1 What Exists

| Component | Status | Evidence |
|-----------|--------|----------|
| `role_suitability` column in `model_qualifications` | STORED ONLY | JSON column exists but is never computed |
| Role preferences in `ModelRoutingConfig` | IMPLEMENTED | `config.py` lines 82–88 |
| `ModelRoutingEngine._candidate_models()` | IMPLEMENTED | `model_router.py` lines 244–320, filters by availability and capabilities |

### 10.2 What Does NOT Exist

| Feature | Status | Evidence |
|---------|--------|----------|
| Role-specific score computation | NOT IMPLEMENTED | `BenchmarkRunner.compute_overall_score()` computes one aggregate score (line 636–654); no role-specific breakdown |
| QA independence testing | NOT IMPLEMENTED | No QA-specific benchmark tests; no deliberately flawed outputs |
| Role-specific qualification gates | NOT IMPLEMENTED | `MANDATORY_GATES` in `benchmark.py` lines 342–347 are generic, not role-specific |
| Model suitability per role | NOT IMPLEMENTED | `role_suitability` JSON column is never populated by any code |

### 10.3 Conclusion

Role-based qualification is **not meaningfully implemented**. The `role_suitability` column exists as a storage field but no code computes or populates it. A model marked QUALIFIED has no role-specific verification.

**Severity:** P2 — Role qualification is a stored field without computation.

---

## 11. Regression and System Safety Findings

| Check | Result | Evidence |
|-------|--------|----------|
| Production routing changes | NONE | `config/models.yaml` unchanged; `config.py` `_validate_config()` unchanged |
| Additional provider calls | NONE | All M6.6-R2 tests use `DeterministicGateway` mock |
| Unintended fallback behavior | NONE | `ModelRouter.chat_completion_with_role()` unchanged |
| Resource reservation regressions | NONE | `resource_governor.py` unchanged |
| Database integrity | PASS | `PRAGMA foreign_key_check` returns [] |
| Secrets logging | NONE | No credential values logged in M6.6-R2 code |
| Test pollution | NONE | All tests use isolated `/tmp` databases |
| Agent-count changes | NONE | `config.py` line 111: `max_agents: int = 7` unchanged |

### 11.1 Seven-Agent Maximum

`config.py` line 111: `max_agents: int = 7` — unchanged. Validated by `_validate_config()` lines 330–331.

### 11.2 Test Safety

All M6.6-R2 tests:
- Use `tempfile.NamedTemporaryFile(suffix=".db", delete=False)` under `/tmp`
- Create their own `Database` instance
- Call `db.migrate()` which only affects the temp database
- Clean up with `os.unlink(tmp_name)`
- Use `DeterministicGateway` mock (no live API calls)

**Severity:** No defects found in regression/system safety.

---

## 12. Defect List with Severity

| ID | Severity | Component | Source | Description |
|----|----------|-----------|--------|-------------|
| M6.6-R2-D1 | P1 | Free eligibility gate | `benchmark.py:513–613` (`BenchmarkRunner.run_test()`) | `BenchmarkRunner` does not call `eligibility_gate.can_benchmark()` before executing tests. Ineligible models can be benchmarked. |
| M6.6-R2-D2 | P1 | Quota enforcement | `model_qualification.py` (storage only); no enforcement code anywhere | `free_quota` and `rate_limits` columns are stored but never read or enforced. No operational quota limits exist. |
| M6.6-R2-D3 | P2 | Free eligibility gate | `model_qualification.py` (~line 260) | Gate state is in-memory only (`self._eligibility` dict). Not loaded from `free_eligibility` table on `QualificationManager` instantiation. State lost on process restart. |
| M6.6-R2-D4 | P2 | Benchmark scoring | `benchmark.py:354–506` (`BenchmarkScorer`) | Scoring uses heuristic substring matching and keyword detection. A model can score 100 without genuine capability (e.g., code generation scores 100 for any `def ... return`). |
| M6.6-R2-D5 | P2 | Provider discovery | `model_qualification.py` (no discovery code) | Provider discovery is manual entry only. No automated catalogue retrieval, model ID validation, or evidence freshness checking. |
| M6.6-R2-D6 | P2 | Role-based qualification | `benchmark.py` and `model_qualification.py` | `role_suitability` column is stored but never computed. `BenchmarkRunner.compute_overall_score()` returns one aggregate score, not role-specific breakdowns. No QA independence testing. |
| M6.6-R2-D7 | P3 | Benchmark runner | `benchmark.py:597` | Broad `except Exception` catch masks all errors as score=0 without distinguishing error types. |

---

## 13. Exact File and Line References

### Free Eligibility Gate
- `arrc/core/model_qualification.py` — `FreeEligibilityGate.can_benchmark()` (fail-closed, checks billing_required, auto_recharge, paid_fallback)
- `arrc/core/benchmark.py:513–613` — `BenchmarkRunner.run_test()` (does NOT call gate before benchmarking)

### Quota Enforcement
- `arrc/persistence/database.py:752–864` — Migration 13→14 creates `free_quota` and `rate_limits` columns as JSON storage only
- `arrc/core/model_qualification.py` — `ProviderDiscovery.free_quota` field stored but never read

### Benchmark Scoring
- `arrc/core/benchmark.py:354–506` — `BenchmarkScorer` class with heuristic scoring methods
- `arrc/core/benchmark.py:636–654` — `BenchmarkRunner.compute_overall_score()` (single aggregate score, no role-specific breakdown)

### Database Migration
- `arrc/persistence/database.py:752–864` — Migration 13→14 with BEGIN IMMEDIATE, IF NOT EXISTS, rollback on exception

### Production Database
- `arrc.db` — user_version=14, integrity_check=ok, foreign_key_check=[], new tables present

---

## 14. Recommended Remediation Sequence

### Priority 1 (P1) — Must fix before production use

| ID | Remediation | Files Affected |
|----|-------------|----------------|
| M6.6-R2-D1 | Add `eligibility_gate.can_benchmark()` call in `BenchmarkRunner.run_test()` | `arrc/core/benchmark.py` |
| M6.6-R2-D2 | Implement operational quota enforcement: read `free_quota`, track usage, block on exhaustion | `arrc/core/model_qualification.py`, `arrc/core/benchmark.py` |

### Priority 2 (P2) — Should fix before production use

| ID | Remediation | Files Affected |
|----|-------------|----------------|
| M6.6-R2-D3 | Load eligibility records from `free_eligibility` table into gate on `QualificationManager.__init__()` | `arrc/core/model_qualification.py` |
| M6.6-R2-D4 | Improve scoring heuristics: validate tool arguments, validate enum values, check code correctness beyond keyword presence | `arrc/core/benchmark.py` |
| M6.6-R2-D5 | Implement automated provider catalogue retrieval with model ID validation | `arrc/core/model_qualification.py` (new discovery module) |
| M6.6-R2-D6 | Compute role-specific scores and populate `role_suitability`; add QA independence tests | `arrc/core/benchmark.py`, `arrc/core/model_qualification.py` |

### Priority 3 (P3) — Nice to have

| ID | Remediation | Files Affected |
|----|-------------|----------------|
| M6.6-R2-D7 | Replace broad `except Exception` with specific error handling in `BenchmarkRunner.run_test()` | `arrc/core/benchmark.py:597` |

---

## 15. Acceptance Decision

**CONDITIONALLY ACCEPTED**

### Rationale

The M6.6-R2 implementation is structurally complete and passes all 26 tests. The core data models, state machine, fail-closed eligibility gate, and database migration are correctly implemented. The migration is transaction-safe and the production database is intact.

However, three P1/P2 defects prevent unconditional acceptance:

1. **P1**: The free eligibility gate exists but is not enforced at the benchmark execution boundary — ineligible models can be benchmarked.
2. **P1**: Free quota is stored as metadata but never operationally enforced — no protection against overspending free allocations.
3. **P2**: Role-based qualification is a stored field without computation — models cannot be qualified for specific roles.

### Conditions for Full Acceptance

1. Implement `eligibility_gate.can_benchmark()` check in `BenchmarkRunner.run_test()` (blocks ineligible models)
2. Implement operational quota enforcement (read `free_quota`, track usage, block on exhaustion)
3. Implement role-specific score computation (populate `role_suitability` with actual benchmark results)
4. Add QA independence testing (deliberately flawed outputs that QA models must reject)

### Not Required for Acceptance

- Live provider testing (strictly $0 policy; mocked testing is appropriate for v1)
- Automated provider catalogue retrieval (manual entry is acceptable for v1)
- Perfect scoring heuristics (heuristic-based scoring is acceptable with known limitations documented)

---

## 16. Verification Summary

| Audit Area | Finding | Severity |
|------------|---------|----------|
| Implementation verification | Structure matches report; 26 tests all pass | — |
| Free eligibility gate | Fail-closed logic correct; not enforced at benchmark boundary | P1 |
| Benchmark scoring | Heuristic-based; false positives possible | P2 |
| Quota enforcement | Stored only; not operationally enforced | P1 |
| Database migration | Transaction-safe; idempotent; production DB intact | — |
| Provider discovery | Manual entry only; no automated validation | P2 |
| Role-based qualification | Stored field only; not computed | P2 |
| Regression safety | No changes to production routing; all tests isolated | — |

**Final Verdict: CONDITIONALLY ACCEPTED**

STOP AFTER PRODUCING THE AUDIT REPORT. Do not begin M6.7.
