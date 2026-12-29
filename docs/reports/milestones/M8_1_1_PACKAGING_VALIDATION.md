# ARRC 2.2 — M8.1.1 Packaging Validation & Repository Baseline Correction

**Project:** `/path/to/ARRC`  
**Branch:** `main`  
**Predecessor:** M8.1 — Repository Hardening  
**License:** Apache License 2.0  
**Milestone:** M8.1.1 — Packaging Verification & Repository Baseline Correction  
**Date:** 2026-12-28  
**Execution mode:** Targeted correction and validation  
**Git policy:** Do not stage, commit, push, tag, or publish.

---

## A. Executive summary

M8.1.1 resolved three open questions from M8.1:

1. **Package definition completeness** — `pyproject.toml` was corrected to declare only genuine dependencies (zero hard runtime deps; `yaml`, `desktop`, `dev` as optional extras), a `desktop` extra for PySide6, and correct package-data. A `MANIFEST.in` was added for sdist inclusion of project-root files. Both sdist and wheel built successfully and were validated in an isolated venv.

2. **Desktop packaging** — `arrc.desktop` is fully included in the distributable package (wheel and sdist). PySide6 is correctly classified as an optional `desktop` extra, not a hard dependency. The CLI, MCP server, and backend do not require PySide6.

3. **Change provenance** — All four M8.1-modified files were reviewed. Changes are bug fixes from M7.8 test work (wrong kwarg, enum-vs-string mismatches, `sqlite3.Row.get()` crash, stale schema-version assertions). All are necessary and exercised by tests.

No application architecture was changed. No commits, pushes, or remote modifications were made.

---

## B. Packaging decisions

### pyproject.toml (corrected)

Before M8.1.1, `pyproject.toml` (created in M8.1) had these issues:

| Issue | Before | After |
|-------|--------|-------|
| Hard runtime dependency | `PyYAML >= 6.0, < 7.0` (hard) | Removed from hard deps; optional `yaml` extra |
| Redis dependency | `redis` extra declared | Removed (not imported by ARRC code) |
| LiteLLM dependency | `litellm` extra declared | Removed (external proxy, not a library) |
| Desktop dependency | Missing entirely | `desktop` extra: `PySide6 >= 6.0, < 7.0` |
| Package data | `config/*.yaml` (wrong path — config is at project root, not inside `arrc/`) | `persistence/schema.sql` only (correct path) |
| Version inconsistency | `arrc/__init__.py` said `2.0.0`, package said `2.2.0` | Updated `__version__` to `2.2.0` |

### MANIFEST.in (created)

Includes `LICENSE`, `NOTICE`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `config/*.yaml`, `arrc/persistence/schema.sql`, recursive `docs/*.md`, recursive `tests/*.py`, and grafts `arrc/desktop`.

### Dependency classification (verified from actual source imports)

| Dependency | Classification | Evidence |
|------------|---------------|----------|
| Python | Hard (>=3.10) | `requires-python = ">=3.10"`; dev env uses 3.14.4 |
| PyYAML | Optional (`yaml` extra) | `arrc/core/config.py:15-17` — `import yaml` with `except ImportError: yaml = None` fallback |
| PySide6 | Optional (`desktop` extra) | Used throughout `arrc/desktop/` (windows, views, widgets, runtime, core) but not by `arrc/core/`, `arrc/mcp/`, `arrc/persistence/`, `arrc/dashboard/` |
| redis | Not a dependency | Not imported anywhere in `arrc/`; ARRC uses pure-stdlib `RedisClient` (raw TCP RESP) |
| litellm | Not a dependency | Not imported anywhere in `arrc/`; external proxy, not a Python library |
| fastapi, uvicorn, httpx, python-dotenv | Not dependencies | Not imported anywhere in `arrc/`; listed in README/CI but unused by code |
| pytest | Dev dependency only | `dev` extra |

---

## C. Build results

### Build environment

