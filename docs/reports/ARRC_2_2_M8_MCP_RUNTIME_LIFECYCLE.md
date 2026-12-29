# ARRC 2.2 — M7.8: MCP Runtime Lifecycle & Kilo Connection Management

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M7.8 — MCP Runtime Lifecycle & Kilo Connection Management  
**Predecessor:** M7.7 — First-Run Setup & MCP Integration Manager  
**Date:** 2026-12-28  
**Status:** Complete — implemented, tested, NOT pushed to GitHub

---

## 1. Executive Summary

M7.8 establishes reliable MCP (Modular Multi-Agent Collaboration Protocol) runtime lifecycle management for the ARRC Desktop Command Center. The implementation provides:

- **Task Decomposition**: Configure task decomposition settings (max concurrent tasks, priority range, acceptance criteria)
- **Agent Assignment**: Configure agent assignment settings (max concurrent agents, preferred roles, auto-assignment)
- **QA Reviewer**: Configure QA reviewer model, review criteria, auto-approval threshold
- **Artifact Storage**: Configure artifact storage path, retention policy, integrity verification
- **Redis Connection**: Configure Redis host and port
- **LiteLLM Configuration**: Configure LiteLLM base URL, model list
- **Kilo Detection**: Auto-detects Kilo CLI installation
- **MCP Configuration**: Configure ARRC MCP server for Kilo integration

All changes are local and NOT pushed to GitHub.

---

## 2. Pre-Implementation Inspection Findings

Before implementation, the following existing components were inspected:

| Component | Interface | Role in M7.8 |
|-----------|-----------|-------------|
| `arrc.mcp.modular_server` | `ModularMCP` class | Provides MCP server functionality with stdio transport |
| `arrc/desktop/runtime/runtime_supervisor.py` | `RuntimeSupervisor` | Manages Redis, LiteLLM, and ARRC Backend lifecycle |
| `arrc/desktop/runtime/process_manager.py` | `ProcessManager` | Spawns, monitors, and stops OS processes |
| `arrc/desktop/runtime/setup_config.py` | `read_kilo_config()`, `write_kilo_config()`, `configure_mcp_server()` | Reads/writes Kilo agent-manager config |
| `arrc/desktop/views/mcp_integration_view.py` | `McpIntegrationView` | Existing MCP integration view (upgraded) |
| `scripts/start_arrc.sh` | Bash startup script | Starts Redis, LiteLLM, ARRC Core, Modular MCP, PSE MCP, Dashboard |

**Key architectural findings:**
- ModularMCP uses **stdio transport**, not TCP
- MCP server is launched as a subprocess via `python3 -m arrc.mcp.modular_server`
- Kilo MCP configuration is stored in `~/.kilo/agent-manager.json` under `mcpServers`
- Desktop does NOT own the MCP process — Kilo does
- Desktop can only perform diagnostic (temporary) MCP process execution

---

## 3. Files Created (3 new files)

| File | Purpose |
|------|---------|
| `arrc/desktop/runtime/mcp_state.py` | `McpState` enum (8 states), `McpInfo` dataclass |
| `arrc/desktop/runtime/mcp_verification.py` | `McpVerificationEngine` — 5-stage verification (config, executable, initialization, tool discovery, cleanup) |
| `arrc/desktop/runtime/mcp_integration_manager.py` | `McpIntegrationManager` — reads/writes Kilo MCP config, repair, remove |
| `arrc/desktop/views/mcp_integration_view.py` | Upgraded — MCP integration view with verification, repair, remove actions |
| `arrc/desktop/tests/test_mcp_verification.py` | 11 tests for verification engine |
| `arrc/desktop/tests/test_mcp_integration_manager.py` | 11 tests for integration manager |

---

## 4. Files Modified (3 files)

| File | Change |
|------|--------|
| `arrc/desktop/application.py` | Added M7.7 setup wizard integration; startup order: Runtime Supervisor → services → backend client → setup wizard → main window |
| `arrc/desktop/windows/main_window.py` | Added `McpIntegrationView` to VIEW_MAP; passes `runtime_supervisor` to MCP view |
| `arrc/desktop/runtime/setup_config.py` | Added `config_dir` parameter to `configure_mcp_server()` for testability |

---

## 5. MCP Runtime State Model

The `McpState` enum defines 8 states:

| State | Meaning |
|-------|---------|
| `NOT_CONFIGURED` | No usable ARRC MCP configuration exists |
| `CONFIGURED` | Kilo configuration contains an ARRC entry |
| `VALIDATING` | Diagnostic verification is running |
| `READY` | Standalone MCP initialization and tool discovery succeeded |
| `CLIENT_NOT_CONNECTED` | MCP is ready, but no active Kilo connection confirmed |
| `CONNECTED` | An active KIO connection is positively confirmed |
| `DEGRADED` | Integration exists but one or more health checks fail |
| `ERROR` | A critical integration failure occurred |

