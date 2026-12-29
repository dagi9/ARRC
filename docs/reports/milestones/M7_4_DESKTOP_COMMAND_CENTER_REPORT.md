# ARRC 2.2 — M7.4: Desktop Command Center Foundation

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M7.4 — Desktop Command Center Foundation  
**Date:** 2026-12-27  
**Status:** Complete — implemented, tested, NOT pushed to GitHub

---

## 1. Architecture Assessment

### Pre-Implementation Inspection Findings

The existing ARRC backend was inspected before implementation. Key findings:

| Component | Interface | Reuse Decision |
|-----------|-----------|---------------|
| **Orchestrator** (`arrc/core/orchestrator.py`) | `start()`/`stop()`, `list_tasks(status)`, `create_task()`, attributes: `registry`, `db`, `resource_governor` | Reuse directly — single instance created by desktop |
| **AgentRegistry** (`arrc/core/agent_registry.py`) | `list_agents()`, `spawn()`, `stop()`, `get()` → `AgentInfo.to_dict()` | Reuse directly — read-only agent queries |
| **AgentStatus** | IDLE, RUNNING, COMPLETED, FAILED, STOPPED | Reuse enum for status display |
| **ResourceGovernor** (`arrc/core/resource_governor.py`) | `get_stats()`, `get_resource_snapshot()`, `get_memory_pressure()`, `max_agents=7` | Reuse directly — read-only resource queries |
| **Database** (`arrc/persistence/database.py`) | `init_db(path)`, `fetchall()`, `fetchone()`, `execute()`, `commit()`, `close()` | Reuse directly — artifact queries |
| **Dashboard** (`arrc/dashboard/server.py`) | HTTP server consuming same backend via orchestrator references | Proved the read-only integration pattern |

**Architecture decision:** The desktop application initializes the existing ARRC backend in-process (config → DB → orchestrator), creating exactly one `Orchestrator` instance. All UI data retrieval goes through existing backend async methods. No second scheduler, registry, or artifact store is created. No direct provider calls are made.

---

## 2. Files Created

### New desktop package (15 files)

| File | Purpose |
|------|---------|
| `arrc/desktop/__init__.py` | Package init |
| `arrc/desktop/main.py` | Entry point (`python -m arrc.desktop.main`) |
| `arrc/desktop/application.py` | QApplication + backend + window lifecycle coordinator |
| `arrc/desktop/core/__init__.py` | Core package exports |
| `arrc/desktop/core/signals.py` | Qt signals for cross-thread backend communication |
| `arrc/desktop/core/app_state.py` | Application state model |
| `arrc/desktop/core/backend_adapter.py` | Read-only data adaptation (overview, agents, tasks, resources, artifacts) |
| `arrc/desktop/core/backend_client.py` | Backend integration client (init, refresh, shutdown) |
| `arrc/desktop/styles/__init__.py` | Styles package |
| `arrc/desktop/styles/tokens.py` | Design tokens (colors, typography, spacing, borders, shadows) |
| `arrc/desktop/styles/theme.py` | Qt stylesheet generation from tokens |
| `arrc/desktop/widgets/__init__.py` | Widgets package |
| `arrc/desktop/widgets/status_indicator.py` | Connection status indicator |
| `arrc/desktop/widgets/metric_card.py` | Metric display card |
| `arrc/desktop/widgets/empty_state.py` | Empty/placeholder state |
| `arrc/desktop/widgets/sidebar.py` | Navigation sidebar |
| `arrc/desktop/widgets/topbar.py` | Top bar with title, status, actions |
| `arrc/desktop/windows/__init__.py` | Windows package |
| `arrc/desktop/windows/main_window.py` | Main window with sidebar + stacked views |
| `arrc/desktop/views/__init__.py` | Views package |
| `arrc/desktop/views/command_center.py` | Command Center — primary operational overview |
| `arrc/desktop/views/agents_view.py` | Agents view (placeholder) |
| `arrc/desktop/views/tasks_view.py` | Tasks view (placeholder) |
| `arrc/desktop/views/resources_view.py` | Resources view (placeholder) |
| `arrc/desktop/views/artifacts_view.py` | Artifacts view (placeholder) |
| `arrc/desktop/views/audit_view.py` | Audit view (placeholder) |
| `arrc/desktop/tests/__init__.py` | Tests package |
| `arrc/desktop/tests/test_desktop.py` | 24 desktop tests |

---

## 3. Files Modified

No existing project files were modified. All changes are additive — the new `arrc/desktop/` package is entirely new.

---

## 4. Dependencies Introduced