- Temporary venv: `/tmp/kilo/build-venv` (Python 3.14.4)
- Build tool: `python3 -m build` (setuptools backend)
- Source: `/path/to/ARRC`

### Wheel build

```
Created wheel for arrc: filename=arrc-2.2.0-py3-none-any.whl
Size: 321,259 bytes
SHA256: 899f74121bd8867b1d415614c5eda8d191a04c4b33e1d7d3a66a5063cc4ebde8
Location: /tmp/kilo/dist/arrc-2.2.0-py3-none-any.whl
Status: SUCCESS
```

### Source distribution build

```
Successfully built arrc-2.2.0.tar.gz
Size: 707,207 bytes
Location: /tmp/kilo/dist/arrc-2.2.0.tar.gz
Status: SUCCESS
```

### Distribution contents

**Wheel (`arrc-2.2.0-py3-none-any.whl`) includes:**

| Category | Files |
|----------|-------|
| Package metadata | `METADATA`, `RECORD`, `WHEEL`, `top_level.txt`, `licenses/LICENSE`, `licenses/NOTICE` |
| Core (`arrc/core/`) | 31 modules including orchestrator, task, assignment, QA, recovery, leases, model_registry, config |
| MCP (`arrc/mcp/`) | `modular_server.py`, `pse_server.py`, `stdio_server.py` |
| Persistence (`arrc/persistence/`) | `database.py`, `redis_client.py`, `redis_coordination.py`, `schema.sql` |
| Dashboard (`arrc/dashboard/`) | `server.py` |
| BashExec (`arrc/bash_exec/`) | `executor.py` |
| Desktop (`arrc/desktop/`) | Full tree: `application.py`, `core/`, `runtime/`, `styles/`, `views/`, `widgets/`, `windows/`, `main.py`, tests |
| Package data | `arrc/persistence/schema.sql` |

**Not in wheel (correct):** `config/*.yaml` — these are user-editable templates at project root, not runtime package data. Included in sdist via `MANIFEST.in`.

**Sdist (`arrc-2.2.0.tar.gz`) includes:**

All wheel contents plus: `LICENSE`, `NOTICE`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `MANIFEST.in`, `PKG-INFO`, `config/*.yaml`, `docs/*.md`, `tests/*.py`, full `arrc/desktop/` tree.

---

## D. Isolated installation results

### Installation

```
Command: /tmp/kilo/install-venv/bin/python -m pip install --quiet /tmp/kilo/dist/arrc-2.2.0-py3-none-any.whl
Result: SUCCESS (no hard dependencies to resolve)
```

### Import validation (isolated venv, no extras)

| Import | Result |
|--------|--------|
| `import arrc` | OK (version: 2.2.0) |
| `from arrc.core.orchestrator import Orchestrator` | OK |
| `from arrc.core.task import Task, TaskStatus` | OK |
| `from arrc.core.agent_registry import AgentRegistry` | OK |
| `from arrc.core.assignment import AgentAssigner` | OK |
| `from arrc.core.qa_reviewer import QAReviewer` | OK |
| `from arrc.core.recovery import RecoveryManager` | OK |
| `from arrc.core.task_lease import TaskLeaseManager` | OK |
| `from arrc.core.agent_reassignment import AgentReassigner` | OK |
| `from arrc.core.model_registry import ModelRegistry` | OK |
| `from arrc.core.config import ARRCConfig` | OK |
| `from arrc.persistence.database import Database` | OK |
| `from arrc.mcp.modular_server import ModularMCP` | OK |
| `import arrc.desktop` | OK (package `__init__` has no PySide6 import) |
| `from arrc.desktop.windows.main_window import MainWindow` | FAIL without PySide6 (expected — requires `desktop` extra) |

### Desktop extra

- Declared in metadata: `Provides-Extra: desktop` with `Requires-Dist: PySide6<7.0,>=6.0; extra == "desktop"`
- PySide6 installation could not be completed in this environment (Python 3.14 platform constraint; install timed out)
- Desktop modules that import PySide6 correctly fail without it — this is the intended optional-extra behavior
- A user can install the desktop with: `pip install arrc[desktop]`

