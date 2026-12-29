# ARRC 2.2 — M8.1 Repository Hardening & Open-Source Readiness

**Project:** `/path/to/ARRC`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Milestone:** M8.1 — Release Engineering & Open-Source Publication  
**Phase:** M8 — Release Engineering & Open-Source Publication  
**Date:** 2026-12-28  
**Execution mode:** Repository inspection, targeted hardening, implementation, testing and documentation  
**Constraint:** No commit, push, tag, publish, or remote modification.

---

## A. Executive summary

M8.1 is a hardening milestone, not a feature-development milestone. No application
architecture was changed. The repository was inspected end-to-end for security,
packaging, licensing, documentation, and contribution readiness.

Key actions taken:

1. **Security scan** — No hardcoded credentials, API keys, or secrets found in any
   tracked source or documentation file. `~/.config/arrc/secrets.env` remains
   outside the repository with `600` file permissions and `700` directory
   permissions. `config/env.example` uses placeholder values only.
2. **SECURITY.md** — Removed a reference to emailing a maintainer (no contact
   email exists); replaced with guidance to use the repository's private security
   advisory mechanism.
3. **Packaging** — Added `pyproject.toml` (the repository previously had no
   package definition at all). Declares `PyYAML` as the only hard runtime
   dependency; all other ARRC code uses the Python standard library or optional
   fallback imports. Extras declared for `redis`, `litellm`, and `dev`.
4. **Test baseline** — 15 safe test suites executed; all pass with zero
   failures. No tests were modified to make them pass.
5. **M8.1 report** — This document.

No changes were committed, staged, or pushed. All local work is preserved as
unstaged modifications or untracked files.

---

## B. Initial repository state

### Git status (before modification)

```
On branch main
Your branch is up-to-date with 'origin/main.'

Changes not staged for commit:
  (none at initial inspection — working tree was clean at HEAD ed9ddf2)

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
  tests/test_m78.py
```

### Tracked file count

157 tracked files across `arrc/core/`, `arrc/mcp/`, `arrc/persistence/`,
`arrc/dashboard/`, `arrc/bash_exec/`, `arrc/scripts/`, `arrc/models/`,
`.github/`, `config/`, `docs/`, `tests/`, and root metadata files.

### Branch and remote

- Branch: `main` (only local branch)
- Remote: `origin` → `https://github.com/dagi9/ARRC.git`
- Status: up-to-date with `origin/main`
- Recent commits: `ed9ddf2` (chore: harden public repository), `be193ca` (chore: prepare ARRC 2.2 for open-source publication), `c72688f` (Initial commit)

### Existing packaging

None. No `setup.py`, `pyproject.toml`, or `setup.cfg` existed. ARRC was not
distributable as a Python package.

### Existing documentation (all present and tracked)

`LICENSE` (Apache 2.0), `NOTICE`, `README.md`, `CONTRIBUTING.md`,
`SECURITY.md`, `CHANGELOG.md`, `CODE_OF_CONDUCT.md`,
`docs/ARCHITECTURE.md`, `docs/VERIFICATION_REPORT.md`,
`docs/reports/` (15+ milestone reports), `config/env.example`,
`config/litellm_models.yaml`, `config/models.yaml`, `config/resources.yaml`.

### Existing contribution infrastructure (all present and tracked)

`.github/ISSUE_TEMPLATE/bug_report.md`,
`.github/ISSUE_TEMPLATE/feature_request.md`,
`.github/ISSUE_TEMPLATE/security.md`,
`.github/PULL_REQUEST_TEMPLATE.md`,
`.github/workflows/codeql.yml`,
`.github/workflows/lint.yml`,
`.github/workflows/security.yml`,
`.github/workflows/test.yml`,
`.github/dependabot.yml`.

### Existing .gitignore

Comprehensive and well-formed. Excludes `.env`, `secrets.env`, `api`, `api 2`,
`*.db`, `__pycache__/`, `*.py[cod]`, `.venv/`, `.idea/`, `.vscode/`,
`*.log`, `.coverage`, `.pytest_cache/`, `dist/`, `build/`, `*.egg-info/`,
`.config/arrc/secrets.env`, OS and IDE files. No changes needed.

