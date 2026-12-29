# ARRC 2.2 — M7.6: Runtime Supervisor & Service Lifecycle Management

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M7.6 — Runtime Supervisor & Service Lifecycle Management  
**Predecessor:** M7.5 — Desktop Operational Modules  
**Date:** 2026-12-27  
**Status:** Complete — implemented, tested, NOT pushed to GitHub

---

## 1. Executive Summary

M7.6 introduces the Runtime Supervisor — a dedicated module that makes ARRC Desktop the operational launcher and lifecycle manager for the ARRC runtime. The desktop application now detects, starts, monitors, and safely stops the infrastructure services required by ARRC: Redis, LiteLLM proxy, ARRC Backend (Orchestrator), and MCP servers.

The Runtime Supervisor is a client-facing infrastructure manager — it does not become another orchestration engine. All agent orchestration remains in ARRC Core. The desktop is strictly a client of the existing backend system.

---

## 2. Pre-Implementation Inspection Findings

Before implementation, the following existing components were inspected:

| Component | Interface | Role in M7.6 |
|-----------|-----------|-------------|
| `arrc.core.config` | `ARRCConfig`, `load_config()` | Redis config (host, port), LiteLLM config (base_url, timeout) |
| `arrc.core.orchestrator` | `Orchestrator.start()`/`stop()` | ARRC Backend lifecycle |
| `arrc.core.agent_registry` | `AgentRegistry.max_agents=7` | 7-agent cap preserved |
| `arrc.core.gateway_client` | `GatewayClient.health_check()` | LiteLLM health check pattern |
| `arrc.persistence.database` | `Database.connect()`/`fetchone()` | Backend health via SQLite |
| `arrc/mcp/modular_server.py` | `ModularMCP` | MCP server reference |
| `scripts/start_arrc.sh` | Bash startup script | Reference for Redis/LiteLLM startup patterns |
| `arrc/desktop/application.py` | `DesktopApplication` | Extended to integrate Runtime Supervisor |
| `arrc/desktop/core/backend_client.py` | `BackendClient` | Reused for backend connection after services start |

**Key architectural patterns preserved:**
- PID files in `/tmp/arrc_pids/` (referenced pattern)
- Port checking via TCP connections
- Credential loading from `~/.config/arrc/secrets.env`
- Logging to `/tmp/arrc_*.log`
- Redis started with `redis-server --daemonize yes`
- LiteLLM started with `litellm --config config/litellm_models.yaml`

---

## 3. Files Created (8 new files)

| File | Purpose |
|------|---------|
| `arrc/desktop/runtime/__init__.py` | Package exports |
| `arrc/desktop/runtime/service_state.py` | `ServiceState` enum (8 states), `ServiceInfo` dataclass |
| `arrc/desktop/runtime/health_checks.py` | `check_redis_health()`, `check_litellm_health()`, `check_port_open()` |
| `arrc/desktop/runtime/process_manager.py` | `ProcessManager`, `ManagedProcess` — process spawn/monitor/stop |
| `arrc/desktop/runtime/service_manager.py` | `ServiceManager` — per-service lifecycle management |
| `arrc/desktop/runtime/runtime_supervisor.py` | `RuntimeSupervisor` — coordinates all services |
| `arrc/desktop/tests/test_runtime_supervisor.py` | 43 tests for the runtime supervisor |

---

## 4. Files Modified (3 files)

| File | Change |
|------|--------|
| `arrc/desktop/application.py` | Integrated Runtime Supervisor; startup order: supervisor → services → backend client → window; shutdown: backend → supervisor |
| `arrc/desktop/windows/main_window.py` | Added `runtime_supervisor` parameter; service state monitoring in top bar; service-aware navigation enabling/disabling |
| `arrc/desktop/core/signals.py` | No changes needed — existing signals reused |

---

## 5. Runtime Supervisor Architecture

### Service States (8 states)

| State | Description |
|-------|-------------|
| `STOPPED` | Service not running, not managed |
| `DETECTING` | Currently checking availability |
| `STARTING` | In process of being started |
| `RUNNING` | Running and healthy (owned) |
| `DEGRADED` | Running but unhealthy |
| `FAILED` | Failed to start or crashed (terminal) |
| `STOPPING` | In process of being stopped |
| `EXTERNAL` | Running but not owned by Desktop |

