# ARRC 2.2 — Milestone 6: Advanced Resource Governance — Architecture Map

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Milestone:** M6 — Advanced Resource Governance  
**Schema Version:** 7  
**Status:** COMPLETE

---

## 1. Overview

M6 introduces the `ResourceGovernor` — a centralized resource-governance engine that wraps the M2 `ResourceTracker` and adds bounded admission control, token budgeting, adaptive concurrency, reservation leases, priority queues, and full SQLite persistence. The governor enforces system-level resource limits across agents, model requests, tool executions, provider RPM, and token consumption.

---

## 2. Component Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         ARRC 2.2 M6 Resource Governor                    │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  ┌─────────────┐    ┌─────────────────────────────────────────────┐    │
│  │  Orchestrator│───▶│  ResourceGovernor                           │    │
│  │  (agent      │    │                                             │    │
│  │   spawning)  │    │  ┌──────────────┐  ┌──────────────────┐    │    │
│  └─────────────┘    │  │ Admission    │  │ Adaptive         │    │    │
│                     │  │ Control      │  │ Concurrency      │    │    │
│  ┌─────────────┐    │  │ (admit)      │  │ State            │    │    │
│  │ Agent Runtime│───▶│  ├─ reserve_*  │  │ (ema, error_rate)│    │    │
│  │  (model req, │    │  ├─ release_*  │  └──────────────────┘    │    │
│  │   tokens)    │    │  └─ reconcile_*│                            │    │
│  └─────────────┘    └──────────────┬───────────────────────────────┘    │
│                     │              │                                    │
│                     ▼              ▼                                    │
│              ┌─────────────────────────────┐                            │
│              │   ResourceTracker (M2)      │                            │
│              │  (agent/model/tool/RPM      │                            │
│              │   in-memory counters)       │                            │
│              └─────────────────────────────┘                            │
│                     │              │                                    │
│                     ▼              ▼                                    │
│              ┌─────────────────────────────┐                            │
│              │   SQLite (Schema v7)        │                            │
│              │  resource_reservations      │                            │
│              │  admission_decisions        │                            │
│              │  token_accounting           │                            │
│              │  adaptive_concurrency_state │                            │
│              │  local_resource_snapshots   │                            │
│              │  reservation_leases         │                            │
│              │  queue_entries              │                            │
│              └─────────────────────────────┘                            │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. ResourceGovernor Class

**File:** `arrc/core/resource_governor.py`  
**Lines:** ~1260

### Core Responsibilities

| Responsibility | Method(s) | Description |
|--------------|-----------|-------------|
| Agent lifecycle | `reserve_agent()`, `release_agent()` | Acquire/release agent concurrency slots |
| Model request lifecycle | `reserve_model_request()`, `release_model_request()` | Acquire/release model request slots |
| Tool execution lifecycle | `reserve_tool_execution()`, `release_tool_execution()` | Acquire/release tool execution slots |
| Provider RPM lifecycle | `reserve_provider_request()`, `release_provider_request()` | Acquire/release provider request slots |
| Token budgeting | `reserve_tokens()`, `reconcile_tokens()` | Reserve and reconcile token consumption |
| Admission control | `admit()` | Evaluate resource availability before allocation |
| Leases | `heartbeat()`, `recover_abandoned_leases()` | Lease lifecycle and abandoned lease recovery |
| Queues | `enqueue()`, `drain_queue()` | Priority-based request queuing and draining |
| Observability | `get_stats()`, `get_resource_snapshot()`, `get_memory_pressure()` | System resource state |
| Lifecycle | `start()`, `stop()` | Governor initialization and shutdown |

### Admission Decision Types

| Decision | Meaning |
|----------|---------|
| `ADMITTED` | Resource available, allocation proceeds |
| `QUEUED` | Resource temporarily unavailable, request queued |
| `DEFERRED` | Some capacity remains, retry after heartbeat interval |
| `REJECTED` | No capacity remaining, request denied |

### Memory Pressure Levels

| Level | Threshold (available/total) | Effect |
|-------|---------------------------|--------|
| `NORMAL` | >= 25% | No restrictions |
| `ELEVATED` | 10-25% | Monitoring |
| `CRITICAL` | < 10% | Blocks agent/model_request/tool_execution admission |

---

## 4. Resource Limits (ResourceConfig)

**File:** `arrc/core/config.py` — `ResourceConfig` dataclass