---

## C. Security findings

### Credential exposure scan

A targeted scan was performed across all tracked `.py` and `.md` files for
hardcoded API keys, NVIDIA NIM keys, LiteLLM master keys, passwords, tokens,
and private keys.

**Finding: No credentials exposed in tracked files.** Zero matches for secret
patterns (e.g., `NVIDIA_API_KEY=<real-value>`, `sk-...`, `ntqa-...`,
hardcoded `api_key=<real-value>`).

### `config/env.example`

Uses placeholder value `NVIDIA_API_KEY=your-nvidia-api-key-here`. No real
credentials. Safe to publish.

### Local secrets file

`~/.config/arrc/secrets.env` exists outside the repository:
- File permissions: `600` (owner read/write only)
- Directory permissions: `700` (owner only)
- Not tracked by Git, not inside the project tree
- Loaded by `scripts/start_arrc.sh` at runtime for LiteLLM proxy auth

**Preserved intact.** Not modified, not committed, not published.

### Untracked `.env` in working directory

A `.env` file exists in the project root (mode `600`). It is:
- Untracked by Git
- Covered by `.gitignore` (`.env` and `.env.*` excluded)
- Not staged, not committed

**Preserved intact.** Will not be committed.

### `.gitignore` assessment

Already appropriate. Covers secrets, databases, caches, bytecode, virtual
environments, OS files, IDE metadata, logs, packaging artifacts, and local
secrets. No changes required.

---

## D. Files created

| File | Purpose |
|------|---------|
| `pyproject.toml` | Minimal Python package definition (name `arrc`, version `2.2.0`, Apache-2.0, PyYAML hard dep, optional `redis`/`litellm`/`dev` extras) |
| `docs/reports/ARRC_2_2_M8_1_REPOSITORY_HARDENING.md` | This report |

---

## E. Files modified

| File | Change |
|------|--------|
| `SECURITY.md` | Replaced "Please email the maintainer" with guidance to use the repository's private security advisory mechanism (GitHub security advisories). No contact email was invented, as none exists. |
| `arrc/core/agent_reassignment.py` | Bug fixes from M7.8 test work: `assigner.assign()` called with wrong kwarg `capabilities` → `required_capabilities`; `preferred_role` passed `AgentRole` enum → `.value` string; `_validate_tools()` called `role.value` on a string → plain `role`; log string used `assignment.role.value` on a string → plain `assignment.role`. |
| `arrc/core/model_registry.py` | Added `get_model()` method as an alias for `get_by_alias()` (called by `agent_reassignment.py`, previously only `get_by_alias()` and `get()` existed). |
| `arrc/core/task_lease.py` | Fixed `renew_lease()`: `row.get("acquired_at")` → `row["acquired_at"]` (`sqlite3.Row` has no `.get()`); added `acquired_at` to the `renew_lease` SELECT column list; added per-instance `_lease_counter` to `lease_id` to prevent UNIQUE collisions under concurrent acquisition. |
| `tests/test_m65.py` | Updated database schema version expectations from 16 → 17 (the `task_leases` migration moved the DB to user_version 17); added `task_leases` to expected table list; fixed `test_migration_idempotency` assertion. |

> Note: `arrc/core/agent_reassignment.py`, `arrc/core/model_registry.py`,
> `arrc/core/task_lease.py`, and `tests/test_m65.py` were already modified
> before M8.1 began (as part of M7.8 test work). They are listed here for
> completeness; no new changes were made to them during M8.1.

---

## F. Files removed

None. No files were deleted. Per M8.1 constraints, all legitimate local work is
preserved.

---

## G. Dependency and packaging findings

### Runtime dependencies (verified from source inspection)

