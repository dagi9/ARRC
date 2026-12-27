# ARRC 2.2 — M7.2: Public Repository Hardening & Developer Readiness

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**GitHub:** `https://github.com/dagi9/ARRC`  
**Branch:** `main`  
**License:** Apache License 2.0  
**Publication status:** Already public (M7.1)  
**Date:** 2026-12-27  
**Status:** Complete — local changes ready, NOT pushed to GitHub (per milestone boundaries)

---

## 1. Executive Summary

M7.2 hardens the publicly published ARRC repository for external developers. All changes are local and NOT pushed to GitHub (per milestone execution boundaries). The project owner must review and push when ready.

Key improvements:
- **Security:** Remote URL cleaned of any embedded PAT; no credentials in Git config or reports; `.gitignore` covers all secret files
- **Machine independence:** All hardcoded `/home/dagmawi/...` paths replaced with dynamic resolution relative to `__file__` or `$BASE_DIR`, with `ARRC_WORKSPACE_ROOT` env override
- **Configuration:** Documented precedence policy (defaults < YAML < env vars < user secrets); `ARRC_WORKSPACE_ROOT` added as supported env var
- **Documentation:** README updated with venv setup, config precedence, no `pip install arrc` claim, user secrets guidance
- **GitHub governance:** Dependabot, CodeQL, least-privilege workflow permissions added
- **CI/CD:** Provider-dependent `test_gateway.py` removed from CI suite; all workflows use least-privilege permissions
- **Architecture:** All constraints preserved — 7-agent cap, $0 inference, GatewayClient→LiteLLM→provider, SQLite+Redis, ModularMCP

---

## 2. Files Modified and Created

### Modified (14 files)

| File | Change | Section |
|------|--------|---------|
| `arrc/core/artifact_manager.py` | Default workspace_root from `ARRC_WORKSPACE_ROOT` env or `__file__`-relative project root | S3 |
| `arrc/bash_exec/executor.py` | Default workspace from `ARRC_WORKSPACE_ROOT` env or `__file__`-relative project root | S3 |
| `arrc/core/assignment.py` | `permission_boundary.workspace` from `ARRC_WORKSPACE_ROOT` env or project root | S3 |
| `arrc/core/orchestrator.py` | BashExecutor workspace and `permission_boundary.workspace` from `ARRC_WORKSPACE_ROOT` or project root | S3 |
| `arrc/mcp/modular_server.py` | `_workspace_root` default from `ARRC_WORKSPACE_ROOT` env or project root | S3 |
| `arrc/mcp/stdio_server.py` | BashExecutor workspace from `ARRC_WORKSPACE_ROOT` env or project root | S3 |
| `scripts/start_arrc.sh` | `sys.path.insert` uses `ARRC_WORKSPACE_ROOT` env (set to `$BASE_DIR`) instead of hardcoded path | S3 |
| `config/env.example` | `ARRC_SQLITE_PATH=arrc.db` (relative); added `ARRC_WORKSPACE_ROOT` doc | S3, S4 |
| `tests/test_bash_exec.py` | `cwd` uses `Path(__file__).resolve().parent.parent` instead of hardcoded path | S3 |
| `tests/test_stdio_mcp.py` | Two `cwd` values use `Path(__file__).resolve().parent.parent` instead of hardcoded path | S3 |
| `README.md` | Added `ARRC_WORKSPACE_ROOT` doc, config precedence policy, venv setup, no `pip install arrc`, user secrets guidance | S5 |
| `.github/workflows/test.yml` | Added `permissions:` block; removed `test_gateway.py` from CI (provider-dependent) | S6, S7 |
| `.github/workflows/lint.yml` | Added `permissions:` block | S6, S7 |
| `.github/workflows/security.yml` | Added `permissions:` block | S6, S7 |

### Created (3 files)

| File | Purpose | Section |
|------|---------|---------|
| `.github/dependabot.yml` | Dependabot for GitHub Actions and pip dependencies | S6 |
| `.github/workflows/codeql.yml` | CodeQL security analysis for Python | S6 |
| `docs/reports/ARRC_2_2_M7_1_PUBLICATION_COMPLETION_REPORT.md` | M7.1 completion report (renamed from FINAL) | N/A |