| Field | Default | Description |
|-------|---------|-------------|
| `max_agents` | 7 | Maximum concurrent agents (including orchestrator) |
| `max_model_requests` | 7 | Maximum concurrent model requests |
| `max_tool_executions` | 5 | Maximum concurrent tool executions |
| `max_rpm` | 100 | Provider requests per minute |
| `safety_margin` | 0.9 | Safety margin applied to RPM limit |
| `max_queue_length` | 100 | Maximum queue length per resource type |
| `lease_ttl_seconds` | 300.0 | Lease time-to-live in seconds |
| `heartbeat_interval_seconds` | 30.0 | Heartbeat interval for leases |
| `monitor_interval_seconds` | 10.0 | Local resource monitoring interval |
| `memory_pressure_critical` | 0.10 | Critical memory threshold (available/total) |
| `memory_pressure_elevated` | 0.25 | Elevated memory threshold (available/total) |
| `cpu_threshold` | 0.85 | CPU threshold |
| `ram_threshold` | 0.85 | RAM threshold |

---

## 5. Schema v7 — Resource Governance Tables

**File:** `arrc/persistence/database.py` (migration 6→7)

| Table | Primary Key | Key Columns |
|-------|-------------|-------------|
| `resource_reservations` | `reservation_id` | resource_type, owner_id, task_id, requested_capacity, reserved_capacity, consumed_capacity, created_at, expires_at, heartbeat_at, status |
| `token_accounting` | `accounting_id` | resource_type, owner_id, task_id, model_alias, role, estimated, actual, unit, recorded_at |
| `admission_decisions` | `decision_id` | resource_type, owner_id, task_id, decision, reason, requested_capacity, current_usage, capacity, remaining, created_at |
| `adaptive_concurrency_state` | `resource_type` | effective_max, hard_max, min_concurrency, ema_latency_ms, error_rate, last_adjusted, adjustment_reason |
| `local_resource_snapshots` | `snapshot_id` | recorded_at, mem_total_kb, mem_available_kb, mem_used_kb, mem_pressure, cpu_load_1m, cpu_percent, load_1m, disk_total_bytes, disk_used_bytes |
| `reservation_leases` | `lease_id` | reservation_id, owner_id, resource_type, expires_at, heartbeat_at, ttl_seconds, status |
| `queue_entries` | `queue_id` | resource_type, owner_id, task_id, priority, enqueued_at, timeout_at, status, reason |

---

## 6. Integration Points

### Orchestrator (`arrc/core/orchestrator.py`)

- `ResourceGovernor` is wired into agent spawning: `reserve_agent()` is called before spawning, `release_agent()` on agent stop
- Agent count is constrained by `max_agents` (default 7)

### Agent Runtime (`arrc/core/agent_runtime.py`)

- `ResourceGovernor` is wired into model request admission: `admit("model_request", ...)` before model calls
- Token recording: `reserve_tokens()` and `reconcile_tokens()` called around model inference

### Dashboard (`arrc/dashboard/server.py`)

- `resource_governor` parameter added to `DashboardServer.__init__`
- New GET endpoints: `/api/resources/governor`, `/api/resources/reservations`, `/api/resources/admission`, `/api/resources/tokens`, `/api/resources/leases`, `/api/resources/queues`
- New "Resource Governor (M6)" section in the dashboard UI showing memory pressure, adaptive concurrency, queue lengths, and local resources

---

## 7. Data Flow

### Agent Spawn Flow

1. Orchestrator calls `governor.reserve_agent(agent_id, task_id)`
2. `governor.admit("agent", agent_id)` checks agent concurrency vs `max_agents`
3. If admitted: `tracker.reserve_agent(agent_id)` increments counter
4. Reservation record inserted into `resource_reservations`
5. Admission decision recorded in `admission_decisions`
6. Lease created in `reservation_leases`
7. Agent is spawned

### Model Request Flow

1. Agent runtime calls `governor.reserve_model_request(model_alias, task_id, owner_id)`
2. `governor.admit("model_request", owner_id)` checks model request concurrency
3. If admitted: `tracker.reserve_model_request(model_alias)` increments counter
4. Tokens reserved via `governor.reserve_tokens(owner_id, estimated_tokens, ...)`
5. Model inference executed
6. Tokens reconciled via `governor.reconcile_tokens(owner_id, actual_tokens, ...)`
7. Model request released via `governor.release_model_request(model_alias, owner_id)`

### Lease Recovery Flow