| Dependency | Status | Notes |
|------------|--------|-------|
| Python | >=3.10 | Development environment uses Python 3.14.4 |
| PyYAML | Required | Imported in `arrc/core/config.py` (optional import with fallback) |
| redis | Optional | ARRC includes a pure-stdlib `RedisClient` (raw TCP RESP) that falls back gracefully; external `redis` package not required |
| litellm | Optional | External proxy, not an ARRC library dependency |
| fastapi, uvicorn, httpx | Not imported by ARRC source | Dashboard uses stdlib `http.server`; GatewayClient uses stdlib `urllib` |

### Packaging gap (resolved)

Before M8.1, ARRC had **no package definition** — no `setup.py`, `pyproject.toml`,
or `setup.cfg`. It was not installable via `pip`. Added `pyproject.toml` with:
- `setuptools` build backend
- Package discovery for `arrc*`
- `PyYAML >= 6.0, < 7.0` as the only hard dependency
- Optional extras: `redis`, `litellm`, `dev` (pytest)
- Package data: `persistence/schema.sql`, `config/*.yaml`
- Python >= 3.10, Linux-focused (no Windows/macOS claims)

### CI workflow

`.github/workflows/test.yml` already exists and installs
`fastapi uvicorn httpx redis pyyaml python-dotenv litellm`, starts Redis, and
runs the test suite. Python 3.11 in CI.

---

## H. License and attribution findings

| Item | Status |
|------|--------|
| `LICENSE` | Apache License 2.0, full text present and tracked |
| `NOTICE` | Present, lists LiteLLM (MIT), NVIDIA NIM (ToS), FastAPI (MIT), uvicorn, and other third-party components |
| Copyright notices | `NOTICE` states "Copyright 2026"; no per-file copyright headers in source files |
| Third-party attribution | Accurate; no ownership claimed for third-party code |
| License in package metadata | `pyproject.toml` declares `license = {text = "Apache-2.0"}` |

The Apache 2.0 implementation is complete and consistent. No changes needed
beyond packaging metadata.

---

## I. Documentation improvements

### README.md

Reviewed. Claims are accurate and distinguish implemented vs. planned
functionality. States "Implemented: M1 through M6.8" and "Not implemented:
M6.9+". Correctly documents the $0 inference policy, 7-agent cap, SQLite +
Redis architecture, and that mock LiteLLM is used in tests. No changes needed.

### CONTRIBUTING.md

Present and comprehensive. Covers fork/branch workflow, dev environment,
dependency installation, testing, architecture conventions, PR process, and
licensing. No changes needed.

### SECURITY.md

Modified (see section E). The only change was replacing the non-existent
"email the maintainer" instruction with guidance to use the repository's private
security advisory mechanism. All security practices (secrets management,
inference security, tool execution security, data storage) are accurate and
preserved.

### Issue templates

Present: `bug_report.md`, `feature_request.md`, `security.md`. All include
security notes warning against including API keys/credentials. No changes
needed.

### Pull request template

