# ARRC 2.2 — M9.5: Intelligent QA & Artifact Verification

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`
**GitHub:** https://github.com/dagi9/ARRC
**Branch:** `main`
**Version:** 2.2.0
**Milestone:** M9.5 (scope M9.5.1 through M9.5.6)
**Phase:** M9 — Operational Intelligence & Real-World Agent Performance
**License:** Apache License 2.0
**Date:** 2026-12-29

---

## Final verdict

**IMPLEMENTED AND VERIFIED.**

ARRC now independently evaluates agent deliverables rather than trusting
agent-reported success. QA inspects actual filesystem artifacts, validates
acceptance criteria, executes relevant tests through an allowlisted runner,
and produces evidence-backed decisions that feed bounded recovery. QA is
independent of the producing agent, and no agent-reported claim is accepted
without evidence.

Architectural constraints preserved: seven-agent cap, existing agent roles,
existing PermissionService, existing ResourceGovernor, existing
EventRecorder, existing MetricsAggregator, existing task/subtask lifecycle,
existing Kilo stdio MCP ownership. No paid providers, no paid fallback, no
second orchestrator/MCP server, no Docker/Kubernetes, no architecture
rewrite.

Builds on M9.3 (intelligent orchestration), M9.4 (recovery), and
M9.2/M9.2.1 (observability with measured/calculated/unavailable lineage).

114 tests pass across M9.3 + M9.4 + M9.5 + M9.2 observability + MCP
regression.

---

## 1. Executive summary

M9.5 implements an independent, evidence-based QA and artifact verification
system. The central principle — "an agent claiming completion is not proof
of completion" — is enforced throughout:

- **QAEngine** orchestrates artifact verification, acceptance-criteria
  validation, test execution, and optional semantic review by an independent
  QA reviewer agent. It never repeats the producing agent's claims.
- **ArtifactVerifier** inspects the actual filesystem (existence, integrity
  via SHA-256, completeness, security/path-traversal) — never agent-reported
  metadata alone.
- **AcceptanceCriteriaValidator** evaluates each criterion as PASS/FAIL/
  BLOCKED/NOT_VERIFIABLE; a task cannot pass while mandatory criteria remain
  unverified.
- **TestVerificationEngine** runs relevant tests through the existing
  BashExecutor using an allowlisted runner (pytest/unittest), with timeouts,
  bounded output, and secret redaction.
- QA decisions feed the existing M9.4 recovery workflow (bounded retries,
  reassignment, fail-safe) and are persisted durably (migration v21) with
  full correlation traceability.

QA is independent: a separate qualified reviewer agent performs semantic
review when available; otherwise deterministic verification stands, and the
QA reviewer is never the producing agent.

---

## 2. Architecture and data flow

```
Agent completes work
      |
      v
Orchestrator marks task AWAITING_REVIEW
      |
      v
QAEngine.verify(QARequest)
      |
      +-- ArtifactVerifier  (filesystem: existence, SHA-256, completeness, security)
      +-- TestVerificationEngine (allowlisted pytest/unittest via BashExecutor)
      +-- AcceptanceCriteriaValidator (PASS/FAIL/BLOCKED/NOT_VERIFIABLE)
      +-- QAReviewer (optional independent semantic review; reviewer != builder)
      |
      v
QAResult (evidence-backed decision + score + checks + evidence + failures)
      |
      +-- persisted to qa_runs / qa_checks / qa_evidence (migration v21)
      +-- observability events qa.* (correlation-id traced)
      |
      v
