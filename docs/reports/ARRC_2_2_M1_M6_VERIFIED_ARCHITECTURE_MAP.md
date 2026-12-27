# ARRC 2.2 — M1–M6 Verified Architecture Map

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit Date:** 2026-12-26  
**Status:** Verified against actual source code  
**Verification Method:** Source inspection + test execution + database migration testing

---

## 1. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                          ARRC 2.2 Verified Architecture                          │
│                    (M1–M6, as implemented in source code)                        │
└─────────────────────────────────────────────────────────────────────────────────┘

  USER / OPERATOR
         │
         ▼
  ┌──────────────┐     HTTP API (port 8080)
  │   Dashboard  │──────────────────────────────────────────────────────────┐
  │  (M8/M6)     │                                                          │
  └──────────────┘                                                          │
         │                                                                  │
         │ auth: NONE (GAP)                                                 │
         ▼                                                                  │
  ┌─────────────────────────────────────────────────────────────────────┐   │
  │  Orchestrator (arrc/core/orchestrator.py)                           │   │
  │  • Agent spawning (7-agent cap)                                     │   │
  │  • Task scheduling (DAG, dependency-aware)                          │   │
  │  • Delegation tracking                                              │   │
  │  • ResourceGovernor wired: _resource_governor ✓                     │   │
  │  • AgentRuntime management                                          │   │
  └─────────────────────────────────────────────────────────────────────┘   │
         │                                                                  │
    ┌────┴────┐                                                             │
    ▼         ▼                                                            │