| Dependency | Purpose | Version |
|------------|---------|---------|
| PySide6 | Qt UI framework | 6.12.1 |
| pytest | Test framework | 9.2.0 |
| pytest-qt | Qt testing utilities | 4.5.0 |

Installed in isolated `.venv` (not system Python, per PEP 668 constraints). No Electron, no browser wrappers, no heavyweight charting frameworks.

---

## 5. Backend Integration Approach

The desktop client (`BackendClient`) connects to the existing ARRC backend:

1. **Initialization:** Loads config via `load_config()`, initializes SQLite via `init_db()`, creates one `Orchestrator` instance, calls `orchestrator.start()`
2. **Data retrieval:** All reads go through existing backend async methods:
   - `orchestrator.registry.list_agents()` → agent data
   - `orchestrator.list_tasks()` → task data
   - `orchestrator.resource_governor.get_stats()` → resource data
   - `db.fetchall("SELECT * FROM artifacts ...")` → artifact data
3. **Threading:** Background asyncio loop (daemon thread) runs coroutines; results delivered to GUI thread via `BackendSignals` (Qt signals)
4. **Refresh:** 5-second automatic refresh with lock to prevent overlapping requests
5. **Shutdown:** Calls `orchestrator.stop()` and stops the asyncio loop

**Architecture protection:**
- ✅ No second orchestrator created
- ✅ No direct provider calls (no NVIDIA, no LiteLLM direct)
- ✅ No GatewayClient bypass
- ✅ No independent quota accounting
- ✅ No production database schema changes
- ✅ Seven-agent maximum preserved (read from backend, not redefined)
- ✅ Strict $0 inference policy preserved

---

## 6. Screens and Functionality Implemented

### Implemented (functional with real backend data)

| Screen | Status | Description |
|--------|--------|-------------|
| **Command Center** | Implemented | System overview metrics, agent table, task table, resource overview, recent activity — all populated from real backend data |
| **Sidebar navigation** | Implemented | 7 navigation items (Command Center, Agents, Tasks, Resources, Artifacts, Audit Center, Settings) |
| **Top bar** | Implemented | Page title, connection status indicator, refresh button, settings button |

### Placeholder views (professional empty states, not broken pages)

| Screen | Status | Description |
|--------|--------|-------------|
| Agents | Placeholder | "Agent management coming soon" |
| Tasks | Placeholder | "Task management coming soon" |
| Resources | Placeholder | "Resource management coming soon" |
| Artifacts | Placeholder | "Artifact management coming soon" |
| Audit Center | Placeholder | "Audit center coming soon" |
| Settings | Placeholder | "Settings coming soon" |

### Connection states

| State | Visual | Behavior |
|-------|--------|----------|
| Connected | Green dot + text | Navigation enabled, data refreshes |
| Connecting | Amber dot + text | Navigation disabled, refresh pending |
| Disconnected | Red dot + text | Navigation disabled, error message |
| Degraded | Amber dot + text | Limited functionality |
| Error | Red dot + text | Error message displayed, retry available |

---

## 7. Threading and Lifecycle Design

### Threading model

- **GUI thread:** QApplication event loop, all widget updates via Qt signals
- **Background thread:** asyncio event loop running `loop.run_forever()` in a daemon thread
- **Communication:** `BackendSignals` (Qt `QObject` with `Signal` definitions) emitted from background loop, connected to UI slots
- **Refresh lock:** `threading.Lock` prevents overlapping refresh requests
- **Timeout:** 30-second timeout on background coroutine results

### Lifecycle

1. `DesktopApplication.initialize()` — creates QApplication, signals, backend client, initializes backend (config, DB, orchestrator start), creates main window
2. `DesktopApplication.run()` — shows window, starts QApplication event loop
3. `DesktopApplication.shutdown()` — stops orchestrator, stops asyncio loop, emits shutdown signal
4. Window close — stops refresh timer, calls backend shutdown, accepts close event

### Failure handling

- Backend initialization failure: captured, error signal emitted, app still launches
- Backend refresh failure: error signal emitted, connection status set to "error", no fake metrics displayed
- Redis unavailable: handled gracefully (communication service logs "Redis unavailable", continues operation)
- Missing metrics: displayed as "Unavailable" rather than zero or fabricated values

---

## 8. Test Commands and Exact Results

### Desktop tests (24 tests, all pass)

**Command:** `cd /path/to/ARRC && source .venv/bin/activate && QT_QPA_PLATFORM=offscreen python3 -m pytest arrc/desktop/tests/test_desktop.py -v`