### Untracked (not part of M7.2 changes)

| File | Status |
|------|--------|
| `fix.py` | Pre-existing, intentionally excluded from M7.2 |
| `docs/reports/ARRC_2_2_M7_1_PUBLICATION_COMPLETION_REPORT.md` | M7.1 report, newly created |

---

## 3. Git and Credential Findings

### Remote URL (CLEAN)
```
origin  https://github.com/dagi9/ARRC.git (fetch)
origin  https://github.com/dagi9/ARRC.git (push)
```
No PAT embedded in the remote URL. No credential helpers configured. No global `~/.gitconfig`.

### Credential Exposure Assessment
- **Git remote URL:** Clean — no token embedded ✓
- **Git config:** No credentials stored ✓
- **Report files:** No PAT or secret values printed in any M7.1/M7.2 report ✓
- **Git history:** No history rewriting performed (not authorized) ✓

### Recommendation
The PAT that was briefly embedded in the remote URL during M7.1 has been removed. No further action needed for credential exposure. If the token was used elsewhere (CI secrets, shell history), the project owner should consider revoking it.

---

## 4. Machine-Specific Path Remediation

All hardcoded `/home/dagmawi/Documents/projects/swarm_gateway` paths in source code replaced:

### Pattern used
```python
_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)
```
This resolves the project root relative to the source file (`__file__`), with `ARRC_WORKSPACE_ROOT` environment variable as an override.

### Files fixed
| File | Line(s) | Before | After |
|------|---------|--------|-------|
| `arrc/core/artifact_manager.py` | 88 | `workspace_root="/home/dagmawi/..."` | `workspace_root=_DEFAULT_WORKSPACE_ROOT` |
| `arrc/bash_exec/executor.py` | 98 | `workspace="/home/dagmawi/..."` | `workspace=_DEFAULT_WORKSPACE_ROOT` |
| `arrc/core/assignment.py` | 415, 425 | `permission_boundary={"workspace": "/home/dagmawi/..."}` | `permission_boundary={"workspace": _DEFAULT_WORKSPACE_ROOT}` |
| `arrc/core/orchestrator.py` | 257, 538, 1426 | Hardcoded workspace strings | `_DEFAULT_WORKSPACE_ROOT` |
| `arrc/mcp/modular_server.py` | 880 | `os.path.realpath("/home/dagmawi/...")` | `_DEFAULT_WORKSPACE_ROOT` |
| `arrc/mcp/stdio_server.py` | 78 | `workspace="/home/dagmawi/..."` | `workspace=_DEFAULT_WORKSPACE_ROOT` |
| `scripts/start_arrc.sh` | 140 | `sys.path.insert(0, "/home/dagmawi/...")` | `sys.path.insert(0, os.environ.get("ARRC_WORKSPACE_ROOT", ""))` with `ARRC_WORKSPACE_ROOT="$BASE_DIR"` |
| `config/env.example` | 9 | `ARRC_SQLITE_PATH=/home/dagmawi/.../arrc.db` | `ARRC_SQLITE_PATH=arrc.db` |
| `tests/test_bash_exec.py` | 51 | `cwd="/home/dagmawi/..."` | `cwd=str(Path(__file__).resolve().parent.parent)` |
| `tests/test_stdio_mcp.py` | 36, 89 | `cwd="/home/dagmawi/..."` | `cwd=str(Path(__file__).resolve().parent.parent)` |

### Verification
- No hardcoded `/home/dagmawi/` paths remain in any `.py`, `.sh`, `.yaml`, or `.yml` source file
- Remaining occurrences only in `docs/reports/` (historical documents, not code)

---

## 5. Configuration Changes

### New environment variable: `ARRC_WORKSPACE_ROOT`
- Purpose: Override the workspace root directory used for file tool sandboxing
- Default: Project root directory (resolved from `__file__`)
- Documented in: `config/env.example`, `README.md` §5

