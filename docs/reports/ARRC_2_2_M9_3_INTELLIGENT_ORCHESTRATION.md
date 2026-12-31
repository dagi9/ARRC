# ARRC 2.2 — M9.3: Intelligent Task Decomposition & Delegation

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`
**GitHub:** https://github.com/dagi9/ARRC
**Branch:** `main`
**Version:** 2.2.0
**Milestone:** M9.3 (scope M9.3.1 through M9.3.6)
**Phase:** M9 — Operational Intelligence & Real-World Agent Performance
**Date:** 2026-12-29

---

## Final verdict

**INTELLIGENT ORCHESTRATION IMPLEMENTED.**

ARRC now assesses incoming task complexity, decomposes tasks only when
beneficial, selects agents by capability and availability (reusing existing
idle agents before spawning), chooses an execution strategy
(DIRECT/SEQUENTIAL/PARALLEL) based on coordination cost, applies bounded
dynamic recovery (retry/reassign/re-plan), and records every orchestration
decision durably in SQLite with full correlation traceability.

Architectural constraints preserved: seven-agent cap (including orchestrator),
no new agent roles, no paid providers, $0 inference policy, single
Orchestrator + single ModularMCP, SQLite + Redis unchanged, PermissionService
and ResourceGovernor remain authoritative. No Docker/Kubernetes/Prometheus.

---

## A. Executive summary

M9.3 transforms ARRC's orchestration from a fixed wave-based decompose/execute
loop into an intelligent, dependency-aware, capability-driven delegation
system. The objective is not to maximize agent count but to maximize useful
work completed correctly while minimizing unnecessary coordination, conflicting
modifications, and execution failures.

Key new capabilities:
- **Task assessment (M9.3.1):** bounded, explainable scoring across scope,
  technical, dependency, risk, parallelization, and coordination dimensions.
- **Dependency-aware decomposition (M9.3.2):** DAG-validated subtasks with
  cycle detection; no artificial subtasks for small tasks.
- **Capability-based agent selection (M9.3.3):** reuses existing idle qualified
  agents before spawning; never bypasses PermissionService; 7-agent cap.
- **Delegation strategy (M9.3.4):** DIRECT / SEQUENTIAL / PARALLEL selected by
  assessment, dependencies, slots, and risk; file-ownership tracking prevents
  conflicting concurrent writes.
- **Dynamic orchestration (M9.3.5):** bounded retry/reassign/re-plan on
  failure; no retry loops; failed work never marked complete.
- **Integration & observability (M9.3.6):** assessment, strategy, and
  delegation events persisted to SQLite; read-only MCP inspection tools;
  Desktop remains compatible via existing metrics/event refresh.

58 tests pass (M9.3 unit + M9.2 observability + MCP regression). Existing
async test suite remains unrunnable without pytest-asyncio (pre-existing
limitation).

---

## B. Existing architecture reused

| Component | Role in M9.3 |
|-----------|--------------|
| Orchestrator | Extended with assess → plan strategy → decompose → bounded recovery |
| AgentRegistry | 7-agent cap, agent status/workload, spawn/remove/list |
| AgentAssigner | Capability-aware role/model/tool assignment (M6.7); extended with `select_existing_agent` |
| task_decomposer | Deterministic DAG decomposition (M6.7); extended SubtaskSpec fields |
| DelegationTracker | Delegation metrics (retained) |
| QAReviewer | Independent QA (unchanged, still authoritative) |
| RecoveryManager | Recovery decisions (unchanged, still authoritative) |
| PermissionService | Server-side tool authorization (unchanged, authoritative) |
| ResourceGovernor / ResourceTracker | Admission control (unchanged, authoritative) |
| EventRecorder / MetricsAggregator | M9.2 observability; extended with M9.3 event types |
| ModularMCP | Single MCP server; new read-only orchestration tools |
| SQLite | Durable store; migration v19 additive |

No second Orchestrator or MCP server. LiteLLM → NVIDIA NIM remains the sole
inference path ($0 policy).

---

## C. Task assessment model (M9.3.1)

New file: `arrc/core/task_assessment.py`.

### `TaskAssessment` dataclass

| Field | Meaning |
|-------|---------|
| task_id | Traced task identifier |
| assessment_version | Schema version ("1.0") |
| complexity_score | 0..100 aggregate |
| complexity_level | simple / moderate / complex |
| scope_score | 0..100 breadth of change |
| technical_score | 0..100 subsystems / algorithms / integration |
| dependency_score | 0..100 dependency depth/count |
| risk_score | 0..100 destructive/data/security risk |
| parallelization_score | 0..100 (higher = more parallelizable) |
| coordination_cost | 0..100 (higher = more overhead) |
| required_capabilities | supported capabilities only |
| estimated_workstreams | 1..5 bounded |
| confidence | 0.0..1.0 |
| correlation_id | trace key across parent/subtasks |
| evidence | lineage-tagged rationale per dimension |
| reasons | human-readable conclusions |
| warnings | operational cautions |

### Scoring (bounded 0..100, deterministic, no inference)

Each dimension scorer returns a value plus lineage:
- `measured` — directly counted (e.g. declared dependencies, expected file count when provided)
- `inferred` — derived from keyword/structural heuristics
- `unavailable` — not determinable

Complexity score = weighted blend (scope 25%, technical 25%, dependency 20%,
risk 15%, parallelization 10%, coordination 5%). Complexity level:
simple ≤30, moderate ≤65, complex >65.

Estimated workstreams bounded 1..5 (leaves headroom so orchestrator + QA +
agents fit within the 7-agent cap). Confidence rises with measured dimensions.

### Distinguishing measured vs inferred vs unavailable

Every `evidence` value is prefixed with its lineage (`measured:`,
`inferred:`, `unavailable:`). File impact is `measured` only when
`expected_files` + `workspace_inspected` are supplied; otherwise `inferred`
from objective length — never claimed as exact.

---

## D. Decomposition architecture (M9.3.2)

Existing `arrc/core/task_decomposer.py` `decompose_objective()` is reused and
extended. `SubtaskSpec` gained M9.3.2 fields:

- `parent_task_id`, `execution_order`, `conflict_risk` (0..100),
- `assigned_agent`, `expected_deliverables`.

Properties:
- Deterministic, rule-based (no model inference, $0 policy preserved).
- Validated: required fields, dependencies reference known subtasks, DAG
  (cycle rejection via `_has_cycle`), topological order via `topo_order()`.
- Single subtask for small/non-multi-deliverable objectives — no artificial
  splits.
- Multi-deliverable pattern ("containing A, B and C") → one subtask per
  deliverable + synthesis step dependent on all.
- Original objective preserved as the parent execution contract; every
  subtask carries `objective` and `acceptance_criteria`.

---

## E. Dependency graph model

`decompose_objective()` returns `DecompositionResult.dependency_graph`
(subtask_id → dependency ids) plus `independent_task_ids`. The orchestrator
builds execution waves: a wave contains only subtasks whose dependencies are
all completed. Dependent tasks never start before prerequisites complete.
Cycles are rejected at decomposition time.

---

## F. Agent selection algorithm (M9.3.3)

Extended `arrc/core/assignment.py` `AgentAssigner` with
`select_existing_agent()`:

1. Enumerate existing agents; filter to IDLE, not busy (no current task,
   not RUNNING), role in candidate set.
2. Gate on `PermissionService` — role must be authorized for required tools.
3. Prefer the agent with fewest prior executions (least loaded), then
   earliest created.
4. Return None if no qualified idle agent → orchestrator spawns a new one
   (subject to 7-agent cap and ResourceGovernor admission).

Orchestrator's `_process_subtask` now attempts reuse before spawning, so the
agent count stays low. `select_existing_agent` never bypasses
`PermissionService` and never exceeds the cap.

---

## G. Delegation strategy policy (M9.3.4)

New file `arrc/core/delegation_strategy.py`.

`ExecutionStrategy`: `DIRECT`, `SEQUENTIAL`, `PARALLEL`.

`DelegationPlanner.plan()` selects strategy:
- **DIRECT** — single subtask or small isolated task (avoids delegation overhead).
- **SEQUENTIAL** — complex + dependent work, or when slots/risk constrain.
- **PARALLEL** — ≥2 independent subtasks, ≥2 slots, parallelization ≥50,
  non-complex, low risk.

Downgrades parallel→sequential when available_slots < 2 or risk_score > 70.
Emits reasons + rejected alternatives + expected coordination cost + confidence.

### File ownership (conflict prevention)

`DelegationPlanner` tracks `FileOwnership` (file_path → owner subtask/agent,
locked). `claim_file()` refuses a file already locked by a different subtask;
`release_file()` clears the lock. Conflicting concurrent writes are
prevented; if safe ownership enforcement cannot be guaranteed, conflicting
work is serialized.

---

## H. Dynamic orchestration decisions (M9.3.5)

Orchestrator `_execute_subtask_with_recovery()`:
- Bounded attempts: `max(max_revisions+1, 3)` capped at 3.
- On failure: emits `delegation.retry_requested`, marks the used agent as
  failed (so it is not reused), emits `delegation.replanned`, re-executes
  with a (possibly different) agent.
- Never marks failed work complete; never bypasses acceptance criteria;
- no retry loops (hard attempt cap); completed work preserved.

---

## I. Coordination overhead handling

Coordination cost is an explicit scored dimension (0..100) and part of the
strategy decision. DIRECT minimizes it; PARALLEL adds sync cost (+10).
The planner reports `expected_coordination_cost` and `rejected_alternatives`,
so every delegation decision is explainable. The 7-agent cap bounds total
coordination surface.

---

## J. Persistence changes (migration v19)

`CURRENT_SCHEMA_VERSION`: 18 → 19. Additive tables:

- `task_assessments` — assessment_id, task_id, correlation_id, all dimension
  scores, capabilities, workstreams, confidence, evidence/reasons/warnings JSON.
- `orchestration_decisions` — strategy, reasons, rejected alternatives,
  coordination cost, resource constraints, confidence, warnings.
- `subtask_assignments` — assignment_id, subtask_id, task_id, agent_id, role,
  model, strategy, execution_order.

All additive; existing records preserved; indexes on task_id/correlation_id.
No new database. Migration idempotent.

---

## K. Observability integration (M9.3.10)

New event types (reusing `EventRecorder`, best-effort, never breaks execution):

| Event | Category | When |
|-------|----------|------|
| task.assessed | task | after TaskAssessor |
| task.decomposition_started | task | before decompose |
| task.decomposition_completed | task | after valid plan |
| task.decomposition_failed | task | on DecomposeError |
| orchestration.strategy_selected | task | after DelegationPlanner |
| agent.selection_completed | task | per subtask assignment |
| delegation.planned | delegation | after plan |
| delegation.assigned | delegation | (M9.2, retained) |
| delegation.replanned | delegation | on recovery reassignment |
| delegation.retry_requested | delegation | on bounded retry |
| orchestration.completed | task | final status |

Every event carries `correlation_id` for end-to-end traceability
(parent → planning → delegation → execution → QA → result). Metadata is
bounded (2000 chars) and secret-redacted (nvapi_*, rc_live_*, sk-*, AIza*).

`EventRecorder` (M9.2.1 fix) performs a single INSERT on the shared
autocommit connection and never calls commit()/rollback(), so it cannot
prematurely commit or roll back unrelated application transactions.

---

## L. MCP and Desktop integration

### MCP (read-only, existing ModularMCP, no new server)

Added to the `arrc-observability` module (permission-gated, `observability:read`,
`auditor` role):
- `orchestration.get_task_assessment(task_id)`
- `orchestration.get_orchestration_plan(task_id)`
- `orchestration.get_subtask_assignments(task_id)`

Plus existing `observability.get_task_history`, `get_metrics`,
`get_agent_stats`, `get_event_types`. No write/delete/exec tools. Metadata
redacted. Kilo can retrieve orchestration information without unrestricted DB
access.

### Desktop

M9.3 data surfaces through existing modules (no new dashboard, no rewrite):
- **Command Center:** existing M9.2 metric cards (task success rate, QA
  approval rate, recovery attempts, QA executions) now reflect M9.3 workflows.
- **Tasks View:** double-click fetches task lifecycle history (including
  M9.3 assessment/strategy/completion events) via `get_task_history`.
- **Agents View:** existing agent stats + workload via `get_agent_stats`.
- **Resources View:** QA/recovery metric cards.
- **Audit Center:** existing system_events/audit_logs table now includes
  M9.3 event types (task.assessed, orchestration.strategy_selected, etc.).

All reads go through `BackendClient` → `MetricsAggregator` / SQLite; no
blocking UI, no polling.

---

## M. Security and execution safety

- All agent assignments respect `PermissionService` (server-side tool gating).
- All allocations respect `ResourceGovernor` / `ResourceTracker`.
- Agent count hard-capped at 7 (including orchestrator concept).
- Workspace boundaries enforced via `permission_boundary`.
- Subtasks stay within parent task's authorized scope (parent_task_id chain).
- Dependency cycles rejected before execution (cannot execute).
- Conflicting writes prevented via file ownership or serialized.
- Retries bounded (max 3 attempts); cancellation propagates via task state
  machine.
- Failed plans cannot be marked completed (terminal FAILED only).
- QA independently verifies final deliverables (unchanged, authoritative).
- LLM may propose a plan; runtime validates it deterministically (DAG, cap,
  permissions, cycle check). No plan bypasses runtime validation.

---

## N. Benchmarking methodology

Measurement uses real SQLite-backed persistence and real orchestration code.
Unit tests (tests/test_m93.py) exercise assessment scoring, decomposition
DAGs, agent selection, delegation strategy, file ownership, and migration.
No live provider inference is required for these (deterministic, $0 policy).

Full end-to-end benchmarking through `execute_objective()` with real NIM
inference was not re-run in M9.3 because M9.1 established that the configured
free provider (NIM via LiteLLM) fails on multi-turn tool loops
(`bad_request`, non-retryable), which would prevent reliable completion of
multi-agent workflows. M9.3 results below are therefore deterministic code
behavior, not provider-dependent performance claims. Where live inference is
unavailable, results are labeled as code-level, not runtime-measured.

### Test results

```
tests/test_m93.py:          22 passed  (assessment, decomposition, selection,
                             strategy, ownership, migration, assigner)
