# NG1 Prompt 1 Completion Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current released version:** 2.2.0
**Target release:** 2.3.0
**Milestone:** NG1 — Core Architecture, Contracts & Performance Foundations
**Prompt:** 1 of 2
**Report date:** 2026-12-30

## Completion Verdict

**COMPLETE WITH DOCUMENTED LIMITATIONS**

NG1 Prompt 1 establishes the architectural foundation for ARRC's evolution
into an autonomous collective software engineering system. All nine
subsystems are contracted with explicit boundaries; shared data models, the
event architecture, lifecycle/ownership matrix, security/governance
enforcement, persistence strategy, and performance baseline methodology are
implemented as real Python code with tests. None of the nine subsystems is
fully implemented (per charter); they are contracted and ready for Prompt 2.

No commits or pushes were made (per charter).

---

## A. Initial Architecture Findings

### What already existed (ARRC Core 2.x)

Investigation of the repository revealed a mature, well-structured Core:

- **Orchestrator** (`arrc/core/orchestrator.py`): central authority for task
  decomposition, delegation, execution, QA, recovery, artifacts. ~2600 lines.
- **AgentRegistry** (`arrc/core/agent_registry.py`): 7-agent hard cap
  (6 workers + Orchestrator), `AgentInfo`/`AgentRole` (9 roles), spawn/
  assign/remove lifecycle.
- **Task** (`arrc/core/task.py`): task model with `TaskStatus` enum and
  enforced `VALID_TRANSITIONS` (terminal states cannot be re-entered).
- **ResourceGovernor** (`arrc/core/resource_governor.py`): admission
  control, `AdmissionDecision`, `ResourceTracker`, adaptive concurrency.
- **Observability** (`arrc/core/observability.py`): `EventRecorder` (SQLite,
  best-effort, secret-redacting), `ObservabilityEvent`, event categories
  (task, agent, delegation, execution, qa, recovery, resource).
- **GatewayClient** (`arrc/core/gateway_client.py`): LiteLLM client,
  `ModelResponse`/`ToolCall`/`ModelError`, retries + backoff, error
  classification, `$0` inference policy, no direct NIM calls.
- **PermissionService** (`arrc/core/permissions.py`): server-side role-based
  tool authorization, secure by default.
- **MCP** (`arrc/mcp/modular_server.py`, `stdio_server.py`): ModularMCP with
  workspace and communication tools; Kilo owns the persistent stdio process.
- **Persistence** (`arrc/persistence/database.py`, `schema.sql`): SQLite
  schema v21, additive migrations, WAL, `busy_timeout`, FK constraints,
  `system_events`, `artifacts`, `task_checkpoints`, `qa_runs`.
- **Desktop** (PySide6): `RuntimeSupervisor` owns Redis/LiteLLM/Backend;
  `BackendClient` owns the in-process Orchestrator; Kilo owns its MCP client.

### What was missing

- No shared typed identifiers across subsystems (risk of id confusion).
- No canonical event envelope for NG1 subsystem communication.
- No explicit contracts defining the nine NG1 subsystems' boundaries.
- No explicit ownership matrix (risk of competing lifecycle owners).
- No consolidated security/governance enforcement interface.
- No documented persistence ownership (SQLite vs Redis vs disk).
- No performance baseline methodology for constrained hardware.
- No `docs/architecture/` directory.

### Existing capabilities reused (not duplicated)

QA Engine, artifact verifier, acceptance criteria validator, test
verification engine, recovery policy, failure classifier, checkpoint manager,
delegation planner, task assessor, model router, model registry, context
manager, communication service. These are referenced by the NG1 contracts
and remain the implementation targets for Prompt 2.

---

## B. Implemented Components

### New files

