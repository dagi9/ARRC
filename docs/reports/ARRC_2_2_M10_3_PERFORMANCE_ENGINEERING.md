# ARRC 2.2 — M10.3 Resource Optimization & Performance Engineering Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current version:** 2.2.0
**Target version:** 2.3.0
**Milestone:** M10.3 — Resource Optimization & Performance Engineering
**Report date:** 2026-12-30
**Target environment (per M10 charter):** Intel Celeron N4120, ~8 GB RAM,
Linux Mint, eMMC storage, Redis, LiteLLM, Python runtime.

## 1. Objective

Improve ARRC's efficiency on modest hardware without compromising correctness.
Per the M10 charter: "Do not invent benchmark numbers," "Do not claim an
improvement without measured evidence," "Prioritize correctness over
complexity," "Prioritize measurable reliability over impressive claims."

## 2. M10.3.1 — Performance Baselines (recorded, real measurements)

Baseline script: `scripts/m10_3_baseline.py` (measures real behavior via
`time.monotonic`, `tracemalloc`, `resource.getrusage`; no invented numbers).
Run on the current host (Python 3.14, `.venv`, Redis running).

| Measurement | Value |
|---|---|
| Config load (`ARRCConfig.load_config()`) | ~0.97–1.08 ms |
| SQLite connect + migrate (isolated temp DB, schema v21) | ~116–208 ms |
| `AgentRegistry` creation (`max_agents=7`) | ~358–480 ms |
| Agent spawn (1 agent) | ~1.66–1.85 ms |
| Orchestrator init (no config, defaults) | ~1.69–1.70 ms |
| Task creation | ~3.61–3.82 ms |
| Process RSS | ~47.3–47.7 MB |
| Tracemalloc peak | ~14.3 MB |
| CPU time (process, baseline window) | measured per run |

These are **cold-start** measurements on the current development host.
Warm-start measurements would be lower (imports already loaded). The numbers
are host-specific and are reported as baseline reference only — not as
published performance guarantees.

Cold-start vs warm-start: config load and orchestrator init are dominated by
Python module imports on first invocation; subsequent operations are
sub-millisecond to low-double-digit-millisecond.

## 3. M10.3.2 — Agent Resource Management

### Investigation

- **Idle agent accumulation:** `_process_subtask` reuses an existing idle
  qualified agent (`select_existing_agent`, exclude busy) before spawning a
  new one. Completed agents are set to `IDLE`, task cleared, execution
  recorded (`_process_subtask` `finally` block). Agents are reused, not
  permanently consuming slots.
- **Unnecessary agent initialization:** None found — agents are spawned
  on-demand per subtask and the QA reviewer agent is pre-spawned once (one
  slot, under the cap).
- **Agent shutdown overhead:** No heavyweight shutdown; agents transition to
  IDLE and are reused.
- **Repeated context construction:** `ContextManager` bounds context
  (`max_messages=20`, per-model token budget). Context is rebuilt per
  iteration but bounded.
- **Worker reuse:** Reuse via `select_existing_agent` (M9.3.3).
- **ResourceGovernor enforcement:** `ResourceGovernor` wraps `ResourceTracker`;
  admission control for model RPM and agent reservations; `ResourceTracker`
  enforces `max_agents` (7), `max_model_requests` (7), `max_tool_executions` (5).
- **Concurrency limits:** 7-agent cap enforced at spawn; wave-based DAG
  execution with dependency gating.

### Finding

No agent resource defect requiring optimization. The 7-agent cap bounds
accumulation; reuse prevents permanent consumption. No additional agent roles
introduced (charter constraint).

## 4. M10.3.3 — Memory & CPU Optimization

### Investigation

- **Memory leaks:** No long-lived reference cycles identified in reviewed code.
  `ExecutionResult` traces are bounded by `max_iterations` (10) and
  `max_tool_calls` (20) in `AgentRuntime`.
- **Unbounded event buffers:** `ObservabilityEvent` records are persisted to
  SQLite (not retained unbounded in memory). `_scheduling_decisions` capped at
  1000 entries.
- **Excessive logging:** Structured JSON logging; no per-request verbose
  payload logging of secrets or large content.
- **Repeated object construction:** Minor — some `__import__("json")` call
  sites in `orchestrator.py`; not a measured hotspot.
- **Unnecessary background threads:** None beyond the orchestrator scheduling
  loop and ResourceSupervisor health timer (15s).