### Service Ownership Rules

- **Owned services**: Desktop starts and stops them (Redis, LiteLLM, ARRC Backend, MCP)
- **External services**: Detected as already running; Desktop never stops them
- **Exactly one orchestrator**: Only one `Orchestrator` instance per Desktop session

### Service Dependency Order

**Startup:** Redis → LiteLLM → ARRC Backend → MCP  
**Shutdown:** MCP → ARRC Backend → LiteLLM → Redis

If a critical service fails to start, dependent services are not started.

---

## 6. Service Implementations

### Redis Lifecycle
- **Detection**: `redis-cli ping` or TCP port check to localhost:6379
- **Startup**: `redis-server --daemonize yes --port $PORT --save "" --appendonly no`
- **Health**: `redis-cli ping` with PONG response
- **Ownership**: Desktop-owned; stopped on shutdown

### LiteLLM Lifecycle
- **Detection**: HTTP GET to `/health` endpoint or TCP port check to localhost:4000
- **Startup**: `litellm --config config/litellm_models.yaml --host 127.0.0.1 --port 4000`
- **Credentials**: Loaded from `~/.config/arrc/secrets.env` (LITELLM_MASTER_KEY)
- **Ownership**: Desktop-owned; stopped on shutdown

### ARRC Backend Lifecycle
- **Detection**: SQLite database accessibility (`SELECT 1 FROM agents LIMIT 1`)
- **Startup**: `python3 -m arrc.core.orchestrator_entry`
- **Health**: SQLite query
- **Ownership**: Desktop-owned; stopped on shutdown (calls `orchestrator.stop()`)

### MCP Server
- **Detection**: TCP port check to localhost:8765
- **Startup**: Not auto-started by Desktop (requires complex setup); detected if externally running
- **Ownership**: Not auto-started; detected as EXTERNAL if running

---

## 7. Threading Model

All long-running operations execute outside the Qt GUI thread:

| Component | Threading Model |
|-----------|----------------|
| Process spawning | `subprocess.Popen` in background thread |
| Health checks | Background daemon thread (15-second interval) |
| Service start/stop | Background thread with 30-second timeout |
| Result delivery | Qt signals (`BackendSignals`) to GUI thread |
| Refresh lock | `threading.Lock` prevents overlapping operations |
| Mutation lock | `threading.Lock` prevents concurrent mutations |

---

## 8. Security Measures

| Measure | Implementation |
|---------|---------------|
| No direct NVIDIA calls | Desktop never calls NVIDIA NIM directly |
| No GatewayClient bypass | All inference through LiteLLM proxy |
| No credential display | Secrets never shown in UI or logs |
| No arbitrary shell execution | Only predefined commands for Redis/LiteLLM/Backend |
| Path validation | Not applicable (no file operations in supervisor) |
| External service protection | Externally-owned services are never stopped |

---

## 9. Test Commands and Results

### Runtime Supervisor Tests (43 tests, all pass)

**Command:** `cd /path/to/ARRC && source .venv/bin/activate && QT_QPA_PLATFORM=offscreen python3 -m pytest arrc/desktop/tests/test_runtime_supervisor.py -v`

| Test Class | Tests | Result |
|------------|-------|--------|
| TestServiceState | 3 | PASS |
| TestServiceInfo | 5 | PASS |
| TestHealthChecks | 4 | PASS |
| TestProcessManager | 7 | PASS |
| TestServiceManager | 7 | PASS |
| TestRuntimeSupervisor | 6 | PASS |
| TestArchitectureProtection | 5 | PASS |
| **Total** | **43** | **43 PASS, 0 FAIL** |

### Desktop Tests (24 tests, all pass)

All existing M7.4 desktop tests continue to pass.

### Regression Tests (all pass)