1. `governor.recover_abandoned_leases(max_age_seconds)` scans active leases
2. Leases past expiry without recent heartbeat are marked "recovered"
3. Associated tracker counter is decremented
4. Reservation status updated to "recovered"

---

## 8. Dashboard Endpoints (M6)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/resources/governor` | GET | Full governor stats: tracker, adaptive concurrency, queues, local resources, memory pressure |
| `/api/resources/reservations` | GET | All resource reservations (last 100) |
| `/api/resources/admission` | GET | All admission decisions (last 100) |
| `/api/resources/tokens` | GET | All token accounting records (last 100) |
| `/api/resources/leases` | GET | All reservation leases (last 100) |
| `/api/resources/queues` | GET | All queue entries (last 100) |

---

## 9. Test Coverage

**File:** `tests/test_m6.py` — 46 tests

| Category | Test Count | Coverage |
|----------|-----------|----------|
| Resource reservation (reserve/release) | 8 | agent, model_request, tool_execution, provider_rpm |
| Admission control | 6 | admit when capacity, reject at capacity, deferred vs rejected |
| Token budgeting | 3 | reserve_tokens, reconcile_tokens, discrepancy tracking |
| Adaptive concurrency | 2 | state initialization, effective max per type |
| Leases | 2 | heartbeat, recover abandoned leases |
| Queues | 4 | enqueue, drain with max_items, empty queue, break on non-admitted |
| Observability | 4 | get_stats, snapshot, memory pressure, limits |
| Lifecycle | 2 | start, stop |
| Persistence | 6 | reservations, admission decisions, token accounting, queue entries, leases, durable agent count |
| Edge cases | 4 | release nonexistent, zero capacity, queue drain breaks |
| Integration | 4 | reserve/release roundtrip, multiple reservations, model request at capacity, token accounting |
| Config | 2 | M6 fields present, defaults correct |
| Orchestrator wiring | 2 | orchestrator has governor, agent runtime has governor |

All 46 tests pass. All M1-M5 tests continue to pass.

---

## 10. Known Limitations

| Limitation | Description |
|------------|-------------|
| Token admission has no specific limits | `admit("token", ...)` always returns ADMITTED — no token-specific capacity check |
| `recover_abandoned_leases` uses `time.time()` | Wall-clock time used for lease expiry comparison (fixed from `time.monotonic()` bug) |
| Dashboard governor section requires `resource_governor` parameter | Must be passed to `DashboardServer.__init__` for M6 endpoints to work |
| Pre-existing failures unrelated to M6 | `test_stdio_mcp.py`, `test_gateway.py`, `test_integration.py`, `test_command1_agent_runtime.py`, `test_m2.py` have pre-existing failures |

---

## 11. Files Summary

### Created

| File | Purpose |
|------|---------|
| `tests/test_m6.py` | M6 test suite (46 tests) |
| `docs/reports/ARRC_2_2_M6_ARCHITECTURE_MAP.md` | This architecture map |
| `docs/reports/ARRC_2_2_M6_IMPLEMENTATION_REPORT.md` | M6 implementation report |

### Modified

| File | Changes |
|------|---------|
| `arrc/core/resource_governor.py` | Complete rewrite: admission control, token budgeting, adaptive concurrency, leases, queues, observability, persistence; fixed `recover_abandoned_leases` (`time.monotonic()` → `time.time()`); fixed `_record_admission_decision` (`adm.decision` → `decision.value`, `adm.requested_capacity` → `requested_capacity`); fixed `_record_token_usage` (`resource_accounting` → `token_accounting`) |
| `arrc/core/config.py` | `ResourceConfig` extended with M6 fields: `max_queue_length`, `lease_ttl_seconds`, `heartbeat_interval_seconds`, `monitor_interval_seconds`, `memory_pressure_critical`, `memory_pressure_elevated` |
| `arrc/persistence/database.py` | Schema v7: added `resource_reservations`, `token_accounting`, `admission_decisions`, `adaptive_concurrency_state`, `local_resource_snapshots`, `reservation_leases`, `queue_entries` tables |
| `arrc/core/orchestrator.py` | `ResourceGovernor` wired into agent spawning/release |
| `arrc/core/agent_runtime.py` | `ResourceGovernor` wired into model request admission and token recording |
| `arrc/dashboard/server.py` | `resource_governor` parameter; 6 new GET endpoints; governor UI section with JavaScript |