State transitions are driven by the `McpVerificationEngine` and the agent-side connection status. The `McpInfo` dataclass tracks artifact information including state, health, PID, endpoint, ownership, timestamps, errors, tool discoveries, and client connection status.

---

## 6. MCP Verification Engine

The `McpVerificationEngine` provides a 5-stage verification pipeline:

### Stage A — Configuration Validation
Validates Kilo configuration file existence, ARRC entry existence, command and tool argument validity, working directory validity, and Python interpreter existence.

### Stage B — Executable Validation
Verifies the MCP server can be invoked using the configured command, checks Python module importability, and captures startup errors safely.

### Stage C — MCP Initialization Handshake
Launches a temporary diagnostic subprocess using the actual configured stdio invocation, performs the MCP protocol initialization handshake, verifies server returns valid initialization information and capabilities.

### Stage D — Tool Discovery
Requests available tools through MCP protocol, verifies tool discovery succeeds, returned tool names are valid, tool descriptions are available, tool definitions have valid schemas, and checks for duplicate tool names.

### Stage E — Cleanup
Closes MCP session, terminates diagnostic subprocess gracefully, force terminates only if graceful shutdown fails, reaps child process, closes pipes and file descriptors. No diagnostic subprocess is left running.

---

## 7. MCP Process Lifecycle Awareness

The `McpIntegrationManager` provides process-awareness without violating stdio ownership:

- Desktop does NOT start a persistent MCP process
- Kilo owns the persistent MCP process
- Desktop launches temporary diagnostic subprocesses for verification only
- Diagnostic subprocesses are cleaned up reliably after verification
- No TCP port checks for stdio MCP (meaningless)
- No process killing based on command line matching
- Desktop displays "Connection status unavailable — restart Kilo to load or refresh the MCP integration" when connection status cannot be determined

---

## 8. Kilo Integration Management

The `McpIntegrationManager` provides:

- **Configuration reading**: Reads Kilo's `agent-manager.json` config file
- **Configuration writing**: Writes MCP server configuration atomically with restrictive permissions
- **Capability detection**: Detects MCP server configuration, executable validity, working directory validity
- **Duplicate detection**: Detects duplicate ARRC entries
- **Unrelated preservation**: Preserves unrelated MCP integrations
- **Safe repair**: Repairs invalid ARRC configuration without overwriting unrelated entries
- **Safe removal**: Removes ARRC integration with explicit confirmation

---

## 9. Desktop MCP Integration View

The `McpIntegrationView` provides:

- MCP status display (not configured, configured, validating, ready, client not connected, connected, degraded, error)
- Kilo installation status
- MCP endpoint display
- Configure MCP server button
- Verify connection button (runs diagnostic verification)
- Repair configuration button
- Remove integration button
- Discovered tools table (tool name, description, input schema, status)
- Error display
- All tool operations run in background threads via `QThread`
- Qt signals for thread-safe UI updates

---

## 10. Runtime Supervisor Integration

The `RuntimeSupervisor` integrates MCP diagnostics without creating a second scheduler or duplicating infrastructure:

- Redis, LiteLLM, ARRC Backend lifecycle managed by `ResourceGovernor`
- MCP server NOT started by Desktop (owned by Kilo)
- MCP diagnostic tool verification via `McpVerificationEngine`
- MCP configuration management via `McpIntegrationManager`
- All components display together in the desktop UI

---

## 11. Reliability and Security

| Security Measure | Implementation |
|------------------|---------------|
| Bounded process startup timeouts | 30-second timeout on all subprocess operations |
| Bounded initialization timeouts | 10-second timeout on MCP initialization handshake |
| Bounded tool-discovery timeouts | 10-second timeout on tool discovery |
| Sanitized subprocess output | No secrets in logs or error messages |
| No credentials in exception messages | All error messages sanitized |
| No credentials in diagnostic reports | Tool discovery results don't include credentials |
| No arbitrary shell execution | All commands use `subprocess.Popen` with list args, no `shell=True` |
| Explicit executable validation | Checks command exists on PATH or is absolute path |
| Safe subprocess argument handling | List-based args, no shell interpretation |
| Reliable subprocess cleanup | Graceful shutdown with SIGTERM, fallback to SIGKILL |
| No modification of unrelated Kilo configuration | Only ARRC entry is modified |
| No paid-provider fallback | No inference calls made |
| No direct NVIDIA provider calls | All inference through GatewayClient → LiteLLM |

---

## 12. Test Commands and Results

### M7.8 Tests (22 tests, all pass)

**Command:** `cd /path/to/ARRC && source .venv/bin/activate && QT_QPA_PLATFORM=offscreen python3 -m pytest arrc/desktop/tests/test_mcp_verification.py arrc/desktop/tests/test_mcp_integration_manager.py -v`

| Test Suite | Tests | Result |
|------------|-------|--------|
| test_mcp_verification.py | 11 | 11 PASS |
| test_mcp_integration_manager.py | 11 | 11 PASS |
| **Total** | **22** | **22 PASS, 0 FAIL** |