┌───────┐ ┌──────────┐                                                      │
│ Agent │ │  Agent   │                                                      │
│ Registry│ │ Runtime  │──────────────────────────────────────────────────┐│
│ (M1/M2)│ │  (M1/M2) │                                                    ││
│ • 7-agent cap ✓ │ • Model requests via M4 routing                      ││
│ • spawn/remove ✓│ • Tool calls via ModularMCP                          ││
│ • status tracking│ • ResourceGovernor: _resource_governor ✓            ││
│ • identity ✓   │ • Token reserve/reconcile (recorded, NOT enforced)   ││
└───────┘ └──────┬─┘                                                      ││
        │       │                                                          ││
        ▼       ▼                                                          ││
  ┌─────────────────────────┐                                              ││
  │  ResourceTracker (M2)   │                                              ││
  │  • Agent/model/tool/RPM │                                              ││
  │    concurrency counting │                                              ││
  │  • In-memory + Redis    │                                              ││
  └─────────────────────────┘                                              ││
        │                                                                  ││
        ▼                                                                  ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  ResourceGovernor (M6)                                              │ ││
  │  • Admission control: admit()                                       │ ││
  │    - agent/model_request/tool_execution/provider_rpm: ENFORCED ✓   │ ││
  │    - TOKEN: ALWAYS ADMITTED (GAP - no capacity check)               │ ││
  │  • Token reserve/reconcile ✓                                       │ ││
  │  • Adaptive concurrency (state only, adaptation untested)          │ ││
  │  • Leases + abandoned recovery ✓                                   │ ││
  │  • Queues (priority drain) ✓                                       │ ││
  │  • Local resource monitoring ✓                                     │ ││
  │  • SQLite persistence (7 tables, v7) ✓                             │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
        │                                                                  ││
        ▼                                                                  ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  ModularMCP (M1/M3)                                                 │ ││
  │  • Module registration/activation ✓                                 │ ││
  │  • Permission enforcement ✓ (PermissionService)                     │ ││
  │  • Tool invocation ✓                                                │ ││
  │  • RESOURCE GOVERNOR NOT INTEGRATED (GAP - no reserve/release)      │ ││
  │  • Workspace handlers: read/write/list/search/inspect ✓             │ ││
  │  • Bash executor (process-level sandbox only) ✓                     │ ││
  │  • Communication handlers ✓                                         │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  CommunicationService (M3/M3.1)                                     │ ││
  │  • Message persistence (SQLite before Redis) ✓                      │ ││
  │  • Direct/channel/broadcast messaging ✓                             │ ││
  │  • Server-side authorization ✓                                      │ ││
  │  • Rate limiting + governance (SQLite-backed) ✓                     │ ││
  │  • UntrustedMessage boundary ([EXTERNAL] prefix) ✓                  │ ││
  │  • Redis pub/sub (best-effort, graceful degradation) ✓              │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  ModelRouter (M4) + GatewayClient (M4)                              │ ││
  │  • Role/category/complexity routing ✓                               │ ││
  │  • Capability matching ✓                                            │ ││
  │  • Fallback chains ✓                                                │ ││
  │  • Context budgets ✓                                                │ ││
  │  • All models: availability UNKNOWN (GAP)                           │ ││
  │  • LiteLLM gateway (port 4000, NOT running)                         │ ││
  │  • NVIDIA NIM API key: NOT configured                               │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  ModelRegistry (M4)                                                 │ ││
  │  • Capability catalog (SQLite persisted) ✓                          │ ││
  │  • Availability management (all UNKNOWN)                            │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  PlanningEngine (M5)                                                │ ││
  │  • Plan lifecycle (DRAFTING→APPROVED→EXECUTING→COMPLETED) ✓        │ ││
  │  • Deterministic validation (cycle detection) ✓                     │ ││
  │  • Independent review (different model) ✓                           │ ││
  │  • Version-bound approval ✓                                         │ ││
  │  • Plan-to-task conversion ✓                                        │ ││
  │  • Adaptive replanning (max 5 revisions) ✓                          │ ││
  │  • Specialist consultation via M3 ✓                                 │ ││
  │  • DASHBOARD INTERFACE: MISSING (GAP)                               │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  QAReviewer (M1/M4)                                                 │ ││
  │  • Independent review (different agent_id) ✓                        │ ││
  │  • Structured JSON output ✓                                         │ ││
  │  • Fail-closed on malformed response ✓                              │ ││
  │  • Score-based approval (≥0.8) ✓                                    │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  ArtifactManager (M3)                                               │ ││
  │  • File creation within workspace ✓                                 │ ││
  │  • SHA-256 integrity hash ✓                                         │ ││
  │  • Workspace containment (canonical path) ✓                         │ ││
  │  • Verification status tracking ✓                                   │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
         │                                                              ││
         ▼                                                              ││
  ┌─────────────────────────────────────────────────────────────────────┐ ││
  │  Persistence Layer                                                  │ ││
  │  • SQLite (arrc.db, schema v6 on production)                        │ ││
  │  • Migration v6→v7: BROKEN (trailing comma SQL) (GAP)               │ ││
  │  • Redis coordination (port 6379, running) ✓                        │ ││
  │  • Redis → SQLite recovery ✓                                        │ ││
  └─────────────────────────────────────────────────────────────────────┘ ││
                                                                          ││
                                                                          ▼│
                                                         ┌──────────────┐ │
                                                         │ LiteLLM      │ │
                                                         │ (port 4000)  │ │
                                                         │ NOT RUNNING  │ │
                                                         │ NVIDIA NIM   │ │
                                                         │ No API key   │ │
                                                         └──────────────┘ │
                                                                           │
                                                                           ▼
                                                          Provider (UNVERIFIED)
```

**Legend:**
- ✓ = Verified working (source + tests)
- GAP = Identified gap or missing integration
- ──████─ = Broken or blocked path

---

## 2. Task Execution Sequence Diagram

```
User
  │
  │ 1. Submit objective
  ▼
PlanningEngine.create_plan()
  │
  │ 2. Plan created (DRAFTING)
  ▼
PlanningEngine.validate_plan()
  │
  │ 3. Deterministic validation (cycle detection, duplicate check)
  ◄────┘
  │
  │ 4. Plan valid
  ▼
PlanningEngine.submit_for_review()
  │
  │ 5. ModelRouter.route(role="qa_reviewer")
  ▼
