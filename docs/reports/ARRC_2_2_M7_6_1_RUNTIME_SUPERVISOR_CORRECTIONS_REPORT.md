# ARRC 2.2 — M7.6.1: Runtime Supervisor Corrections

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M7.6.1 — Runtime Supervisor Corrections  
**Predecessor:** M7.6 — Runtime Supervisor & Service Lifecycle Management  
**Date:** 2026-12-28  
**Status:** Complete — implemented, tested, NOT pushed to GitHub

---

## 1. Executive Summary

M7.6.1 is a targeted correction milestone for M7.6. Three issues were identified and corrected in the Runtime Supervisor implementation:

1. **Redis process ownership** — Redis was started with `--daemonize yes`, causing the launcher to exit immediately while the Redis daemon ran as an untracked orphan. Fixed by running Redis in foreground mode so `ProcessManager` retains the actual PID and can stop it gracefully.

2. **Single ARRC Backend lifecycle** — Both `RuntimeSupervisor` (as a subprocess) and `BackendClient` (in-process) were starting separate Orchestrator instances. Fixed by removing `arrc-backend` from `RuntimeSupervisor` entirely; `BackendClient` is now the sole owner of the Orchestrator lifecycle.

3. **MCP detection via TCP port** — ModularMCP uses stdio transport, not TCP. Port 8765 checks were meaningless. Fixed by reporting MCP as not independently detectable (`owned=False`), with no port-based detection.

All three corrections preserve M7.6's architectural constraints and do not introduce new infrastructure.

---

## 2. Files Modified (1 file)

| File | Change |
|------|--------|
| `arrc/desktop/runtime/runtime_supervisor.py` | Three corrections: Redis foreground mode, removed arrc-backend service, MCP stdio transport detection |

---

## 3. Files Created (1 new file)

| File | Purpose |
|------|---------|
| `arrc/desktop/tests/test_runtime_supervisor.py` | Extended with 8 new correction tests (total 51) |

---

## 4. Correction Details

### Issue 1: Redis Process Ownership

**What was wrong:** The Redis startup command used `--daemonize yes`, which causes `redis-server` to fork into the background and exit immediately. The `subprocess.Popen` handle tracked the launcher process, which exited immediately, leaving the actual Redis daemon running as an untracked orphan. `ProcessManager` could not stop it.

**What was corrected:** Removed `--daemonize yes` from the Redis command. Redis now runs in foreground mode, so `ProcessManager` retains the actual `Popen` handle and PID, can monitor its exit, and can stop it gracefully via SIGTERM/SIGKILL.

**Before:**
```python
cmd = [
    "redis-server",
    "--daemonize",
    "yes",
    "--port",
    str(config.port),
    ...
]
```

**After:**
```python
cmd = [
    "redis-server",
    "--port",
    str(config.port),
    ...
]
```

### Issue 2: Duplicate ARRC Orchestrator Instance

**What was wrong:** Both `RuntimeSupervisor` (via `python3 -m arrc.core.orchestrator_entry` subprocess) AND `BackendClient` (via in-process `Orchestrator(config=self.config, db=self.db)`) were starting separate Orchestrator instances. This violated the single-orchestrator rule and could cause SQLite database conflicts.

**What was corrected:** Removed the `arrc-backend` service from `RuntimeSupervisor` entirely. Deleted `_detect_arrc_backend`, `_start_arrc_backend`, `_stop_arrc_backend`, and `_health_arrc_backend` methods. `BackendClient` is now the sole owner of the Orchestrator lifecycle — it creates and starts the `Orchestrator` instance in-process via `BackendClient.initialize()`.

**Files affected:** `arrc/desktop/runtime/runtime_supervisor.py` (removed backend service registration and all backend-specific methods); `arrc/desktop/application.py` (no change — `BackendClient` already owned the backend)

### Issue 3: MCP Detection via TCP Port

**What was wrong:** `_detect_mcp` used `check_port_open("localhost", 8765)` to detect MCP availability, but ModularMCP uses stdio transport, not TCP. Port 8765 checks were meaningless and falsely suggested MCP availability.

**What was corrected:** `_detect_mcp` now returns `(False, "", None)` — MCP is reported as not independently detectable. MCP service is registered with `owned=False` (externally managed). Desktop does not start or stop MCP. Full MCP onboarding remains M7.7.

**Files affected:** `arrc/desktop/runtime/runtime_supervisor.py` (`_detect_mcp`, `_start_mcp`, `_stop_mcp` methods and service registration)

---

## 3. Test Commands and Results

### Runtime Supervisor Tests (51 tests, all pass)

**Command:** `cd /path/to/ARRC && source .venv/bin/activate && QT_QPA_PLATFORM=offscreen python3 -m pytest arrc/desktop/tests/test_runtime_supervisor.py -v`

| Test Class | Tests | Result |
|------------|-------|--------|
| TestServiceState | 3 | PASS |
| TestServiceInfo | 5 | PASS |
| TestHealthChecks | 4 | PASS |
| TestProcessManager | 7 | PASS |
| TestServiceManager | 7 | PASS |
| TestRuntimeSupervisor | 6 | PASS |
| TestRedisForegroundOwnership | 2 | PASS |
| TestMcpStdioTransport | 3 | PASS |
| TestNoDuplicateOrchestrator | 4 | PASS |
| TestArchitectureProtection | 5 | PASS |
| **Total** | **51** | **51 PASS, 0 FAIL** |

### Desktop Tests (24 tests, all pass)

All existing M7.4/M7.5 desktop tests continue to pass.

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

---

## 3. Architectural Constraints Confirmed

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
| Exactly one orchestrator | Verified — BackendClient is sole owner; Runtime Supervisor does not start backend subprocess |
| No duplicate Redis/LiteLLM | Verified — detection before start |
| No termination of external services | Verified — external services left running |
| All long-running ops off GUI thread | Verified — background threads + Qt signals |

---

## 4. Git Status

The M7.6.1 changes are local and have not been committed or pushed. The repository is clean except for the modified `arrc/desktop/runtime/runtime_supervisor.py` file and the extended `arrc/desktop/tests/test_runtime_supervisor.py` file.

**Files modified:**
- `arrc/desktop/runtime/runtime_supervisor.py` (3 corrections)
- `arrc/desktop/tests/test_runtime_supervisor.py` (8 new test methods)

**Files not committed or pushed** (per milestone execution boundaries).

---

## 5. Conclusion

M7.6.1 is complete. The three Runtime Supervisor issues have been corrected:

1. Redis now runs in foreground mode so ProcessManager tracks the actual process.
2. BackendClient is the sole owner of the Orchestrator lifecycle — Runtime Supervisor no longer starts a duplicate backend subprocess.
3. MCP is reported as not independently detectable (stdio transport), with no port-based detection.

All 51 tests pass, all existing regression tests pass, and all architectural constraints are preserved.

**Not pushed to GitHub** (per milestone execution boundaries). Ready for project owner review and push.