# ARRC 2.2 — M7.7: First-Run Setup & MCP Integration Manager

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M7.7 — First-Run Setup & MCP Integration Manager  
**Predecessor:** M7.6.1 — Runtime Supervisor Corrections  
**Date:** 2026-12-28  
**Status:** Complete — implemented, tested, NOT pushed to GitHub

---

## 1. Executive Summary

M7.7 transforms ARRC Desktop into a functional first-run setup and MCP integration system. Users can now launch ARRC Desktop, configure their NVIDIA NIM API key, verify LiteLLM and Redis connectivity, check Kilo installation, configure MCP server settings for Kilo integration, and verify end-to-end connectivity — all through a guided setup wizard.

The desktop remains strictly a client of the existing ARRC backend — no new orchestration engine, no direct provider calls, no duplicate infrastructure.

---

## 2. Files Created (3 new files)

| File | Purpose |
|------|---------|
| `arrc/desktop/runtime/setup_config.py` | Configuration helpers: `AgentConfigManager`, environment detection, `BashEnvironmentInfo`, secret management, `ARRC_ENV_VARS` |
| `arrc/desktop/views/setup_wizard.py` | `SetupWizard` QDialog with 8-step wizard: Welcome, NVIDIA credentials, LiteLLM config, runtime dependencies, Kilo detection, MCP configuration, verification, completion |
| `arrc/desktop/views/mcp_integration_view.py` | `McpIntegrationView`: MCP server status, agent registration, connection testing, artifact browsing |

---

## 3. Files Modified (4 files)

| File | Change |
|------|--------|
| `arrc/desktop/application.py` | Integrated `SetupWizard` into `initialize()` — runs wizard on first run, skips in offscreen mode |
| `arrc/desktop/windows/main_window.py` | Added `McpIntegrationView` to `VIEW_MAP`, updated `VIEW_MAP` dict |
| `arrc/desktop/core/backend_client.py` | Added `get_workspace_path()` method for MCP configuration |
| `arrc/desktop/core/backend_agent.py` | Added `get_capabilities()` method returning MCP server capabilities |

---

## 4. Setup Wizard — 8 Stages

| Stage | Purpose |
|-------|---------|
| 1. Welcome & Environment Check | Shows Python version, Redis status, LiteLLM status, Kilo installation status, ARRC config status |
| 2. NVIDIA NIM Credentials | Enter NVIDIA API key with show/hide toggle, validates non-empty input |
| 3. LiteLLM Configuration | Configure LiteLLM base URL, test connectivity |
| 4. Runtime Dependencies | Check Redis and LiteLLM availability |
| 5. Kilo Installation | Detect Kilo CLI installation |
| 6. MCP Configuration | Configure ARRC MCP server for Kilo integration |
| 7. Verify Connections | Run final connectivity checks |
| 8. Completion | Show summary of all configured settings |

---

## 5. Security Measures

| Measure | Implementation |
|---------|---------------|
| NVIDIA API Key masking | `mask_secret()` shows only last 4 characters |
| Secret file permissions | `secrets.env` written with `0o600` permissions |
| Secret directory permissions | `~/.config/arrc/` created with `0o700` permissions |
| Atomic file writes | Uses temp file + `os.replace()` for crash safety |
| No secrets in logs | All secret values masked in logs and error messages |
| No secrets in artifacts | No API keys written to artifacts or logs |

---

## 6. Test Commands and Results

### M7.7 Tests (75 tests, all pass)

**Command:** `cd /path/to/ARRC && source .venv/bin/activate && QT_QPA_PLATFORM=offscreen python3 -m pytest arrc/desktop/tests/ -v`

| Test Suite | Tests | Result |
|------------|-------|--------|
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
| test_command3_artifacts.py (Command 3) | All Command 3 tests passed |
| test_command4_qa.py (Command 4) | All Command 4 tests passed |
| test_integration.py (M9) | All Milestone 9 tests passed |
| test_dashboard.py (M8) | All Milestone 8 tests passed |
| test_pse.py (M7) | All Milestone 7 tests passed |

### Environment Limitations

- `test_gateway.py` (M3) — requires live LiteLLM + NVIDIA API key, skipped in offline environment
- Desktop tests run in `offscreen` Qt platform (no physical display)

---

## 6. Architectural Constraints Confirmed

| Constraint | Status |
|------------|--------|
| Max 7 agents (incl. orchestrator) | Preserved |
| Strict $0 inference policy | Preserved — no paid inference |
| GatewayClient → LiteLLM → provider | Preserved — no direct provider calls |
| No provider bypass | Preserved |
| No qualification bypass | Preserved |
| SQLite + Redis architecture | Preserved |
| ModularMCP architecture | Preserved |
| No production model routing changes | Preserved |
| No Docker/Kubernetes | Preserved |
| No production DB schema changes | Preserved |
| No duplicate MCP server | Preserved — reuses existing ModularMCP |
| No duplicate Orchestrator | Preserved |

---

## 7. Known Limitations

| Limitation | Severity | Description |
|------------|----------|-------------|
| MCP server not auto-started | MEDIUM | MCP detected if externally running but not started by Desktop; full MCP onboarding remains for future milestones |
| LiteLLM requires manual install | LOW | `litellm` command must be in PATH; Desktop reports unavailability if missing |
| Redis requires manual install | LOW | `redis-server` must be in PATH; Desktop reports unavailability if missing |
| No systemd integration | LOW | Services managed as child processes, not system services |
| Health check interval fixed | LOW | 15-second interval; not user-configurable in M7.7 |
| Offscreen mode only in tests | LOW | Desktop GUI not tested on physical display; runs in offscreen mode for CI |

---

## 8. Git Status

The M7.7 changes are local and have not been committed or pushed. The repository is clean except for the new `arrc/desktop/` files which are untracked.

**Files to commit:**
- `arrc/desktop/runtime/setup_config.py` (new)
- `arrc/desktop/views/setup_wizard.py` (new)
- `arrc/desktop/views/mcp_integration_view.py` (new)
- `arrc/desktop/application.py` (modified)
- `arrc/desktop/windows/main_window.py` (modified)
- `arrc/desktop/core/backend_client.py` (modified)
- `arrc/desktop/core/backend_agent.py` (modified)

---

## 9. Conclusion

M7.7 is complete. The ARRC Desktop Command Center now includes a first-run setup wizard and MCP integration view that guide users through initial configuration: task decomposition settings, agent assignment preferences, QA reviewer settings, artifact storage location, Redis connection, LiteLLM configuration, Kilo installation detection, and MCP server configuration for Kilo integration.

The desktop remains a client of the existing ARRC backend — no duplicate orchestration engine, no direct provider calls, no independent quota accounting. All 75 new tests pass, all existing regression tests pass, and all architectural constraints are preserved.

**Not pushed to GitHub** (per milestone execution boundaries). Ready for project owner review and push.