ModelRouter + GatewayClient → LiteLLM → NIM (UNVERIFIED)
  │
  │ 6. Review decision (approve/reject/revision)
  ◄────┘
  │
  │ 7. PlanningEngine.approve_plan() (version-bound)
  ▼
PlanningEngine.execute_approved_plan()
  │
  │ 8. Orchestrator.create_task() for each step
  ▼
Orchestrator._schedule_pending() (dependency-aware)
  │
  │ 9. AgentRegistry.spawn() (7-agent cap enforced ✓)
  ▼
AgentRuntime execution loop
  │
  ├─ 10a. Model request: ResourceGovernor.admit("model_request") ✓
  │         → ResourceGovernor.reserve_model_request() ✓
  │         → ResourceGovernor.reserve_tokens() (recorded, NOT enforced) GAP
  │         → ModelRouter.route() ✓
  │         → GatewayClient.chat_completion() → LiteLLM → NIM
  │         → ResourceGovernor.reconcile_tokens() ✓
  │         → ResourceGovernor.release_model_request() ✓
  │
  ├─ 10b. Tool call: ModularMCP.invoke_tool()
  │         → PermissionService.is_tool_allowed() ✓
  │         → Workspace handler / BashExecutor ✓
  │         → RESOURCE GOVERNOR NOT CALLED (GAP)
  │
  │ 10c. Communication: CommunicationService.send_message()
  │         → Authorization ✓ → Rate limit ✓ → Governance ✓
  │         → SQLite persist ✓ → Redis publish (best-effort) ✓
  │
  ▼
ArtifactManager.create_artifact() (workspace containment ✓, SHA-256 ✓)
  │
  ▼
QAReviewer.review_task() (independent agent_id ✓, structured output ✓)
  │
  ▼
Task completion → Plan step completion → Plan completion
```

**Verified segments:** Plan creation, validation, review, task creation, agent spawning, model request admission, communication, artifact creation, QA review.

**Gaps:** Token budget not enforced, tool execution bypasses ResourceGovernor, LiteLLM/NIM unverified.

---

## 3. Model Request / Resource Lifecycle Diagram

```
AgentRuntime
  │
  │ 1. Needs model inference
  ▼
ResourceGovernor.admit("model_request", owner_id, capacity=1.0)
  │
  ├─ Capacity available? ──YES──▶ ADMITTED
  │                                │
  │                                ▼
  │                          ResourceGovernor.reserve_model_request()
  │                                │
  │                                ▼
  │                          ResourceGovernor.reserve_tokens(estimated)
  │                                │
  │                                ▼
  │                          ModelRouter.route(role, category, complexity)
  │                                │
  │                                ▼
  │                          GatewayClient.chat_completion(model_alias)
  │                                │
  │                                ▼
  │                          LiteLLM → NIM (UNVERIFIED)
  │                                │
  │                                ▼
  │                          Response (tokens_in, tokens_out)
  │                                │
  │                                ▼
  │                          ResourceGovernor.reconcile_tokens(actual)
  │                                │
  │                                ▼
  │                          ResourceGovernor.release_model_request()
  │                                │
  │                                ▼
  │                          Task continues
  │
  ├─ Capacity available? ──NO──▶ REJECTED / QUEUED / DEFERRED
  │                                │
  │                                ▼
  │                          Request blocked or queued
  │
  └─ Resource type = "token"? ──▶ ALWAYS ADMITTED (GAP - no capacity check)