---

## E. Change provenance

Four files were modified before M8.1.1 (during M7.8 test work, carried into M8.1 working tree). All changes reviewed:

### 1. `arrc/core/agent_reassignment.py`

| Aspect | Detail |
|--------|--------|
| What changed | `assigner.assign()` called with wrong kwarg `capabilities=` → `required_capabilities=`; `preferred_role` passed `AgentRole` enum → `.value` string; `_validate_tools()` signature changed `role: AgentRole` → `role: str`, accepts `list[str] \| list[dict]`; log string `assignment.role.value` → `assignment.role` |
| Why | `AgentAssigner.assign()` expects `required_capabilities` (not `capabilities`) and `preferred_role` as string (not enum); `assignment.role` is already a string; `sqlite3.Row` has no `.get()` method |
| Introduced by | M7.8 test work (writing tests for agent_reassignment revealed these bugs) |
| Necessary | Yes — without these fixes, `reassign_task()` cannot succeed |
| Exercised by | `tests/test_m78.py` (test_reassignment_selects_replacement, etc.) |

### 2. `arrc/core/model_registry.py`

| Aspect | Detail |
|--------|--------|
| What changed | Added `get_model()` method as alias for `get_by_alias()` |
| Why | `agent_reassignment.py:_validate_model()` calls `self.model_registry.get_model()` which did not exist |
| Introduced by | M7.8 test work |
| Necessary | Yes — `get_by_alias()` exists but `get_model()` was called |
| Exercised by | `tests/test_m78.py` (indirectly, via reassignment tests) |

### 3. `arrc/core/task_lease.py`

| Aspect | Detail |
|--------|--------|
| What changed | `row.get("acquired_at")` → `row["acquired_at"]` (`sqlite3.Row` has no `.get()`); added `acquired_at` to `renew_lease` SELECT column list; added `_lease_counter` to `lease_id` to prevent UNIQUE collisions under concurrency |
| Why | `AttributeError` on `row.get()`; `IndexError` on missing `acquired_at` column; `UNIQUE constraint failed` on `lease_id` when tests ran concurrently |
| Introduced by | M7.8 test work |
| Necessary | Yes — crashes without these fixes |
| Exercised by | `tests/test_m78.py` (test_lease_renewal_extends_expiry, test_lease_acquisition_success, etc.) |

### 4. `tests/test_m65.py`

| Aspect | Detail |
|--------|--------|
| What changed | Schema version assertions 16 → 17 (3 locations); added `task_leases` to expected table list |
| Why | The `task_leases` migration (M6.8/M7.8) moved `user_version` to 17; test was asserting the old version |
| Introduced by | M7.8 work (migration 16→17 already in codebase) |
| Necessary | Yes — test was failing against actual schema |
| Exercised by | `tests/test_m65.py` (test_fresh_database_initialization, test_v6_to_v7_migration, test_migration_idempotency) |

### 5. `arrc/__init__.py` (M8.1.1 change)

| Aspect | Detail |
|--------|--------|
| What changed | `__version__ = "2.0.0"` → `"2.2.0"`; docstring "ARRC 2.0" → "ARRC 2.2" |
| Why | Package metadata version is 2.2.0; code attribute was inconsistent |
| Introduced by | M8.1.1 |
| Necessary | Yes — version consistency between package metadata and code |
| Exercised by | `import arrc; arrc.__version__` returns "2.2.0" |

---

## F. Desktop distribution status

**Status: Included but dependent on optional `desktop` extra**

| Aspect | Detail |
|--------|--------|
| Included in wheel | Yes — full `arrc/desktop/` tree |
| Included in sdist | Yes — full `arrc/desktop/` tree |
| PySide6 required for import | No — `arrc.desktop.__init__` has no PySide6 import; individual GUI modules require it |
| Installable as desktop | `pip install arrc[desktop]` |
| Platform | Linux only (PySide6 availability on Python 3.14 not validated in this env) |