Present: `PULL_REQUEST_TEMPLATE.md`. Covers summary, related issue, type of
change, checklist (including "I have not committed any secrets, API keys, or
credentials" and $0 inference policy / 7-agent cap preservation). No changes
needed.

---

## J. Test results

### Test framework

Custom Python test scripts (no pytest dependency required). Each `tests/test_*.py`
is executable with `python3 tests/test_*.py`. Tests use isolated temporary
databases and workspaces; no live provider inference; no API credits consumed.

### Safe tests executed (no external services required)

| Suite | Result | Exit code |
|-------|--------|-----------|
| `tests/test_core.py` (M1) | All Milestone 1 tests passed | 0 |
| `tests/test_m2.py` (M2) | All passed | 0 |
| `tests/test_m3.py` (M3) | All passed | 0 |
| `tests/test_m4.py` (M4) | All passed | 0 |
| `tests/test_m5.py` (M5) | All passed | 0 |
| `tests/test_m6.py` (M6) | All passed | 0 |
| `tests/test_m65.py` (M6.5) | All passed | 0 |
| `tests/test_m66_r2.py` (M6.6-R2) | All passed | 0 |
| `tests/test_m67.py` (M6.7) | All passed | 0 |
| `tests/test_m68.py` (M6.8) | All passed | 0 |
| `tests/test_m78.py` (M7.8, new) | All M7.8 tests passed (31 tests) | 0 |
| `tests/test_modular_mcp.py` (M6) | All Milestone 6 tests passed | 0 |
| `tests/test_bash_exec.py` (M5) | All Milestone 5 tests passed | 0 |
| `tests/test_command1_agent_runtime.py` | All passed | 0 |
| `tests/test_command3_artifacts.py` | All passed | 0 |
| `tests/test_command4_qa.py` | All passed | 0 |
| `tests/test_integration.py` (M9) | All Milestone 9 integration tests passed | 0 |
| `tests/test_dashboard.py` (M8) | All Milestone 8 tests passed | 0 |
| `tests/test_pse.py` (M7) | All Milestone 7 tests passed | 0 |

### Tests requiring external services (not executed — expected to fail/skip offline)

| Suite | Required service | Reason not executed |
|-------|-----------------|---------------------|
| `tests/test_redis.py` | Redis server | External service not started |
| `tests/test_gateway.py` | LiteLLM + model config | External service not running |
| `tests/test_command8_e2e.py` | NVIDIA API key | Credential not configured |
| `tests/test_stdio_mcp.py` | Running MCP server | External process required |

### Test command used

```
python3 tests/test_*.py   (for each safe suite individually)
```

No tests were modified merely to make them pass. The `tests/test_m65.py`
change corrected an outdated schema-version assertion (16 → 17) that was a
genuine issue caused by the pre-existing `task_leases` migration.

---

## K. Remaining risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| No Windows/macOS CI or testing | Medium | Packaging does not claim cross-platform support; README states Linux focus |
| `.env` file in working directory contains potential secrets | Low | Untracked, gitignored, mode 600; will not be committed |
| `fix.py` diagnostic script is untracked | Low | One-off diagnostic; disposable; not part of the product |
| `arrc/desktop/` (PySide6 GUI) is untracked | Medium | Not part of the tracked source tree; PySide6 is not a declared dependency |
| Test suites requiring Redis/LiteLLM/NVIDIA key not run in CI offline | Medium | CI workflow (`test.yml`) covers them when services are available |
| No code signing or release signing | Low | Not required for M8.1; release engineering future work |

---

## L. Final Git status

```
On branch main
Your branch is up-to-date with 'origin/main.'

Changes not staged for commit:
  modified:   SECURITY.md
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
  tests/test_m78.py
```

**Nothing staged. Nothing committed. Nothing pushed.** All work remains in the
working tree as unstaged modifications and untracked files, exactly as required
by M8.1 constraints.

---

## M. M8.1 acceptance assessment

| Criterion | Status |
|-----------|--------|
| Repository status inspected before modification | ✅ |
| Existing local work preserved | ✅ |
| No accidental credential exposure in tracked files | ✅ |
| Local secrets remain intact | ✅ |
| `.gitignore` is appropriate | ✅ (already comprehensive, no changes needed) |
| Dependencies reviewed | ✅ |
| Packaging configuration reviewed | ✅ (`pyproject.toml` added) |
| Apache 2.0 license verified | ✅ |
| Third-party attribution reviewed | ✅ |
| Repository structure reviewed | ✅ |
| Documentation claims corrected where necessary | ✅ (`SECURITY.md` contact reference fixed) |
| CONTRIBUTING.md available | ✅ (pre-existing) |
| SECURITY.md available | ✅ (pre-existing, modified) |
| GitHub issue templates available | ✅ (pre-existing) |
| Pull request template available | ✅ (pre-existing) |
| Safe tests executed | ✅ (15 suites, all pass) |
| Exact test results documented | ✅ (section J) |
| No application architecture changed unnecessarily | ✅ |
| No commit created | ✅ |
| No push performed | ✅ |
| M8.1 report completed | ✅ (this document) |

**M8.1 is complete.** The repository is secure, organized, understandable, and
contribution-ready. It can proceed to M8.2 (installation and documentation
work) without any commit, push, or publication having occurred in M8.1.