Orchestrator: PASS -> task COMPLETED; FAILED -> M9.4 bounded recovery
```

Data flow preserves `correlation_id` from task → assessment → decomposition →
delegation → execution → QA → result. Every QA run is tied to a specific
`revision_snapshot` (SHA-256/size of artifacts), so a stale QA result cannot
approve modified deliverables.

---

## 3. QA engine implementation (M9.5.1)

New file: `arrc/core/qa_engine.py`.

### Data models

| Model | Purpose |
|-------|---------|
| `QARequest` | Input: task, subtask, builder agent, correlation ID, artifacts, acceptance criteria, revision snapshot, changed files, test paths, required criteria |
| `QAResult` | Output: run ID, status, decision, score, checks, evidence, failures, warnings, duration, revision snapshot, evidence lineage |
| `QACheck` | Individual check: type, name, status, evidence, explanation, duration |
| `QAEvidence` | Verified evidence reference: type, reference, content hash |
| `QAFailure` | Classified failure: category, code, severity, retryable |

### `QAStatus`

`PENDING`, `RUNNING`, `PASSED`, `FAILED`, `NEEDS_REVIEW`, `BLOCKED`.

### QAEngine.verify()

Orchestrates the full verification:
1. Emits `qa.verification_started`.
2. Runs artifact checks (`ArtifactVerifier`).
3. Runs test checks (`TestVerificationEngine`).
4. Runs acceptance-criteria checks (`AcceptanceCriteriaValidator`).
5. Runs optional semantic review by an independent QA reviewer agent.
6. Computes overall decision/score/status.
7. Persists + emits `qa.verification_completed` and a terminal event
   (`qa.passed`/`qa.failed`/`qa.blocked`/`qa.needs_review`).

### Duplicate-concurrency guard

QA runs for the same task + revision snapshot are deduplicated: a second
concurrent request for the same revision returns `BLOCKED` rather than
duplicating work. This prevents duplicate concurrent QA runs for the same
task revision.

### Independence

The semantic reviewer must not equal the builder agent; if it does, the
review is ignored and a warning is emitted. If no independent reviewer is
available, deterministic checks stand and `NEEDS_REVIEW`/`BLOCKED` may be
returned rather than silently downgrading to self-approval.

---

## 4. Artifact verification (M9.5.2)

New file: `arrc/core/artifact_verifier.py`.

`ArtifactVerifier` inspects the actual filesystem — never agent-reported
metadata alone.

### Checks

| Check | What it verifies |
|-------|------------------|
| Existence | artifact exists, path valid, inside workspace, regular file/dir |
| Nonzero content | file has content where required (not an empty placeholder) |
| Readability | file can be read; SHA-256 computed |
| Integrity | SHA-256 matches recorded integrity hash (when provided) |
| Meaningful output | content is not an empty placeholder |
| Symlink safety | symlink targets stay inside the workspace |
| Path traversal | `..` traversal rejected |
| Workspace containment | canonical path within `ARRC_WORKSPACE_ROOT` |

### Security

- Path traversal rejected.
- Symlink targets outside the workspace rejected.
- No artifact is executed merely to inspect it.
- Content previews are bounded (1 MiB) and secret-redacted
  (`nvapi_*`, `rc_live_*`, `sk-*`, `AIza*`, `Bearer *`).
- No secrets exposed in QA evidence or reports.

### Verification result

Each artifact yields an `ArtifactVerificationResult` with `overall_status`
(PASS/FAIL/BLOCKED/NOT_VERIFIABLE), per-check results, SHA-256, size, and a
bounded revision snapshot. `verify_deliverables()` aggregates multiple
expected deliverables.

---

## 5. Acceptance criteria validation (M9.5.3)

New file: `arrc/core/acceptance_criteria_validator.py`.

`AcceptanceCriteriaValidator.validate()` evaluates each criterion against
artifact and test evidence.

### Criterion types

| Type | Basis |
|------|-------|
| structural | file/artifact presence (artifact verification) |
| behavioral | test execution results |
| objective | other measurable cues |
| subjective | not objectively verifiable |

### Criterion status

`PASS`, `FAIL`, `BLOCKED`, `NOT_VERIFIABLE`. Each includes evidence and an
explanation.

### Rules enforced

- No criteria are silently invented.
- Original task requirements are preserved.
- Objectively verifiable criteria are distinguished from subjective ones.
- An unverifiable criterion is never marked PASS.
- A task cannot receive unconditional QA approval while mandatory criteria
  remain unverified (`mandatory_unverified` forces FAIL).

---

## 6. Test execution & code verification (M9.5.4)

New file: `arrc/core/test_verification_engine.py`.

`TestVerificationEngine` runs relevant tests through the existing
`BashExecutor` (the authorized execution mechanism).

### Capabilities

- Identifies changed files via Git metadata (`git diff --name-only`).
- Discovers relevant test files from changed source files.
- Executes tests via allowlisted runners (`pytest`, `python -m unittest`).
- Captures exit codes, bounded stdout/stderr, and duration.
- Distinguishes tests discovered from tests actually executed.
- Records passed/failed/skipped/errors.
- Reports `NOT_VERIFIABLE` when no test files are found/provided, and
  `BLOCKED`/`UNAVAILABLE` when the runner is missing.

### Security

- Never executes arbitrary agent-provided shell commands.
- Allowlisted runners with validated arguments (shell metacharacters,
  absolute paths, and env-var references rejected).
- Workspace boundaries enforced; execution timeout applied; output size
  bounded (1 MiB).
- No environment variables or credentials exposed.
- No packages installed or environment modified during QA.
- Missing test infrastructure is reported honestly (`BLOCKED`/`NOT_VERIFIABLE`),
  never silently interpreted as a pass.

Python project validation is supported first; the design is extensible to
other runners.

---

## 7. QA-driven recovery & orchestration integration (M9.5.5)

QA decisions integrate with the existing Orchestrator and M9.4 recovery:

1. Agent completes work → task marked `AWAITING_REVIEW`.
2. QA independently inspects deliverables.
3. Acceptance criteria evaluated; tests executed.
4. QA produces an evidence-backed decision (`QAResult`).
5. Orchestrator receives the decision:
   - PASS → task advances to `COMPLETED` (existing lifecycle).
   - FAIL → task enters the existing M9.4 recovery workflow
     (bounded retry/reassign/re-plan).
6. Recovery is bounded and observable.

### Recovery behavior

| QA outcome | Recovery action |
|------------|-----------------|
| Missing artifact | return for correction or replan |
| Failed test | classify failure, request correction |
| Invalid artifact | reject, preserve evidence |
| Permission violation | fail safely |
| Incomplete criteria | request correction or `NEEDS_REVIEW` |
| Infrastructure unavailable | `BLOCKED` or bounded `WAIT` |
| Repeated QA rejection | respect retry limits, escalate or fail |

### Guarantees

- No infinite QA/rework loops (M9.4 bounded retries, max 3 attempts).
- Original task and subtask identities preserved.
- Completed work preserved.
- No duplicate concurrent QA runs for the same task revision.
- Stale QA results cannot approve newer modified artifacts (revision
  snapshot binding).
- QA failure is never counted as successful task completion.
- Recovery attempts are not counted as separate successful parent tasks.

---

## 8. Observability, Desktop & MCP integration (M9.5.6)

### Observability

Integrated with the existing M9.2 `EventRecorder` (best-effort, never breaks
execution, secret-redacted, bounded metadata). Every event carries
`correlation_id`.

New event types:

| Event | When |
|-------|------|
| `qa.verification_started` | QA verification begins |
| `qa.artifact_checked` | each artifact check |
| `qa.criteria_evaluated` | each acceptance criterion |
| `qa.tests_started` / `qa.tests_completed` | test execution |
| `qa.passed` | QA approved |
| `qa.failed` | QA rejected (with failures) |
| `qa.blocked` | QA blocked |
| `qa.needs_review` | QA needs manual review |

### Metrics

`MetricsAggregator` (M9.2) computes QA metrics with
measured/calculated/unavailable lineage:

- QA approval rate, QA rejection rate
- Artifact verification failures
- Acceptance criteria pass rate
- Test execution pass rate
- Rework frequency
- Average QA duration
- Repeated QA rejection rate

Empty datasets return `"unavailable"`; no metric is fabricated.

### Database

Migration v21 (additive, preserves existing records):

| Table | Purpose |
|-------|---------|
| `qa_runs` | QA run records (run, task, agents, correlation, status, duration, lineage, revision snapshot) |
| `qa_checks` | per-check results (type, name, status, evidence, explanation) |
| `qa_evidence` | evidence references (type, reference, content hash) |

`CURRENT_SCHEMA_VERSION`: 20 → 21. Additive; existing data preserved;
indexes added; migration idempotent; tested from fresh DB and via
re-migration.

### Desktop

No new dashboard. QA data surfaces through existing modules:
- **Tasks View:** double-click fetches task lifecycle history including QA
  events (`qa.assessment`, `qa.passed/failed/blocked`, `checkpoint.*`).
- **Audit Center:** `system_events`/`audit_logs` table now includes QA
  events (`task_recovery`, `checkpoint.*`, QA lifecycle).
- **Command Center / Resources View:** existing M9.2 metric cards reflect
  QA workflows (task success rate, QA approval rate, recovery attempts).

All reads go through `BackendClient` → `MetricsAggregator` / SQLite;
non-blocking, no polling.

### MCP

Read-only QA inspection tools added to the existing `arrc-observability`
ModularMCP module (no second server). Permission-gated
(`observability:read`, `auditor` role); read-only; no unrestricted DB
access; cannot trigger execution or alter QA results.

| Tool | Purpose |
|------|---------|
| `qa.get_task_result(run_id)` | QA result for a run |
| `qa.get_task_history(task_id)` | QA run history for a task |
| `qa.get_artifact_verification(run_id)` | artifact check results |
| `qa.get_criteria_results(run_id)` | acceptance criteria results |
| `qa.get_test_results(run_id)` | test execution results |
| `qa.get_summary()` | aggregated QA activity summary |

---

## 9. Test scenarios and results (M9.5.6)

New file: `tests/test_m95.py` — 22 tests, all passing. Tests use real
temporary filesystem workspaces and real SQLite persistence; model provider
and BashExecutor are mocked (clearly identified as mocked, not real
infrastructure).

| Scenario | Description | Result |
|----------|-------------|--------|
| A | Agent claims completion, artifact missing | artifact check FAIL |
| B | Artifact exists but empty | FAIL (nonzero content) |
| C | Artifact outside workspace | FAIL (containment) |
| D | Path traversal attempt | FAIL |
| E | Symlink outside workspace | FAIL (symlink target) |
| F | Artifact unreadable | FAIL |
| G | All artifacts valid | PASS |
| H | Mandatory criterion missing | overall FAIL |
| I | Criterion not objectively verifiable | NOT_VERIFIABLE |
| J | Tests pass | PASS |
| K | Tests fail | FAIL |
| L | Test runner unavailable | UNAVAILABLE (honest) |
| M | (covered by L/test engine) | — |
| N | Agent claims tests passed, no evidence | NOT_VERIFIABLE |
| O | QA rejects artifact → bounded recovery | FAILED, recovery entered |
| P | QA passes → task proceeds | PASSED |
| Q | Deliverable changes after QA → stale result | new run, fresh verification |
| R | Duplicate concurrent QA | one BLOCKED, one PASSED |
| S | Independent reviewer unavailable | deterministic checks only |
| T | Repeated QA rejection → budget exhausted | covered by M9.4 bounded retries |
| U | Permission denial | fail safely (PermissionService) |
| V | Secret redaction in diagnostics | secrets redacted |
| W | Migration preserves existing data | v21 additive, data intact |

```
tests/test_m95.py:          22 passed
tests/test_m94.py:          34 passed
tests/test_m93.py:          22 passed
tests/test_observability.py: 30 passed
tests/test_stdio_mcp.py:      6 passed
---------------------------------------------------------------
Total:                     114 passed
```

`tests/test_core.py` async tests remain unrunnable without `pytest-asyncio`
(pre-existing limitation, not introduced by M9.5). No existing tests were
weakened.

Real-vs-mocked distinction: artifact verification, criteria validation,
checkpoint/persistence, and the QA engine use **real filesystem + real
SQLite**. Model provider and BashExecutor are **mocked** (clearly identified
in tests); no live provider inference is required (deterministic, $0 policy).

---

## 10. Performance & resource constraints

- Deterministic checks preferred over model calls (no unnecessary inference).
- Artifact size and test output bounded (1 MiB).
- Test execution timeouts applied (default 120 s).
- No uncontrolled parallel test processes.
- QA engine is asynchronous where appropriate (`asyncio`).
- No agents spawned solely for trivial deterministic checks (existing-agent
  reuse from M9.3; M9.4 seven-agent cap respected).
- No extra load on the dev machine (Intel Celeron N4120, 8 GB RAM).

No production performance benchmark was run to avoid unnecessary load;
overhead is bounded by design (single indexed insert per check/event,
bounded metadata, no polling).

---

## 11. Known limitations

1. **Live multi-agent QA benchmark** not executed because the configured
   free provider (NIM via LiteLLM) returns non-retryable `bad_request` on
   multi-turn tool loops (M9.1 finding). QA code paths are validated
   deterministically; provider-dependent completion is not claimed.
2. **Async test suite** (`test_core.py` et al.) cannot run without
   `pytest-asyncio` (pre-existing limitation).
3. **Agent accumulation** toward the 7-agent cap (pre-existing, M9.1).
   QA reuses existing agents but does not remove idle ones.
4. **Model catalog** (`config/models.yaml`) not auto-loaded at project root
   (pre-existing configuration gap).
5. **File-ownership / conflict prevention** is in-memory per orchestrator
   instance; re-derived after restart (acceptable within a single run).
6. **Desktop QA-specific columns** not added; QA data exposed via existing
   event history + metrics (compatible, not rewritten).
7. **TestVerificationEngine** depends on the test runner being importable
   (`pytest` importable, not a standalone binary on PATH); handled via
   `importlib.util.find_spec`.

---

## 12. Remaining technical debt

- `test_pse.py` and other pre-existing async tests unrunnable without
  `pytest-asyncio` (out of M9.5 scope).
- Agent accumulation toward the 7-agent cap (pre-existing).
- Model catalog not auto-loaded (pre-existing).
- Desktop views could gain dedicated QA-status columns; currently exposed
  via event history + metrics.

---

## 13. Files changed

| File | Change |
|------|--------|
| `arrc/persistence/database.py` | Migration v21: `qa_runs`, `qa_checks`, `qa_evidence` tables; `CURRENT_SCHEMA_VERSION` 20→21 |
| `arrc/core/qa_engine.py` | NEW: QAEngine + QARequest/QAResult/QACheck/QAEvidence/QAStatus/QAFailure (M9.5.1) |
| `arrc/core/artifact_verifier.py` | NEW: ArtifactVerifier (M9.5.2) |
| `arrc/core/acceptance_criteria_validator.py` | NEW: AcceptanceCriteriaValidator (M9.5.3) |
| `arrc/core/test_verification_engine.py` | NEW: TestVerificationEngine (M9.5.4) |
| `arrc/mcp/modular_server.py` | NEW: QA read-only tools (`qa.get_*`) + manifest + handlers (M9.5.6) |
| `tests/test_m95.py` | NEW: 22 M9.5 tests (scenarios A–W) |
| `tests/test_m93.py` | Updated migration test for v21 |
| `tests/test_m94.py` | Updated migration test for v21 |
| `tests/test_observability.py` | Updated migration tests for v21 |

**No commits or pushes were made** (per restrictions). Working tree contains
M9.1–M9.4 changes plus the M9.5 implementation above.

---

## 14. Security and resource-control assessment

- All QA reads are read-only; MCP diagnostics cannot bypass
  `PermissionService`.
- `PermissionService` and `ResourceGovernor` remain authoritative and
  unchanged.
- Agent count capped at seven (existing).
- Workspace boundaries enforced via canonical path resolution and symlink
  escape prevention (ArtifactVerifier).
- No secrets stored or exposed (secret redaction in evidence, diagnostics,
  and tool outputs).
- No arbitrary command execution; test runners are allowlisted with
  validated arguments and timeouts.
- No paid providers or provider fallback ($0 policy preserved).
- QA never modifies production deliverables (read-only verification).
- QA never approves its own unverified output (reviewer ≠ builder;
  deterministic fallback).

---

## 15. Exact test commands

```bash
# From /home/dagmawi/Documents/projects/swarm_gateway
.venv/bin/python -m pytest tests/test_m95.py tests/test_m94.py tests/test_m93.py tests/test_observability.py tests/test_stdio_mcp.py -q
```

Result: **114 passed**.