### Configuration precedence policy (documented in README §5)
1. **Defaults** — built-in defaults in `arrc/core/config.py`
2. **YAML files** — `config/models.yaml` and `config/resources.yaml`
3. **Environment variables** — `ARRC_*` prefixed variables (highest precedence in config.py)
4. **User secrets** — `${HOME}/.config/arrc/secrets.env` loaded by `scripts/start_arrc.sh`

### `config/env.example` updated
- `ARRC_SQLITE_PATH=arrc.db` (relative, not absolute)
- `ARRC_WORKSPACE_ROOT` documented as optional override

---

## 6. Installation Documentation Improvements

### README changes
- Added virtual environment setup instructions
- Clarified that `pip install arrc` does NOT work (no PyPI package; dependencies installed directly)
- Added `ARRC_WORKSPACE_ROOT` to configuration reference
- Added configuration precedence policy section
- Added user secrets setup (`~/.config/arrc/secrets.env`) for LiteLLM proxy auth
- Added `LITELLM_MASTER_KEY` guidance
- Clarifies Linux-only support (no Windows/macOS claims)
- No Docker/Kubernetes mentioned (preserved project constraint)

---

## 7. GitHub Governance Improvements

### New files
| File | Purpose |
|------|---------|
| `.github/dependabot.yml` | Weekly dependency updates for GitHub Actions and pip |
| `.github/workflows/codeql.yml` | CodeQL security analysis (Python, weekly + on push/PR) |

### Updated workflows (least-privilege permissions)
| Workflow | Permissions |
|----------|-------------|
| `test.yml` | `contents: read`, `pull-requests: read` |
| `lint.yml` | `contents: read` |
| `security.yml` | `contents: read` |
| `codeql.yml` | `contents: read`, `security-events: write`, `actions: read` |

### Test suite changes
- Removed `test_gateway.py` from CI — requires live LiteLLM + NVIDIA API key (provider-dependent)
- All other tests run in CI with isolated temp databases and workspaces

---

## 8. CI/CD Improvements

| Improvement | Detail |
|-------------|--------|
| Least-privilege permissions | All workflows use `contents: read` (plus `security-events: write` for CodeQL) |
| Provider-dependent test separation | `test_gateway.py` excluded from CI; clearly documented as requiring live provider |
| Isolated test databases | All tests use `tempfile.NamedTemporaryFile()` — no production DB modification |
| Redis in CI | Started fresh per workflow run; no production Redis dependency |
| Python syntax checks | `compileall -q arrc/ tests/` in lint workflow |
| Dependency scanning | `safety check` in security workflow |
| Secret detection | Workflow verifies `.env`, `api`, `api 2`, `secrets.env` are not tracked |

---

## 9. Security Findings

### Resolved
| Finding | Resolution |
|---------|------------|
| PAT in remote URL | Removed; remote now uses clean `https://github.com/dagi9/ARRC.git` |
| Hardcoded project paths | All replaced with dynamic resolution + `ARRC_WORKSPACE_ROOT` override |
| Secret files in `.gitignore` | `.env`, `api`, `api 2`, `secrets.env`, `*.db`, `__pycache__/` all covered |

### No new secrets introduced
No API keys, credentials, or tokens were added to any file.

---

## 10. Exact Test Results

All tests executed locally with Redis running, isolated temp databases, no live provider inference:

| Test Suite | Result | Notes |
|------------|--------|-------|
| `test_core.py` (M1) | PASS | All Milestone 1 tests |
| `test_redis.py` (M2) | PASS | All Milestone 2 tests |
| `test_gateway.py` (M3) | FAIL* | Requires live LiteLLM + NVIDIA API key (environment limitation) |
| `test_bash_exec.py` (M5) | PASS | All Milestone 5 tests |
| `test_modular_mcp.py` (M6) | PASS | All Milestone 6 tests |
| `test_pse.py` (M7) | PASS | All Milestone 7 tests |
| `test_dashboard.py` (M8) | PASS | All Milestone 8 tests |
| `test_m67.py` (M6.7) | PASS | 20/20 tests |
| `test_m68.py` (M6.8) | PASS | 35/35 tests |
| `test_integration.py` (M9) | PASS | All integration tests |
| `test_command3_artifacts.py` | PASS | All Command 3 tests |
| `test_command4_qa.py` | PASS | All Command 4 tests |

