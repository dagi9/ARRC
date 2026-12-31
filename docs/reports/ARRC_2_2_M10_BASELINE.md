# ARRC 2.2 — M10 Baseline Report

**Project:** swarm_gateway (ARRC)
**Path:** /home/dagmawi/Documents/projects/swarm_gateway
**Branch:** main (up-to-date with origin/main)
**Current version:** 2.2.0
**Target version:** 2.3.0
**License:** Apache License 2.0
**Phase:** M10 — Production Maturity & Product Readiness
**Baseline date:** 2026-12-30

## Purpose

Record the state of the repository before M10 work begins, so that M10
milestones can be measured against a concrete starting point. This report
covers Git state, version metadata, existing modifications, untracked files,
known defects, test failures, runtime environment, and outstanding M9
limitations. It is the reference against which M10.1–M10.5 acceptance
criteria are evaluated.

---

## 1. Git state

- Branch: `main`, up-to-date with `origin/main`.
- Remote: `https://github.com/dagi9/ARRC.git` (configured, not yet created on GitHub).
- Last commit: `b68687c docs(reports): reorganize reports folder by category`.
- Commit history: `c72688f` (initial) → `be193ca` → `ed9ddf2` → `2c16333` (chore: prepare ARRC 2.2.0) → `aae4036` → `10d73f7` → `b68687c`.
- Working tree is NOT clean: 19 modified files and numerous untracked files (M9 implementation in progress).

### Modified files (tracked, unstaged)

1. `arrc/core/agent_runtime.py`
2. `arrc/core/assignment.py`
3. `arrc/core/orchestrator.py`
4. `arrc/core/permissions.py`
5. `arrc/core/qa_reviewer.py`
6. `arrc/core/recovery.py`
7. `arrc/core/task_decomposer.py`
8. `arrc/desktop/core/backend_adapter.py`
9. `arrc/desktop/core/backend_client.py`
10. `arrc/desktop/core/signals.py`
11. `arrc/desktop/views/command_center.py`
12. `arrc/desktop/views/resources_view.py`
13. `arrc/desktop/views/tasks_view.py`
14. `arrc/desktop/windows/main_window.py`
15. `arrc/mcp/modular_server.py`
16. `arrc/persistence/database.py`

Plus `.venv`, `arrc.db`, `build/`, `dist/`, `arrc.egg-info/`, `.pytest_cache/` (ignored/local state).

### Untracked files (new M9 modules, tests, reports)

- `arrc/core/acceptance_criteria_validator.py`
- `arrc/core/artifact_verifier.py`
- `arrc/core/checkpoint_manager.py`
- `arrc/core/delegation_strategy.py`
- `arrc/core/failure_classifier.py`
- `arrc/core/infrastructure_resilience.py`
- `arrc/core/metrics.py`
- `arrc/core/observability.py`
- `arrc/core/qa_engine.py`
- `arrc/core/reassignment_manager.py`
- `arrc/core/recovery_policy.py`
- `arrc/core/task_assessment.py`
- `arrc/core/test_verification_engine.py`
- `docs/reports/ARRC_2_2_M9_1_REAL_WORLD_VALIDATION.md`
- `docs/reports/ARRC_2_2_M9_2_AGENT_OBSERVABILITY.md`
- `docs/reports/ARRC_2_2_M9_3_INTELLIGENT_ORCHESTRATION.md`
- `docs/reports/ARRC_2_2_M9_4_EXECUTION_RELIABILITY.md`
- `docs/reports/ARRC_2_2_M9_5_QA_INTELLIGENCE.md`
- `docs/reports/ARRC_2_2_M9_6_END_TO_END_VALIDATION.md`
- `tests/test_m93.py`, `tests/test_m94.py`, `tests/test_m95.py`, `tests/test_m96_e2e.py`, `tests/test_observability.py`

**Policy:** All existing work is preserved. No files are discarded or overwritten. Unrelated changes remain as-is.

---

## 2. Version and release metadata