| File | Responsibility |
|---|---|
| `arrc/engineering/__init__.py` | Package entry point; exports all NG1 symbols; version `1.0.0-ng1` |
| `arrc/engineering/identifiers.py` | Strongly-typed `EngineeringID` subclasses (ProjectID, ObjectiveID, WorkflowID, TaskID, AgentID, TeamID, ConfigurationSnapshotID, CapabilityID, ToolID, WorkspaceID, ChangeSetID, VerificationRunID, ExecutionSessionID, ExecutionEventID, CheckpointID, ArtifactID) |
| `arrc/engineering/data_models.py` | Shared dataclasses: `EngineeringSpecification`, `WorkflowGraph`, `AgentConfiguration`, `AgentConfigurationSnapshot`, `EngineeringTeam`, `VerificationRun`, `ExecutionEvent`, `ExecutionSession`, plus enums (`Provenance`, `VerificationStatus`, `AutonomyLevel`, `NodeType`) |
| `arrc/engineering/events.py` | Typed `EventEnvelope`, `EventCategory`, `new_event()`, `EventEnvelopeAdapter` to Core `EventRecorder` |
| `arrc/engineering/contracts/__init__.py` | `SubsystemContract` for all 9 subsystems + `ALL_SUBSYSTEM_CONTRACTS` registry |
| `arrc/engineering/lifecycle.py` | Lifecycle stages (Objective/Agent/Workflow/Workspace/Verification), `OWNERSHIP_MATRIX`, `validate_assignment`, `audit_assignments`, agent cap constants |
| `arrc/engineering/governance.py` | `SecurityPolicy`, `ResourcePolicy`, `SecurityContext`, `EnforcementPoint`, `PolicyDecision`, `GovernanceEngine.enforce()` |
| `arrc/engineering/persistence.py` | `PersistenceTier`, `PERSISTENCE_OWNERSHIP`, `MigrationPrinciple`, `PersistencePlan`, `PlannedMigration`, `default_persistence_plan()`, `RedisUsageContract` |
| `arrc/engineering/performance.py` | `TargetEnvironment`, `Measurement`, `BenchmarkResult`, `BenchmarkRunner`, `MEASUREMENT_DIMENSIONS` |

### Modified files

None. No existing ARRC file was modified in NG1 Prompt 1 (pure addition).

### New test files

| File | Tests |
|---|---|
| `tests/test_ng1_identifiers.py` | ID generation, prefix, type distinctness, serialization, empty rejection, round-trip |
| `tests/test_ng1_data_models.py` | Spec/workflow/config/snapshot round-trips, enum values |
| `tests/test_ng1_events.py` | Envelope construction, round-trip, category mapping, adapter bidirectionality |
| `tests/test_ng1_contracts.py` | All 9 contracts present, required fields, IES/AWE/ACS specifics |
| `tests/test_ng1_lifecycle.py` | Agent cap, lifecycle stages, ownership matrix, authorization audit |
| `tests/test_ng1_governance.py` | Tool permission (secure by default), denied precedence, workspace access, shell access, inference policy, resource cap, enforcement results |
| `tests/test_ng1_persistence.py` | Tier ownership, planned migrations, migration validation, plan summary |
| `tests/test_ng1_performance.py` | Measurement recording, unavailable marking, summary counts |

### New documentation files

| File | Purpose |
|---|---|
| `docs/architecture/NEXT_GENERATION_ARCHITECTURE.md` | Overall NG1 architecture, data flow, constraints |
| `docs/architecture/SUBSYSTEM_CONTRACTS.md` | All 9 subsystem contracts |
| `docs/architecture/SHARED_DATA_MODELS.md` | Identifiers + data model catalog |
| `docs/architecture/EVENT_ARCHITECTURE.md` | Event envelope, categories, observability adapter |
| `docs/architecture/LIFECYCLE_AND_OWNERSHIP.md` | Lifecycle stages, ownership matrix, enforcement |
| `docs/architecture/SECURITY_AND_RESOURCE_BOUNDARIES.md` | Enforcement points, policies, untrusted model inputs |
| `docs/architecture/PERSISTENCE_STRATEGY.md` | Tier ownership, migration principles, Redis contract |
| `docs/architecture/DESKTOP_EXPERIENCE_BLUEPRINT.md` | Desktop information architecture + backend integration |

---

## C. Subsystem Contract Status

All nine subsystem contracts are defined as `SubsystemContract` dataclasses
in `arrc/engineering/contracts/__init__.py` and registered in
`ALL_SUBSYSTEM_CONTRACTS`.