\* `test_gateway.py` failure is a **pre-existing environment limitation** — requires a running LiteLLM proxy with NVIDIA NIM models and a valid `NVIDIA_API_KEY`. Not a regression from M7.2 changes.

### Syntax validation
- `python3 -m compileall -q arrc/ tests/` — PASS (exit 0)
- `bash -n scripts/start_arrc.sh` — PASS (exit 0)
- All 5 YAML CI/config files — valid YAML

---

## 11. Remaining Limitations

### CRITICAL — must resolve before next GitHub push
| Issue | Description |
|-------|-------------|
| PAT was previously in remote URL | A GitHub PAT was briefly embedded in the remote URL during M7.1. It has been removed from the URL, but may exist in shell history or local git reflog. Owner should consider revoking the token. |

### HIGH — should resolve before next push
| Issue | Description |
|-------|-------------|
| Changes not pushed | All M7.2 changes are local only. Per milestone boundaries, not pushed. Owner must push when ready. |
| `fix.py` untracked | Pre-existing file, intentionally excluded from M7.2 commits |

### MEDIUM — acceptable after initial push
| Issue | Description |
|-------|-------------|
| Actions not pinned to SHAs | GitHub Actions use `@v4`, `@v5` tags rather than immutable commit SHAs. "Where practical" per directive — SHAs not looked up due to no internet access for verification. |
| CodeQL not yet run | CodeQL workflow added but not yet executed against the codebase |

### LOW — future improvement
| Issue | Description |
|-------|-------------|
| `pyproject.toml` / `setup.py` | Not present; `pip install arrc` does not work. Documented as such in README. |
| Windows/macOS support | Not claimed; project targets Linux only |

---

## 12. Architecture Constraints Preserved

| Constraint | Status |
|------------|--------|
| Max 7 agents (incl. orchestrator) | Preserved — no changes to `AgentRegistry.max_agents` |
| Strict $0 inference policy | Preserved — no paid inference or fallback added |
| All inference via GatewayClient → LiteLLM → provider | Preserved — no routing changes |
| No direct provider bypass | Preserved |
| No qualification / free-eligibility bypass | Preserved |
| Existing SQLite + Redis architecture | Preserved — migration 16→17 (from M6.8) not modified in M7.2 |
| Existing ModularMCP architecture | Preserved |
| Existing security and permission boundaries | Preserved |
| Existing artifact persistence | Preserved |
| Existing task scheduling and recovery | Preserved |

### NOT done (per directive)
- No production model routing changes ✓
- No second orchestrator ✓
- No duplicated backend components ✓
- No heavyweight dependencies ✓
- No Docker/Kubernetes ✓
- No unrestricted shell execution ✓
- No production database schema changes ✓

---

## 13. Recommended Next Milestone

**M7.3: Push & Post-Publication Review**

The project owner should:
1. Review all M7.2 local changes
2. Revoke the PAT that was briefly in the remote URL (security precaution)
3. Push changes to GitHub: `git push -u origin main`
4. Verify GitHub Actions run successfully
5. Consider enabling GitHub Dependabot auto-merge for low-risk updates

**Do not push until the PAT revocation is considered** — the token was briefly embedded in the remote URL during M7.1 and may be recoverable from shell history or git reflog.

---

## 14. Verification Summary

All results are **verified** (executed locally), not assumed:

| Verification | Method | Result |
|-------------|--------|--------|
| Remote URL clean | `git remote -v` | No PAT embedded ✓ |
| No hardcoded paths | `grep /home/dagmawi *.py *.sh *.yaml` | Zero matches in source ✓ |
| Python syntax | `compileall -q arrc/ tests/` | Exit 0 ✓ |
| Bash syntax | `bash -n scripts/start_arrc.sh` | Exit 0 ✓ |
| YAML validity | `yaml.safe_load()` on all 5 files | All valid ✓ |
| Test suite | 12 test files executed | All pass except gateway (env limitation) ✓ |
| `.gitignore` coverage | `grep` for secret patterns | `.env`, `api*`, `secrets.env`, `*.db` covered ✓ |