The Desktop is **not** a hard dependency. Users who only need CLI/MCP/backend install `arrc` without extras. Users who want the Desktop GUI install `arrc[desktop]`.

---

## G. Remaining limitations

| Limitation | Detail |
|------------|--------|
| PySide6 install not validated | Timed out in this environment (Python 3.14). Desktop extra declared correctly but install + import of PySide6-dependent modules not tested |
| `config/*.yaml` not installed as package data | Config files are at project root (user-editable templates). Included in sdist via MANIFEST.in but not installed into site-packages as package data. Users copy from source tree or use `config/env.example` pattern |
| No console scripts | `scripts/start_arrc.sh` and `scripts/stop_arrc.sh` are shell scripts, not Python entry points. No `[project.scripts]` declared |
| Python 3.14 only | Build/test performed on Python 3.14.4. Package declares `>=3.10` but not tested on 3.10–3.13 |
| Linux only | Classifier says `POSIX :: Linux`. No Windows/macOS testing or claims |

---

## H. Test results

### Packaging / import validation (isolated venv)

| Test | Command | Result | Exit code |
|------|---------|--------|-----------|
| Wheel build | `python3 -m build --wheel` | SUCCESS | 0 |
| SDist build | `python3 -m build --sdist` | SUCCESS | 0 |
| Install wheel | `pip install arrc-2.2.0-py3-none-any.whl` | SUCCESS | 0 |
| Import `arrc` (version) | `import arrc; arrc.__version__` | "2.2.0" | 0 |
| Import core modules | 13 imports from `arrc.core.*` | All OK | 0 |
| Import MCP modules | `from arrc.mcp.modular_server import ModularMCP` | OK | 0 |
| Import persistence | `from arrc.persistence.database import Database` | OK | 0 |
| Import desktop package | `import arrc.desktop` | OK | 0 |
| Import desktop GUI (no PySide6) | `from arrc.desktop.windows.main_window import MainWindow` | Expected fail (extra required) | 1 |

### Regression tests (all pass, no modifications)

| Suite | Milestone | Result | Exit code |
|-------|-----------|--------|-----------|
| `tests/test_core.py` | M1 | All passed | 0 |
| `tests/test_m2.py` | M2 | All passed | 0 |
| `tests/test_m3.py` | M3 | All passed | 0 |
| `tests/test_m4.py` | M4 | All passed | 0 |
| `tests/test_m5.py` | M5 | All passed | 0 |
| `tests/test_m6.py` | M6 | All passed | 0 |
| `tests/test_m65.py` | M6.5 | All passed | 0 |
| `tests/test_m66_r2.py` | M6.6-R2 | All passed | 0 |
| `tests/test_m67.py` | M6.7 | All passed | 0 |
| `tests/test_m68.py` | M6.8 | All passed | 0 |
| `tests/test_m78.py` | M7.8 | All 31 tests passed | 0 |
| `tests/test_modular_mcp.py` | M6 | All passed | 0 |
| `tests/test_bash_exec.py` | M5 | All passed | 0 |
| `tests/test_command1_agent_runtime.py` | — | All passed | 0 |
| `tests/test_command3_artifacts.py` | — | All passed | 0 |
| `tests/test_command4_qa.py` | — | All passed | 0 |
| `tests/test_integration.py` | M9 | All passed | 0 |
| `tests/test_dashboard.py` | M8 | All passed | 0 |
| `tests/test_pse.py` | M7 | All passed | 0 |

### Tests not executed (require external services)

| Suite | Required | Reason |
|-------|----------|--------|
| `tests/test_redis.py` | Redis server | External service not started |
| `tests/test_gateway.py` | LiteLLM + model config | External service not running |
| `tests/test_command8_e2e.py` | NVIDIA API key | Credential not configured |
| `tests/test_stdio_mcp.py` | Running MCP server | External process required |