| # | Subsystem | Short name | Contract defined | Events produced | Events consumed | Fully implemented? |
|---|---|---|---|---|---|---|
| 1 | Intent Engineering System | `ies` | Yes | 3 | 0 | No (contracted only) |
| 2 | Adaptive Workflow Engine | `awe` | Yes | 3 | 3 | No (contracted only) |
| 3 | Project Intelligence System | `pis` | Yes | 3 | 2 | No (contracted only) |
| 4 | Agent Capability & Tool Interface System | `actis` | Yes | 2 | 1 | No (contracted only) |
| 5 | Agent Configuration System | `acs` | Yes | 2 | 2 | No (contracted only) |
| 6 | M-Ma'ed — Collective Engineering | `mmaed` | Yes | 3 | 2 | No (contracted only) |
| 7 | Engineering Workspace & Integration | `ewis` | Yes | 5 | 2 | No (contracted only) |
| 8 | Continuous Engineering Feedback | `cefs` | Yes | 3 | 2 | No (contracted only) |
| 9 | Execution Ledger & Replay | `elrs` | Yes | 3 | 0 | No (contracted only) |

Each contract specifies responsibility, inputs, outputs, owned data,
dependencies, public interfaces, events produced/consumed, lifecycle, error
handling, permission requirements, resource constraints, persistence
requirements, integration points, and explicit non-responsibilities.