```

**Verified:** Agent/model_request/tool_execution/provider_rpm admission enforced.

**GAP:** Token admission always returns ADMITTED — no capacity enforcement.

---

## 4. Communication Sequence Diagram

```
Agent A                              CommunicationService          Agent B
  │                                       │                              │
  │ 1. send_message(sender_id, role,      │                              │
  │    content, message_type)             │                              │
  │──────────────────────────────────────>│                              │
  │                                       │ 2. _is_authorized_tool() ✓   │
  │                                       │ 3. Rate limit check ✓        │
  │                                       │ 4. Governance check (SQLite)│
  │                                       │ 5. Repeated message check ✓ │
  │                                       │ 6. _persist_message() ✓      │
  │                                       │    (SQLite, before Redis)    │
  │                                       │ 7. _publish_delivery()       │
  │                                       │    (Redis pub/sub, best-effort)│
  │                                       │                              │
  │                                       │ 8. receive_messages()        │
  │                                       │    _is_authorized_tool() ✓   │
  │                                       │    Channel membership check ✓│
  │                                       │    SQLite query ✓            │
  │                                       │                              │
  │<──────────────────────────────────────│                              │
  │ 9. Message received                   │                              │
  │                                       │                              │
  │ 10. UntrustedMessage.to_context_dict()│                              │
  │     role="user", [EXTERNAL] prefix    │                              │
  ▼                                       ▼                              ▼
Agent B context                     Message persisted              Message retrieved
                                      (durable)                        (durable)
```

**Verified:** All segments tested and working.

**GAP:** Dashboard has no authentication — `dashboard-user` identity auto-created but never verified.

---

## 5. Failure / Recovery Sequence Diagram

```
Normal Operation                          Failure/Interrupt          Recovery
  │                                         │                           │
  │ 1. ResourceGovernor.reserve_*()         │                           │
  │    → SQLite INSERT (resource_reservations)│                           │
  │    → reservation_leases INSERT ✓          │                           │
  │                                           │                           │
  │ 2. Operation executes                     │                           │
  │                                           │ 3. Process crashes /    │
  │                                           │    agent fails            │
  │                                           │                           │
  │ 4. ResourceGovernor.release_*()           │                           │
  │    → tracker counter decremented ✓        │                           │
  │    → lease status = 'released'            │                           │
  │                                           │                           │
  │                                           │ 5. Restart              │
  │                                           │                           │
  │                                           │ 6. recover_abandoned_leases()│
  │                                           │    → scans expired leases │
  │                                           │    → marks 'recovered'    │
  │                                           │    → decrements counters  │
  │                                           │                           │
  │                                           │ 7. Redis recover_from_sqlite()│
  │                                           │    → restores agent state │
  │                                           │    → restores task state  │
  │                                           │                           │
  ▼                                         ▼                           ▼