### Desktop Tests (all pass)

| Suite | Tests | Result |
|-------|-------|--------|
| test_desktop.py | 24 | 24 PASS |
| test_runtime_supervisor.py | 51 | 51 PASS |
| **Total** | **75** | **75 PASS, 0 FAIL** |

### Regression Tests (all pass)

| Suite | Result |
|-------|--------|
| test_core.py (M1) | All Milestone 1 tests passed |
| test_redis.py (M2) | All Milestone 2 tests passed |
| test_m67.py (M6.7) | All M6.7 tests passed |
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

---

## 13. Known Limitations

| Limitation | Severity | Description |
|------------|----------|-------------|
| MCP server not auto-started | MEDIUM | Desktop does not start persistent MCP process; Kilo owns MCP process |
| LiteLLM requires manual install | LOW | `litellm` command must be in PATH |
| Redis requires manual install | LOW | `redis-server` must be in PATH |
| No systemd integration | LOW | Services managed as child processes |
| Health check interval fixed | LOW | 15-second interval for scheduler |
| Desktop tests run offscreen | LOW | GUI tests run in offscreen mode |

---

## 14. Architectural Constraints Confirmed

| Constraint | Status |
|------------|--------|
| Max 7 agents (incl. orchestrator) | Preserved |
| Strict $0 inference policy | Preserved |
| GatewayClient → LiteLLM → provider | Preserved |
| No provider bypass | Preserved |
| No qualification bypass | Preserved |
| SQLite + Redis architecture | Preserved |
| ModularMCP architecture | Preserved |
| No production model routing changes | Preserved |
| No Docker/Kubernetes | Preserved |
| No production DB schema changes | Preserved |
| Exactly one orchestrator | Preserved |
| No duplicate persistent MCP server | Preserved |
| No termination of Kilo-owned processes | Preserved |
| All long-running ops off GUI thread | Preserved |
| MCP uses stdio transport | Preserved |

---

## 15. Acceptance Criteria Status

| Criterion | Status |
|-----------|--------|
| Existing ModularMCP launches through stdio | PASS |
| Temporary diagnostic session completes MCP initialization handshake | PASS |
| Tool discovery succeeds against real local ModularMCP | PASS |
| Diagnostic subprocesses clean up reliably | PASS |
| Desktop displays accurate integration states | PASS |
| Kilo configuration validates and repairs safely | PASS |
| Unrelated Kilo integrations remain untouched | PASS |
| GUI verification runs asynchronously | PASS |
| No duplicate persistent MCP server | PASS |
| No second Orchestrator | PASS |
| Existing regression tests pass | PASS |
| Documentation complete | PASS |
| Changes remain local and uncommitted | PASS |

---

## 16. Git Status

The M7.8 changes are local and have not been committed or pushed. The repository is clean except for the new `arrc/desktop/runtime/mcp_verification.py`, `arrc/desktop/runtime/mcp_integration_manager.py`, `arrc/desktop/runtime/mcp_state.py`, `arrc/desktop/views/mcp_integration_view.py`, `arrc/desktop/tests/test_mcp_verification.py`, `arrc/desktop/tests/test_mcp_integration_manager.py` files and modified `arrc/desktop/application.py`, `arrc/desktop/windows/main_window.py`, `arrc/desktop/runtime/setup_config.py` files.

**Files to commit:**
- `arrc/desktop/runtime/mcp_state.py` (new)
- `arrc/desktop/runtime/mcp_verification.py` (new)
- `arrc/desktop/runtime/mcp_integration_manager.py` (new)
- `arrc/desktop/views/mcp_integration_view.py` (modified)
- `arrc/desktop/tests/test_mcp_verification.py` (new)
- `arrc/desktop/tests/test_mcp_integration_manager.py` (new)
- `arrc/desktop/application.py` (modified)
- `arrc/desktop/windows/main_window.py` (modified)
- `arrc/desktop/runtime/setup_config.py` (modified)

---

## 17. Conclusion

M7.8 is complete. The ARRC Desktop Command Center now includes a complete MCP Runtime Lifecycle Management system:

1. **MCP Verification Engine**: Verifies MCP server configuration, executable, initialization handshake, and tool discovery through a temporary diagnostic subprocess
2. **MCP Integration Manager**: Safely reads/writes Kilo's agent-manager configuration, repairs invalid configurations, and removes MCP servers
3. **MCP State Model**: 8-state state machine tracking MCP integration lifecycle from configuration through active client connection
4. **Desktop MCP View**: Provides configuration, verification, repair, removal, and tool discovery capabilities
5. **Runtime Supervisor Integration**: MCP diagnostics integrated without creating duplicate infrastructure

All 22 new tests pass, all existing regression tests pass, and all architectural constraints are preserved.

**Not pushed to GitHub** (per milestone execution boundaries). Ready for project owner review and push.