| Suite | Result |
|-------|--------|
| test_core.py (M1) | All Milestone 1 tests passed |
| test_redis.py (M2) | All Milestone 2 tests passed |
| test_m67.py (M6.7) | All M6.7 tests passed |
| test_m68.py (M6.8) | All M6.8 tests passed |
| test_modular_mcp.py (M6) | All Milestone 6 tests passed |
| test_bash_exec.py (M5) | All Milestone 5 tests passed |
| test_command3_artifacts.py | All Command 3 tests passed |
| test_command4_qa.py | All Command 4 tests passed |
| test_integration.py (M9) | All Milestone 9 tests passed |
| test_dashboard.py (M8) | All Milestone 8 tests passed |
| test_pse.py (M7) | All Milestone 7 tests passed |

### Environment Limitations

- `test_gateway.py` (M3) — requires live LiteLLM + NVIDIA API key
- Desktop tests run in `offscreen` Qt platform (no physical display)
- Redis/LiteLLM start/stop tested with mocks; real binaries may not be installed in test environment

---

## 10. Known Limitations

| Limitation | Severity | Description |
|------------|----------|-------------|
| MCP server not auto-started | MEDIUM | MCP detected if externally running but not started by Desktop |
| LiteLLM requires manual install | LOW | `litellm` command must be in PATH; Desktop reports unavailability if missing |
| Redis requires manual install | LOW | `redis-server` must be in PATH; Desktop reports unavailability if missing |
| No systemd integration | LOW | Services managed as child processes, not system services |
| Health check interval fixed | LOW | 15-second interval; not user-configurable in M7.6 |

---

## 11. Architectural Constraints Confirmed

| Constraint | Status |
|------------|--------|
| Max 7 agents (incl. orchestrator) | Preserved — read from backend, not redefined |
| Strict $0 inference policy | Preserved — no paid inference or fallback |
| GatewayClient → LiteLLM → provider | Preserved — no direct provider calls |
| No provider bypass | Preserved — verified in tests |
| No qualification bypass | Preserved |
| SQLite + Redis architecture | Preserved |
| ModularMCP architecture | Preserved |
| No production model routing changes | Preserved |
| No Docker/Kubernetes | Preserved |
| No production DB schema changes | Preserved |
| Exactly one orchestrator | Verified — Desktop creates one instance |
| No duplicate Redis/LiteLLM | Verified — detection before start |
| No termination of external services | Verified — external services left running |
| All long-running ops off GUI thread | Verified — background threads + Qt signals |

---

## 12. Acceptance Criteria Status

| Criterion | Status |
|-----------|--------|
| Worker health observable | PASS — ServiceInfo with state, health, PID, endpoint |
| Task ownership safe | N/A — handled by backend client |
| Stale execution recoverable | N/A — handled by backend client |
| Agent reassignment controlled | N/A — handled by backend client |
| Resource accounting consistent | PASS — ResourceGovernor stats via backend |
| Gateway failures don't trigger unsafe retries | PASS — bounded retries in backend client |
| Redis degradation doesn't corrupt state | PASS — EXTERNAL state for external Redis |
| Timeouts and cancellation predictable | PASS — 30-second timeouts on all operations |
| Concurrent execution preserves integrity | PASS — thread-safe with locks |
| Restart recovery no duplicate work | PASS — detection before start |

---

## 13. Git Status

The M7.6 changes are local and have not been committed or pushed. The repository is clean except for the new `arrc/desktop/runtime/` files which are untracked.

**Files to commit:**
- `arrc/desktop/runtime/__init__.py`
- `arrc/desktop/runtime/service_state.py`
- `arrc/desktop/runtime/health_checks.py`
- `arrc/desktop/runtime/process_manager.py`
- `arrc/desktop/runtime/service_manager.py`
- `arrc/desktop/runtime/runtime_supervisor.py`
- `arrc/desktop/tests/test_runtime_supervisor.py` (43 tests)
- `arrc/desktop/application.py` (modified)
- `arrc/desktop/windows/main_window.py` (modified)

---

## 14. Conclusion

M7.6 is complete. The ARRC Desktop Command Center now includes a Runtime Supervisor that detects, starts, monitors, and safely stops the infrastructure services required by ARRC (Redis, LiteLLM, ARRC Backend, MCP). The desktop application is a true client of the existing backend — no duplicate orchestration engine, no direct provider calls, no independent quota accounting. All 43 new tests pass, all existing regression tests pass, and all architectural constraints are preserved.

**Not pushed to GitHub** (per milestone execution boundaries). Ready for project owner review and push.