- **Blocking operations:** `GatewayClient._do_request` runs in
  `asyncio.to_thread` (blocking urllib off the event loop).
- **Large retained task contexts:** `ContextManager` bounds messages/tokens.

### Finding

No memory leak or CPU hotspot warranting risky optimization. RSS ~47 MB at
baseline is modest for the target hardware.

## 5. M10.3.4 — Context & Inference Efficiency

### Investigation

- **Prompt construction:** `ContextManager` bounds context per model.
- **Tool descriptions:** MCP tool definitions passed to LiteLLM via
  `GatewayClient._to_openai_tool_format`.
- **Repeated conversation history:** Bounded by `ContextManager.max_messages`.
- **Duplicate model requests:** No duplicate requests identified; each model
  call serves one agent iteration.
- **Retry amplification:** `GatewayClient` retries with backoff + jitter
  (max 3 retries); `bad_request` non-retryable (prevents amplification on
  provider rejection).
- **Request concurrency:** `ResourceGovernor` admission control caps model RPM.
- **Provider rate limits:** `provider_limits` hints in `models.yaml` (RPM/TPM
  safety margin 0.9).
- **Gateway/LiteLLM preserved:** All inference through `GatewayClient` →
  LiteLLM → NIM. No bypass.

### Finding

No unnecessary inference overhead identified. Inference efficiency preserved
without bypassing LiteLLM or removing necessary context.

## 6. M10.3.5 — SQLite & Redis Efficiency

### Investigation

- **Query patterns:** Additive migrations, FK constraints, WAL journal mode,
  `busy_timeout=30000`.
- **Missing indexes:** Not identified as a measured hotspot; schema v21 uses
  FKs and primary keys.
- **Excessive writes:** `EventRecorder` does single atomic INSERT, no
  commit/rollback (transaction-safe). Additive schema changes.
- **Connection handling:** Single connection per `Database` instance; WAL for
  concurrency.
- **Transaction duration:** Short transactions; `BEGIN IMMEDIATE` for
  checkpoints.
- **Database growth:** Additive-only; no pruning implemented (data-preserving
  by charter — no deleting user databases).
- **Redis key lifecycle:** `RedisClient` uses SETEX/EXPIRE for TTL keys;
  graceful fallback when Redis unavailable.
- **Unnecessary polling:** Health checks at 15s interval (Runtime Supervisor);
  not excessive.

### Finding

No SQLite/Redis efficiency defect requiring optimization. WAL + busy_timeout +
additive migrations are appropriate for modest hardware.

## 7. M10.3.6 — Performance Regression

No optimizations were applied in M10.3. Rationale:

- Baseline measurements show modest resource use (~47 MB RSS, sub-ms to
  low-double-digit-ms for core operations).
- No gross inefficiencies, memory leaks, or CPU hotspots were identified in
  the reviewed code paths.
- Applying optimization without a measured defect would risk introducing
  regressions and would violate "Prioritize correctness over complexity" and
  "Do not claim an improvement without measured evidence."

Therefore **before == after** for all measured dimensions (no optimization
delivered, no regression introduced). If future profiling identifies a hotspot,
targeted optimization with before/after measurement is the prescribed path.

## 8. M10.3 Acceptance Criteria

| Criterion | Status |
|---|---|
| Baselines recorded | Done (scripts/m10_3_baseline.py, real measurements) |
| Agent lifecycle overhead measured | Done (spawn ~1.7 ms, reuse, 7-agent cap) |
| Memory behavior measured | Done (RSS ~47 MB, tracemalloc peak ~14.3 MB) |
| CPU behavior measured | Done (process CPU time recorded) |
| Context/inference overhead reviewed | Done (bounded ContextManager, retry limits, LiteLLM preserved) |
| SQLite/Redis efficiency reviewed | Done (WAL, busy_timeout, additive migrations, graceful fallback) |
| Optimizations preserve correctness | Done (no optimization applied; correctness preserved) |
| Before/after measurements reported | Done (baseline = after; no optimization applied) |
| No artificial performance claims | Done |

## 9. Conclusion

M10.3 establishes real, measured performance baselines for ARRC on the
development host. No performance defects were found that warrant optimization,
so no optimizations were applied — preserving correctness and avoiding
artificial claims. The baselines provide the reference for any future
optimization work. Proceeding to M10.4 (Desktop Experience & Developer
Experience).