| File | Current value | Target (2.3.0) |
|---|---|---|
| `pyproject.toml` `[project] version` | `2.2.0` | `2.3.0` |
| `arrc/__init__.py` `__version__` | `2.2.0` | `2.3.0` |
| `CHANGELOG.md` | last entry 2.2.0 | add 2.3.0 entry |
| `README.md` | references 2.2.0 | update references |
| `pyproject.toml` `Development Status` | `4 - Beta` | evaluate for release |

`pyproject.toml` dependencies: `PyYAML>=6.0,<7.0`. Optional: `desktop` (PySide6), `dev` (pytest).

Package data: `arrc/config/*.yaml`, `arrc/persistence/schema.sql`.

---

## 3. Test baseline

Tests were executed with `python -m pytest tests/<file>.py -q -o asyncio_mode=auto`
(the repo has no `asyncio_mode=auto` pytest configuration; `@pytest.mark.asyncio`
tests fail without it — recorded as a test-infrastructure gap in section 5).

Redis is running (`redis-cli ping` → PONG). Python 3.14 in `.venv`.

### Passing suites

| Test file | Result |
|---|---|
| test_redis | 9 passed |
| test_bash_exec | 12 passed |
| test_modular_mcp | 10 passed |
| test_pse | 7 passed |
| test_dashboard | 3 passed |
| test_m93 | 18 passed |
| test_m94 | 34 passed |
| test_m95 | 22 passed |
| test_m96_e2e | 2 passed (E2E-1, E2E-2) |
| test_observability | 34 passed |
| test_command1_agent_runtime | 8 passed |
| test_command3_artifacts | 10 passed |
| test_command4_qa | 7 passed |
| test_m3 | 30 passed |
| test_m4 | 35 passed |
| test_m5 | 41 passed |
| test_m6 | 48 passed |
| test_m66_r2 | 63 passed |
| test_m78 | 27 passed |
| test_stdio_mcp | 6 passed |

### Failing suites (pre-existing defects, recorded as baseline)

| Test file | Failures | Notes |
|---|---|---|
| test_core | 1 failed | `test_orchestrator_delegates`: `NameError: name 'delegation_event' is not defined` at `arrc/core/orchestrator.py:669` — `delegation_event` is used but not imported from `arrc.core.observability`. |
| test_m67 | 2 failed | |
| test_m68 | 31 failed, 8 passed | Lease/task_lease failures (`acquire_lease` returns None, "task not found"), plus a Fatal Python segmentation fault during the suite. Real defects in task lease/recovery paths. |
| test_integration | 2 failed | Async-related failures. |
| test_gateway | 2 failed | |
| test_command8_e2e | 1 failed | |
| test_m2 | 1 failed | |
| test_m65 | 3 failed | |

### Baseline observation

The M9-era suites (m93, m94, m95, m96_e2e, observability, m3–m6, m66_r2, m78) largely pass, indicating the M9 implementation is functionally sound where exercised. The regressions concentrate in `test_m68` (task lease/recovery), `test_core` (missing import), `test_integration`, `test_gateway`, `test_m2`, and `test_m65`. These are pre-existing defects in the current working tree and must be considered during M10; M10 must not introduce new failures and should, where practical, address operational defects.

---

## 4. Known defects (baseline)

1. **Missing import in `arrc/core/orchestrator.py`**: `delegation_event` is referenced at line 669 but is not in the import block (lines 61–69). Causes `test_orchestrator_delegates` to fail with `NameError`.
2. **`arrc/core/task_lease.py` / `test_m68.py`**: `TaskLeaseManager.acquire_lease` returns `None` with "Lease denied: task not found"; suite ends in a segmentation fault. Indicates instability in lease/recovery paths.
3. **Test infrastructure gap**: No `asyncio_mode=auto` in pytest config; `@pytest.mark.asyncio` tests cannot run without `-o asyncio_mode=auto`.
4. **`.env`** contains a placeholder `NVIDIA_API_KEY=your-nvidia-api-key-here` (gitignored, not a committed secret, but present on disk).

---

## 5. Runtime environment