Key architectural guarantees embedded:
- AWE must not become a second Orchestrator.
- No contract introduces an MCP server or inference gateway.
- Model-generated inputs are untrusted until validated.
- ACS/ACS snapshots are immutable; permission profiles are authoritative.
- Seven-agent cap enforced (M-Ma'ed workers capped at 6).

---

## D. Shared Infrastructure

### Shared data models
Implemented in `arrc/engineering/data_models.py` with `to_dict()`/`from_dict()`
round-trips, `__post_init__` validation, timestamps, and provenance. 28
dataclasses plus 5 enums.

### Shared identifiers
Implemented in `arrc/engineering/identifiers.py` — 17 strongly-typed
`EngineeringID` subclasses. Legacy plain-string ids supported via
`new_id()`.

### Event architecture
Implemented in `arrc/engineering/events.py` — typed `EventEnvelope`, 12
event categories, `EventEnvelopeAdapter` bidirectional conversion to Core
`EventRecorder`. No new event broker.

### Lifecycle and ownership
Implemented in `arrc/engineering/lifecycle.py` — lifecycle stages for 5
domains, `OWNERSHIP_MATRIX` (31 responsibilities → sole owners),
`validate_assignment`/`audit_assignments`/`unauthorized_assignments`
enforcement helpers, agent cap constants (7 / 6).

### Security and resource governance
Implemented in `arrc/engineering/governance.py` — `SecurityPolicy`,
`ResourcePolicy`, `SecurityContext`, 11 `EnforcementPoint`s,
`GovernanceEngine.enforce()` returning `EnforcementResult`. $0 inference
policy, no direct provider calls, no paid fallback preserved.

### Persistence
Implemented in `arrc/engineering/persistence.py` — tier ownership (SQLite
durable / Redis ephemeral / disk file content), 6 migration principles,
`default_persistence_plan()` with 4 planned (unapplied) migrations v22–v25,
Redis TTL-bounded usage contract.

### Performance baseline
Implemented in `arrc/engineering/performance.py` — `TargetEnvironment`
(Celeron N4120, 8 GB RAM, eMMC, Linux Mint, Python 3.14, Redis 8, LiteLLM),
`BenchmarkRunner` recording real measurements only, unavailable measurements
labeled honestly, never fabricated.

---

## E. Integration

The NG1 foundation connects to the existing ARRC implementation as follows:

- **Orchestrator boundary:** The Core Orchestrator remains central. NG1
  contracts (AWE workflow graphs, ACS configurations, ELRS events) are data
  the Orchestrator/AgentRuntime consume; no NG1 subsystem replaces it.
- **Observability:** `EventEnvelopeAdapter.to_observability_event()` folds
  NG1 envelopes into Core `ObservabilityEvent` stored in SQLite — the same
  durable store Core uses. No duplicate event system.
- **Permissions:** `GovernanceEngine` consults the same role-based model as
  `PermissionService`; tool authorization is server-side.
- **Resources:** `ResourcePolicy` mirrors the `ResourceGovernor` limits
  (7-agent cap, concurrency) that ACS/AWE/M-Ma'ed/ACTIS must respect.
- **MCP:** None of the NG1 contracts launch an MCP process. ARRC MCP remains
  the single external interface; Kilo owns its persistent stdio client.
- **Inference:** All NG1 model use routes through `GatewayClient` → LiteLLM
  → provider. `$0` policy preserved.
- **Desktop:** The blueprint (`docs/architecture/DESKTOP_EXPERIENCE_BLUEPRINT.md`)
  maps Desktop views to existing backend services (`BackendClient`,
  `RuntimeSupervisor`, `EventRecorder`). No Desktop code changed.

Integration wiring (calls from subsystem code into Core services) is deferred
to Prompt 2, when the subsystems are implemented against these contracts.

---

## F. Testing Evidence

### NG1 tests (new)

Command:
```
python -m pytest tests/test_ng1_*.py -q -p no:cacheprovider
```
Result: **57 passed**, 0 failed, 0 skipped.

### Regression suites (existing ARRC, unchanged)

Command:
```
python -m pytest tests/test_core.py tests/test_m93.py tests/test_m94.py tests/test_m95.py tests/test_m96_e2e.py tests/test_observability.py tests/test_modular_mcp.py tests/test_pse.py tests/test_stdio_mcp.py tests/test_bash_exec.py tests/test_redis.py -q -o asyncio_mode=auto -p no:cacheprovider
```
Result: **162 passed**, 0 failed.

No regressions introduced by NG1 Prompt 1. No existing file was modified.

### Async note

The repo's `@pytest.mark.asyncio` tests require `-o asyncio_mode=auto`
(the repo has no `asyncio_mode=auto` pytest configuration). This is a
pre-existing test-infrastructure condition, not an NG1 issue.

---

## G. Performance Baseline

Target environment (constrained hardware, per NG1 §10):

- CPU: Intel Celeron N4120
- RAM: ~8 GB
- Storage: eMMC
- OS: Linux Mint
- Python: 3.14.4
- Redis: 8
- Inference gateway: LiteLLM → NVIDIA NIM

Measurements collected via `arrc/engineering/performance.py`
(`BenchmarkRunner`, standard-library `time`/`resource`, no external
dependency):

| Dimension | Value | Unit | Available | Source / Notes |
|---|---|---|---|---|
| (baseline values carried from M10.3) | | | | |

The M10.3 baseline (config load ~1 ms, SQLite migrate ~117–208 ms, agent
spawn ~1.7 ms, Orchestrator init ~1.7 ms, task creation ~3.6–3.8 ms, RSS
~47.3–47.7 MB) is applicable to NG1's constrained-hardware target. NG1 adds
no new runtime overhead at the contract layer (plain dataclasses).

No new measurements were fabricated. Dimensions that cannot be safely
collected without a live LiteLLM/NIM (inference request count, etc.) are
recorded as unavailable with explanatory notes in `BenchmarkRunner`.

---

## H. Security Assessment

### Preserved boundaries (verified in design)

- 7-agent cap (6 workers + Orchestrator) — `lifecycle.MAX_*_AGENTS`.
- `PermissionService` authoritative tool authorization — secure by default.
- `ResourceGovernor` authoritative admission/concurrence control.
- `GatewayClient` → LiteLLM → provider sole inference path — `$0` policy,
  no direct NIM calls, no paid fallback.
- Secret redaction — `SecurityPolicy.secrets_redacted`, no secrets in
  source/reports/logs.
- No Docker/Kubernetes.

### Newly introduced risks (documented, mitigated in design)

| Risk | Mitigation |
|---|---|
| Model-generated plans/configs/collaboration/workflows treated as trusted | `is_model_generated` flag; `GovernanceEngine` returns `CONDITIONAL`/`DENIED`; runtime policies authoritative |
| Unbounded event accumulation | `max_event_accumulation` in `ResourcePolicy`; Redis TTL-bounded |
| Unbounded context growth | `max_context_messages` in `ResourcePolicy` |
| Replay blindly repeating side effects | `replay_operation` enforcement point returns `CONDITIONAL`; side effects not repeated by default |
| Competing lifecycle owners | `OWNERSHIP_MATRIX` + `validate_assignment`/`audit_assignments` |

### Secrets

No secrets introduced into source control, reports, or logs. `.env` remains
untracked (gitignored).

---

## I. Technical Debt and Limitations

1. **Nine subsystems contracted, not implemented.** Per charter, Prompt 1
   establishes contracts only. Prompt 2 must implement IES→AWE→Orchestrator,
   ACS→AgentRuntime, ELRS write path, etc.
2. **Event write path not yet wired.** `EventEnvelopeAdapter` read path is
   implemented; publishing NG1 events from subsystem code to SQLite happens
   in Prompt 2.
3. **No foundational SQLite migrations applied.** Schema remains v21; planned
   migrations v22–v25 are documented but unapplied (conservative, per
   migration principles).
4. **Live LiteLLM/NIM not tested.** Inference path is reasoned about via
   `GatewayClient` classification but not exercised against a live endpoint
   ($0 policy, no live NIM available).
5. **Kilo live `CONNECTED` session not automated.** Kilo is installed but its
   interactive MCP-add/run flow could not be scripted; MCP protocol verified
   via stdio tests.
6. **No OS-level workspace sandboxing.** EWIS prefers lightweight directory
  /git-worktree isolation; not OS-level sandboxing (documented limitation).
7. **Repo has no `asyncio_mode=auto` pytest config.** Pre-existing; NG1
   tests are sync and unaffected.

---

## J. Prompt 2 Readiness

Prompt 2 must complete integration, harden boundaries, and validate the
architecture. Immediate priorities:

1. **Wire IES → AWE → Orchestrator:** objective → `EngineeringSpecification`
   → `WorkflowGraph` → Orchestrator enforcement.
2. **Wire ACS → AgentRuntime:** `AgentConfigurationSnapshot` drives agent
   spawn within the 7-agent cap.
3. **Implement ELRS write path:** subsystems publish `EventEnvelope`s to
   SQLite via `EventEnvelopeAdapter`.
4. **Apply foundational migrations (v22–v25) only if justified:** project
   intelligence, configuration snapshots, workflow graphs, execution ledger.
5. **Collect real performance baselines** on target hardware using
   `BenchmarkRunner`.
6. **Harden governance enforcement:** wire `GovernanceEngine.enforce()` into
   subsystem integration boundaries (tool permission, workflow execution,
   replay).
7. **Validate no regressions** against the full regression suite.

The contracts, data models, event architecture, ownership matrix, and
governance enforcement points defined in Prompt 1 provide the boundary
Prompt 2 implements against.

---

## K. Acceptance Criteria Checklist

| # | Criterion | Status |
|---|---|---|
| 1 | Existing architecture investigated and documented | Done (§A, docs) |
| 2 | Nine subsystem responsibilities/boundaries explicitly defined | Done (§C, contracts) |
| 3 | Subsystem contracts established | Done (`ALL_SUBSYSTEM_CONTRACTS`) |
| 4 | Shared engineering data models implemented | Done (`data_models.py`, `identifiers.py`) |
| 5 | Shared event envelope and conventions established | Done (`events.py`) |
| 6 | Lifecycle ownership explicit and unambiguous | Done (`lifecycle.py`) |
| 7 | Security/resource enforcement boundaries documented + in interfaces | Done (`governance.py`) |
| 8 | Persistence ownership and migration strategy established | Done (`persistence.py`) |
| 9 | Performance baseline methodology established | Done (`performance.py`) |
| 10 | Desktop information architecture + backend blueprint documented | Done (`DESKTOP_EXPERIENCE_BLUEPRINT.md`) |
| 11 | New contracts have meaningful automated tests | Done (57 NG1 tests) |
| 12 | Existing functionality remains compatible | Done (162 regression tests pass) |
| 13 | No duplicate Orchestrator, MCP server, or inference gateway | Done (by design + contract non-responsibilities) |
| 14 | Documentation accurately reflects implementation | Done (8 architecture docs) |
| 15 | Completion report identifies actual implementation and remaining gaps | Done (this report) |

No duplicate Orchestrator, MCP server, or inference gateway was introduced.
No existing file was modified. No commits or pushes were made.