Resources released                      State partially recovered     State reconstructed
```

**Verified:** Normal release, lease recovery, Redis→SQLite recovery.

**Gaps:** Failure-path resource release (unclear if all failure paths release), post-restart agent state reconstruction not fully tested, no automatic cleanup of expired leases/queue entries.

---

## 6. Component Summary Table

| Component | File | Status | Verified By | Gaps |
|-----------|------|--------|-------------|------|
| Orchestrator | `arrc/core/orchestrator.py` | WORKING | test_core, test_m2 | Migration blocks test_m2 |
| AgentRegistry | `arrc/core/agent_registry.py` | WORKING | test_core, test_m2 | None |
| AgentRuntime | `arrc/core/agent_runtime.py` | PARTIAL | test_command1 (fails) | Blocked by ResourceGovernor admission |
| ResourceTracker | `arrc/core/resource_tracker.py` | WORKING | test_m2 (unit tests) | RPM semantics incorrect (concurrent vs per-minute) |
| ResourceGovernor | `arrc/core/resource_governor.py` | WORKING (unit) | test_m6 (46 tests) | Token admission not enforced; atomicity untested |
| ModelRouter | `arrc/core/model_router.py` | WORKING | test_m4 | No live provider verification |
| ModelRegistry | `arrc/core/model_registry.py` | WORKING | test_m4 | All availability UNKNOWN |
| GatewayClient | `arrc/core/gateway_client.py` | WORKING | test_m4 (mock) | LiteLLM not running; no real calls |
| CommunicationService | `arrc/core/communication_service.py` | WORKING | test_m3 | Dashboard has no auth |
| ModularMCP | `arrc/mcp/modular_server.py` | WORKING | test_modular_mcp | No ResourceGovernor integration |
| PermissionService | `arrc/core/permissions.py` | WORKING | test_modular_mcp, test_m3 | None |
| PlanningEngine | `arrc/core/planning_engine.py` | WORKING | test_m5 | No dashboard interface |
| Plan model | `arrc/core/plan.py` | WORKING | test_m5 | None |
| QAReviewer | `arrc/core/qa_reviewer.py` | WORKING | test_command4 | QA deployment independence unverified |
| ArtifactManager | `arrc/core/artifact_manager.py` | WORKING | test_command3 | None |
| BashExecutor | `arrc/bash_exec/executor.py` | WORKING | test_bash_exec | No OS-level sandbox |
| ContextManager | `arrc/core/context_manager.py` | WORKING | test_m2 | None |
| Database | `arrc/persistence/database.py` | BROKEN | Migration test | v6→v7 trailing comma SQL |
| Schema | `arrc/persistence/schema.sql` | WORKING | Fresh DB creation | v6→v7 migration path broken |
| Redis Client | `arrc/persistence/redis_client.py` | WORKING | test_redis | None |
| Redis Coordination | `arrc/persistence/redis_coordination.py` | WORKING | test_redis | None |
| Dashboard | `arrc/dashboard/server.py` | WORKING | test_dashboard | No auth; no M4/M5 interfaces |
| PSE Server | `arrc/mcp/pse_server.py` | WORKING | test_pse | None |

---

## 7. Disconnected or Incomplete Integrations (Marked Explicitly)

| Integration | Status | File(s) | Evidence |
|-------------|--------|---------|----------|
| Database migration v6→v7 | BROKEN | `arrc/core/persistence/database.py:518` | Trailing comma causes `sqlite3.OperationalError` |
| Token admission enforcement | MISSING | `arrc/core/resource_governor.py`, `admit()` | `admit("token")` always returns ADMITTED |
| ModularMCP → ResourceGovernor | MISSING | `arrc/mcp/modular_server.py`, `invoke_tool()` | No `reserve_tool_execution()`/`release_tool_execution()` calls |
| Dashboard authentication | MISSING | `arrc/dashboard/server.py` | No auth middleware; any client can access all APIs |
| Dashboard M4 model routing view | MISSING | `arrc/dashboard/server.py` | No routing inspection endpoint |
| Dashboard M5 planning interface | MISSING | `arrc/dashboard/server.py` | No plan listing/review/approval UI |
| Dashboard M6 governor wiring | PARTIAL | `arrc/dashboard/server.py` | Endpoints exist but require `resource_governor` parameter |
| Model provider verification | NOT VERIFIED | `config/models.yaml`, LiteLLM | All models UNKNOWN; no API key; LiteLLM not running |
| QA deployment independence | NOT VERIFIED | `config/models.yaml`, `qa_reviewer.py` | QA and builder aliases may map to same NIM deployment |
| ResourceGovernor atomicity | NOT VERIFIED | `arrc/core/resource_governor.py` | No concurrent contention tests |
| Adaptive concurrency adaptation | NOT VERIFIED | `arrc/core/resource_governor.py` | No 429/latency adaptation tests |
| Fairness/starvation prevention | MISSING | `arrc/core/resource_governor.py` | No priority aging mechanism |
| OS-level sandboxing | MISSING | `arrc/bash_exec/executor.py` | Process-level only; code comment confirms |
| Plan approver identity verification | PARTIAL | `arrc/core/planning_engine.py`, `approve_plan()` | `approver_id` accepted as-is without verification |
| Direct in-memory plan mutation | POSSIBLE | `arrc/core/planning_engine.py`, `self._plans` | Plain dict with no access control |
| Automatic cleanup | MISSING | Multiple | Governance, lease, queue tables grow unbounded |

---

## 8. File Paths and Symbol Reference

### Key Symbols

| Symbol | File:Line | Description |
|--------|-----------|-------------|
| `Orchestrator._resource_governor` | `arrc/core/orchestrator.py` | ResourceGovernor wired into orchestrator |
| `AgentRuntime._resource_governor` | `arrc/core/agent_runtime.py` | ResourceGovernor wired into agent runtime |
| `ResourceGovernor.admit()` | `arrc/core/resource_governor.py` | Admission control (token: always ADMITTED) |
| `ResourceGovernor.reserve_tokens()` | `arrc/core/resource_governor.py` | Token reservation (recorded, not enforced) |
| `ResourceGovernor.reconcile_tokens()` | `arrc/core/resource_governor.py` | Token reconciliation (discrepancy tracked) |
| `ResourceGovernor.recover_abandoned_leases()` | `arrc/core/resource_governor.py` | Lease recovery (fixed: time.time()) |
| `ModularMCP.invoke_tool()` | `arrc/mcp/modular_server.py:802` | Tool invocation (no ResourceGovernor check) |
| `PermissionService.is_tool_allowed()` | `arrc/core/permissions.py:191` | Server-side authorization |
| `CommunicationService.send_message()` | `arrc/core/communication_service.py:707` | Message sending (authorized, rate-limited) |
| `CommunicationService.UntrustedMessage` | `arrc/core/communication_service.py:124` | External message boundary |
| `PlanningEngine.approve_plan()` | `arrc/core/planning_engine.py:960` | Plan approval (version-bound) |
| `PlanningEngine.execute_approved_plan()` | `arrc/core/planning_engine.py:1165` | Plan-to-task conversion |
| `Database.migrate()` | `arrc/persistence/database.py:72` | Schema migration (v6→v7 BROKEN) |
| `DashboardServer.__init__()` | `arrc/dashboard/server.py:21` | Dashboard constructor (no auth) |

---

## 9. What Is Verified vs Intended

**Verified (implemented AND tested):**
- Agent registry with 7-agent cap
- Task lifecycle and status transitions
- Delegation tracking
- Context management with per-model budgets
- Resource reservation/release (agent, model, tool, RPM)
- DAG scheduling with dependency awareness
- Priority scheduling
- Direct/channel/broadcast messaging
- Message persistence (SQLite before Redis)
- Server-side authorization (PermissionService)
- Communication governance (rate limits, budgets)
- UntrustedMessage boundary
- Model routing (role/category/complexity/capability)
- Model registry with SQLite persistence
- GatewayClient with retries and error classification
- Planning lifecycle (draft→approve→execute)
- Deterministic plan validation (cycle detection)
- Independent plan review (different model)
- Plan versioning and revision (bounded to 5)
- Plan-to-task conversion
- QA review with structured output
- QA independence (different agent_id)
- QA fail-closed on malformed JSON
- Artifact creation with SHA-256 integrity
- Workspace containment (canonical path)
- Bash execution with role-based allowlist
- Dangerous command blocking
- Redis coordination (locks, heartbeats, pub/sub)
- Redis → SQLite recovery
- Dashboard API endpoints (18 endpoints)
- M6 ResourceGovernor unit tests (46 tests pass)

**Implemented but NOT verified:**
- Token budget enforcement (admit("token") always ADMITTED)
- Tool execution through ResourceGovernor
- Dashboard authentication
- Model provider verification (all UNKNOWN)
- QA deployment independence
- ResourceGovernor atomicity under contention
- Adaptive concurrency adaptation
- Fairness/starvation prevention
- Failure-path resource release

**Not implemented (missing):**
- Database migration v6→v7 (broken SQL)
- Dashboard M4 model routing view
- Dashboard M5 planning interface
- OS-level bash sandboxing
- Automatic cleanup of old records
- Plan approver identity verification

---

## 10. Final Architecture Assessment

The ARRC 2.2 architecture is **structurally coherent** with clear separation of concerns across milestones. Each milestone builds on the previous ones with well-defined interfaces. However, **operational integration is incomplete** due to:

1. **Broken database migration** (v6→v7) blocking M2 tests and production upgrades
2. **Critical security gaps** (no dashboard auth, unenforced token budgets)
3. **Missing resource governor integration** in MCP tool execution path
4. **No live model provider verification** (all models UNKNOWN)

The system cannot be considered operationally validated until these gaps are remediated.