- OS: Linux (Linux Mint target), x86_64.
- Python: 3.14 (`.venv`).
- Redis: installed and running on `localhost:6379`.
- PySide6 6.12.1 installed (desktop optional dependency).
- pytest 9.2.0, pytest-asyncio 1.5.0, pytest-qt 4.5.0.
- `arrc.db` (749 KB) present at project root (SQLite, schema version 21).
- LiteLLM proxy not confirmed running (no live NIM endpoint available; inference tested via deterministic mock router in M9.6 E2E).

---

## 6. Configuration and catalog

- `arrc/config/models.yaml`: model capability catalog (3 NIM models), role preferences, task-category preferences, complexity preferences, fallback chains, context budgets. `nim` api_key is `${NVIDIA_API_KEY}` (unexpanded placeholder); `litellm` api_key is `${ARRC_LITELLM_API_KEY}`.
- `arrc/config/litellm_models.yaml`: LiteLLM proxy model list mapping ARRC aliases to `nvidia_nim/...` via NVIDIA NIM, `api_key: os.environ/NVIDIA_NIM_API_KEY`.
- `arrc/config/resources.yaml`: max_agents 7, max_model_requests 7, max_mcp_executions 5, adaptive concurrency, heartbeat/lease settings.
- `arrc/core/config.py`: `load_config()` loads YAML then env overrides (`ARRC_` prefix). Validates config. `config_to_dict()` redacts secrets.
- **M10.1.5 open question:** `config/models.yaml` loading path and project-root configuration workflow — to be investigated in M10.1.5.

---

## 7. Architecture summary (preserved by M10)

- **Orchestrator** (`arrc/core/orchestrator.py`): single authority. `execute_objective()` → assess → decompose → plan → delegate → execute with bounded QA-driven retries → artifacts → finalize.
- **Agent cap:** maximum 7 agents including Orchestrator (max 6 workers). `ResourceConfig.max_agents = 7`.
- **Agents:** roles remain authoritative; duplicate worker roles permitted; no custom roles, no marketplace.
- **MCP:** `arrc/mcp/modular_server.py` (ModularMCP), `stdio_server.py`, `pse_server.py`. Kilo owns its persistent stdio MCP process; ARRC must not launch a competing persistent MCP process.
- **Inference:** `GatewayClient` → LiteLLM (`http://localhost:4000`) → NVIDIA NIM. No direct NIM calls. `$0` inference policy preserved.
- **Persistence:** SQLite (`arrc.db`, schema version 21) for task state, checkpoints, QA, observability. Redis for coordination.
- **M9 preserved:** M9.2 observability/metrics, M9.3 intelligent decomposition/delegation, M9.4 bounded recovery/checkpoints, M9.5 QA/artifact verification, M9.6 E2E validation.

---

## 8. Outstanding M9 limitations (carried into M10)

From saved memory (`corrections.md`):
- `arrc/core/orchestrator.py _get_role_tools()` still returns `[]` (tool selection gap).
- `arrc/core/agent_runtime.py` does not have artifact creation wired.
- `arrc/core/qa_reviewer.py` still has keyword fallback.
- `arrc/mcp/modular_server.py` incomplete.
- `set_executor()` never called in `start()` (per M1 corrections).
- `arrc/core/orchestrator.py` `Orchestrator.__init__` now accepts `model_router` directly (M9.6 fix).

These are recorded as outstanding limitations; M10.1 addresses operational gaps without an architectural rewrite.

---

## 9. Baseline test command (established)

Run all tests in `tests/test_*.py` using the repository's established Python test execution method:
`python -m pytest tests/test_*.py -q -o asyncio_mode=auto` (from repo root, with Redis running).

This is the command referenced by the M10.1 acceptance criteria and the M10.5 final regression.

---

## 10. Baseline conclusion

ARRC 2.2.0 is functionally operational for the core M9 workflows (decomposition, delegation, execution, QA, artifacts, observability all pass in their dedicated suites). The M10 baseline reveals pre-existing operational defects (missing import, lease/recovery instability, test async config gap) and several failing suites that M10 must evaluate and, where they represent operational defects, remediate without architectural change. M10.1 begins with E2E validation hardening and the Kilo→MCP→Orchestrator workflow.