tests/test_observability.py: 30 passed (incl. M9.2 + M9.2.1 integrity)
tests/test_stdio_mcp.py:      6 passed  (MCP server still functional)
---------------------------------------------------------------
Total:                     58 passed
```

`tests/test_core.py` async tests remain unrunnable without pytest-asyncio
(pre-existing limitation, not introduced by M9.3).

---

## O. Known limitations

1. **Live multi-agent end-to-end benchmark** not executed because the
   configured free provider (NIM via LiteLLM) returns non-retryable
   `bad_request` on multi-turn tool loops (M9.1 finding). M9.3 code paths are
   validated deterministically; provider-dependent completion is not claimed.
2. **Async test suite** (`test_core.py` et al.) cannot run without
   `pytest-asyncio` (pre-existing).
3. **Agent accumulation:** idle agents remain in the registry and count toward
   the 7-agent cap (pre-existing, M9.1). M9.3 reuse mitigates but does not
   eliminate.
4. **Model catalog** (`config/models.yaml`) not auto-loaded at project root
   (pre-existing configuration gap).
5. **File-ownership conflict prevention** is in-memory per orchestrator
   instance; across restarts, ownership is re-derived. Acceptable within a
   single orchestration run.
6. **Planning duration** remains wall-clock chronology (no monotonic capture
   at task creation/delegation without expanding instrumentation).

---

## P. Remaining technical debt

- `test_pse.py` and other pre-existing async tests unrunnable without
  `pytest-asyncio` (out of M9.3 scope).
- Agent accumulation toward the 7-agent cap (pre-existing).
- Model catalog not auto-loaded (pre-existing).
- Desktop views could be further enhanced with dedicated strategy/dependency
  columns; currently exposed via event history + metrics (compatible, not
  rewritten).

---

## Q. Files changed

| File | Change |
|------|--------|
| `arrc/persistence/database.py` | Migration v19: task_assessments, orchestration_decisions, subtask_assignments; CURRENT_SCHEMA_VERSION 18→19 |
| `arrc/core/task_assessment.py` | NEW: TaskAssessment + TaskAssessor (M9.3.1) |
| `arrc/core/delegation_strategy.py` | NEW: ExecutionStrategy, DelegationPlanner, FileOwnership (M9.3.4) |
| `arrc/core/task_decomposer.py` | SubtaskSpec extended: parent_task_id, execution_order, conflict_risk, assigned_agent, expected_deliverables (M9.3.2) |
| `arrc/core/assignment.py` | AgentAssigner.select_existing_agent() reuse (M9.3.3); AgentStatus import |
| `arrc/core/orchestrator.py` | execute_objective: assess → plan strategy → decompose → bounded recovery; assess_task/plan_orchestration/_record_assessment/_record_decision/_record_orchestration_completed; MCP orchestration handler wiring |
| `arrc/core/process_subtask` (in orchestrator) | Reuse existing idle agent before spawning (M9.3.3) |
| `arrc/core/observability.py` | M9.3 event builders: assessment_event, orchestration_event, delegation_planned/replanned/retry_requested_event |
| `arrc/mcp/modular_server.py` | orchestration.* read-only tools; manifest updated; handlers registered |
| `arrc/desktop/*` | No breaking changes; M9.2 metrics/event integration covers Desktop compatibility |
| `tests/test_m93.py` | NEW: 22 M9.3 tests |
| `tests/test_observability.py` | Updated migration tests for v19 |

**No commits or pushes were made** (per restrictions). Working tree contains
M9.1/M9.2/M9.2.1 changes plus the M9.3 implementation above.