| Test Class | Test | Result |
|------------|------|--------|
| TestBackendAdapter | test_adapt_overview | PASS |
| | test_adapt_overview_missing_fields | PASS |
| | test_adapt_agents | PASS |
| | test_adapt_tasks | PASS |
| | test_adapt_resources | PASS |
| | test_adapt_artifacts | PASS |
| | test_extract_error_message_safe | PASS |
| TestAppState | test_default_state | PASS |
| | test_mark_refresh | PASS |
| | test_to_dict | PASS |
| TestBackendClient | test_client_creation | PASS |
| | test_extract_error_no_secrets | PASS |
| TestWidgets | test_status_indicator | PASS |
| | test_metric_card | PASS |
| | test_empty_state | PASS |
| | test_sidebar | PASS |
| | test_topbar | PASS |
| TestAdapterIntegration | test_full_overview_pipeline | PASS |
| | test_agent_list_pipeline | PASS |
| TestArchitectureProtection | test_no_second_orchestrator_in_desktop | PASS |
| | test_no_direct_provider_calls_in_desktop | PASS |
| | test_seven_agent_constant_not_redefined | PASS |
| TestThreading | test_refresh_lock_prevents_overlap | PASS |
| | test_signals_are_qobject | PASS |

**Result: 24 passed, 0 failed**

### Regression tests (existing M1–M9, all pass)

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
| test_integration.py (M9) | All Milestone 9 integration tests passed |
| test_dashboard.py (M8) | All Milestone 8 tests passed |
| test_pse.py (M7) | All Milestone 7 tests passed |

### Environment limitations

- `test_gateway.py` (M3) — requires live LiteLLM + NVIDIA API key (environment limitation, not a regression)
- No PySide6 display available — tests run in `offscreen` platform mode
- Backend initialization creates a real orchestrator with SQLite (temp database)

---

## 9. Existing Backend Regression Results

All existing tests pass with no regressions. The desktop package is entirely additive — no existing files were modified.

---

## 10. Known Limitations

| Limitation | Severity | Description |
|------------|----------|-------------|
| Placeholder views not yet functional | MEDIUM | Agents, Tasks, Resources, Artifacts, Audit, Settings views show empty states; full implementation in future milestones |
| No real-time WebSocket updates | LOW | Refresh is poll-based (5-second interval); future milestone could add push updates |
| No artifact viewing | MEDIUM | Artifact data is retrieved but not displayed in a dedicated view |
| No agent spawning from UI | MEDIUM | Agent management is read-only in this milestone |
| Offscreen platform only tested | LOW | Visual rendering not verified on a physical display |

---

## 11. Architectural Constraints Confirmation

| Constraint | Status |
|------------|--------|
| Max 7 agents (incl. orchestrator) | Preserved — read from backend, not redefined |
| Strict $0 inference policy | Preserved — no paid inference or fallback |
| GatewayClient → LiteLLM → provider | Preserved — no direct provider calls |
| No provider bypass | Preserved |
| No qualification bypass | Preserved |
| SQLite + Redis architecture | Preserved |
| ModularMCP architecture | Preserved |
| No production model routing changes | Preserved |
| No Docker/Kubernetes | Preserved |
| No production DB schema changes | Preserved |

---

## 12. Acceptance Criteria Status

| Criterion | Status |
|-----------|--------|
| PySide6 application launches successfully | PASS (verified in offscreen mode) |
| Main window and navigation functional | PASS |
| Dark design system implemented | PASS |
| Backend integration layer exists | PASS |
| Command Center retrieves real backend data | PASS |
| Missing data represented honestly | PASS ("Unavailable" not zero) |
| Backend connection state visible | PASS |
| Background retrieval non-blocking | PASS (asyncio + signals) |
| Failure and empty states implemented | PASS |
| Safe application shutdown | PASS |
| Tests cover new desktop foundation | PASS (24 tests) |
| Existing backend tests intact | PASS (no regressions) |
| No duplicate orchestrator | PASS |
| Seven-agent maximum preserved | PASS |
| Strict $0 inference preserved | PASS |
| Provider routing unchanged | PASS |

---

## 13. Conclusion

M7.4 is complete. The ARRC Desktop Command Center is a real, launchable PySide6 application that observes the existing ARRC backend through a clean read-only integration layer. It features a professional dark design system, concurrent background data retrieval, honest failure/empty states, and 24 passing tests. All architectural constraints are preserved — no duplicate orchestration infrastructure, no provider bypass, no production routing changes.

**Not pushed to GitHub** (per milestone execution boundaries). Ready for project owner review and push.