---

## I. Files created

| File | Purpose |
|------|---------|
| `pyproject.toml` | Created in M8.1, corrected in M8.1.1 — package definition with accurate deps and extras |
| `MANIFEST.in` | Created in M8.1.1 — sdist file inclusion manifest |

---

## J. Files modified

| File | Change | Milestone |
|------|--------|-----------|
| `arrc/__init__.py` | `__version__` 2.0.0 → 2.2.0; docstring ARRC 2.0 → 2.2 | M8.1.1 |
| `arrc/core/agent_reassignment.py` | Bug fixes: kwarg name, enum→string, role type, log string | M7.8 (carried into M8.1) |
| `arrc/core/model_registry.py` | Added `get_model()` alias method | M7.8 (carried into M8.1) |
| `arrc/core/task_lease.py` | Fix `row.get()` crash, missing column, lease_id uniqueness | M7.8 (carried into M8.1) |
| `tests/test_m65.py` | Schema version 16 → 17; add `task_leases` table | M7.8 (carried into M8.1) |
| `SECURITY.md` | Replace non-existent email with security advisory guidance | M8.1 |

---

## K. Final Git status

```
On branch main
Your branch is up-to-date with 'origin/main.'

Changes not staged for commit:
  modified:   SECURITY.md
  modified:   arrc/__init__.py
  modified:   arrc/core/agent_reassignment.py
  modified:   arrc/core/model_registry.py
  modified:   arrc/core/task_lease.py
  modified:   tests/test_m65.py

Untracked files:
  arrc/desktop/
  docs/reports/ARRC_2_2_M7_3_POST_PUBLICATION_REPORT.md
  docs/reports/ARRC_2_2_M7_4_DESKTOP_COMMAND_CENTER_REPORT.md
  docs/reports/ARRC_2_2_M7_5_DESKTOP_OPERATIONAL_MODULES.md
  docs/reports/ARRC_2_2_M7_6_1_RUNTIME_SUPERVISOR_CORRECTIONS_REPORT.md
  docs/reports/ARRC_2_2_M7_6_RUNTIME_SUPERVISOR_REPORT.md
  docs/reports/ARRC_2_2_M7_7_DESKTOP_OPERATIONAL_MODULES.md
  docs/reports/ARRC_2_2_M8_MCP_RUNTIME_LIFECYCLE.md
  fix.py
  pyproject.toml
  MANIFEST.in
  tests/test_m78.py
```

**Nothing staged. Nothing committed. Nothing pushed.** All work remains in the working tree.

---

## L. M8.1.1 acceptance assessment

| Criterion | Status |
|-----------|--------|
| pyproject.toml complete and installable | ✅ (wheel + sdist build, install, imports all verified) |
| Desktop represented in packaging | ✅ (full tree in wheel+sdist; `desktop` extra for PySide6) |
| Test and modification history accurately documented | ✅ (change provenance for all 4 pre-existing files + M8.1.1 changes) |
| No hard runtime dependencies | ✅ (zero `Requires-Dist` outside extras) |
| PySide6 is optional extra | ✅ (`desktop` extra; core/MCP/backend don't require it) |
| Package data correct | ✅ (`persistence.schema.sql` included; `config/*.yaml` in sdist via MANIFEST.in) |
| Version consistent | ✅ (package metadata 2.2.0 = `arrc.__version__` 2.2.0) |
| License metadata valid | ✅ (Apache-2.0, LICENSE + NOTICE in dist-info) |
| Isolated venv installation validated | ✅ (all core/MCP imports OK) |
| Regression tests pass | ✅ (19 suites, all pass) |
| No architecture changes | ✅ |
| No commit/push | ✅ |

**M8.1.1 is complete.** Packaging claims match the actual distributable artifacts. The repository can proceed to M8.2 with a verified, installable package definition.
