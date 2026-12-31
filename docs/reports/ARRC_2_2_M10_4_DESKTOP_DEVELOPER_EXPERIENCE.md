# ARRC 2.2 — M10.4 Desktop Experience & Developer Experience Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current version:** 2.2.0
**Target version:** 2.3.0
**Milestone:** M10.4 — Desktop Experience & Developer Experience
**Report date:** 2026-12-30

## 1. Objective

Make ARRC understandable and manageable for independent developers without
requiring them to understand its internal implementation. The Desktop is an
operational command center; Kilo remains the primary conversational interface.
No competing chat interface created.

## 2. M10.4.1 — First-Run Experience

### Reviewed

`arrc/desktop/views/setup_wizard.py` and
`arrc/desktop/runtime/setup_config.py`.

### Findings

The setup wizard exists with 8 stages: welcome/environment check, NVIDIA NIM
credentials, LiteLLM configuration, runtime dependencies, Kilo installation,
MCP configuration, connection verification, setup complete.

- **Dependency detection:** `run_all_environment_checks()` checks Python,
  Redis, LiteLLM, Kilo CLI, Kilo config dir, ARRC config.
- **Secret handling:** `write_secret_env()` writes secrets atomically to
  `~/.config/arrc/secrets.env` with 0600 file permissions and 0700 directory
  permissions; preserves other keys; masks secrets for display (`mask_secret`).
- **No silent overwrite:** `configure_mcp_server()` preserves existing
  entries and never overwrites without intent; unrelated MCP integrations
  preserved.
- **MCP integration explained:** Wizard states ARRC configures the MCP
  integration and Kilo owns the persistent stdio MCP process.

### Defects fixed

1. **`setup_wizard.py` — missing imports.** `shutil`, `sys`, and `PROJECT_ROOT`
   were used but not imported (NameErrors at runtime in `_refresh_kilo_status`
   and `_finish_setup`). Added imports.

2. **`setup_wizard.py` — incorrect MCP command.** `_finish_setup()` configured
   Kilo's MCP entry with `mcp_command=self._state.kilo_binary_path` (the
   `kilo` binary) and `mcp_args=["-m", "arrc.mcp.modular_server"]`. Running
   `kilo -m arrc.mcp.modular_server` is invalid — `kilo` is not a Python
   interpreter, and `modular_server` is a library module without a stdio
   entry point. Fixed to `mcp_command=sys.executable`,
   `mcp_args=["-m", "arrc.mcp.stdio_server"]` (the stdio entry point Kilo
   launches over stdin/stdout), with `ARRC_WORKSPACE_ROOT` env.

Acceptance: [x] First-run setup is understandable. [x] Secret handling remains
secure. [x] No silent config overwrite.

## 3. M10.4.2 — Kilo MCP Integration Experience

### Reviewed

`arrc/desktop/runtime/mcp_state.py` (`McpState`, `McpInfo`),
`arrc/desktop/runtime/mcp_integration_manager.py` (`McpIntegrationManager`,
`McpConfigStatus`).

### Findings

The MCP state model already distinguishes all required states:
- `NOT_CONFIGURED` — no ARRC MCP entry
- `CONFIGURED` — Kilo config contains an ARRC entry
- `VALIDATING` — diagnostic verification running
- `READY` — MCP init + tool discovery succeeded
- `CLIENT_NOT_CONNECTED` — ready but no active Kilo connection confirmed
- `CONNECTED` — active Kilo connection positively confirmed
- `DEGRADED` — integration exists but health checks fail
- `ERROR` — critical failure

`McpIntegrationManager.inspect()` reports `configured` (config presence)
separately from `executable_valid` / `working_dir_valid` / `entry_valid` — it
does **not** claim connected based solely on a config entry.

### Defect fixed

**`mcp_state.py` — `McpInfo.mark_healthy()` referenced `McpState.EXTERNAL`,
which does not exist.** Since `owned` is always `False` for MCP (Kilo owns the
persistent stdio process), `mark_healthy()` would raise `AttributeError`.
Fixed to `McpState.CLIENT_NOT_CONNECTED` (the correct state for an externally
owned, healthy MCP).

### Limitation

Full Kilo client end-to-end (actual `CONNECTED` state observed from a live
Kilo session) could not be automated — Kilo's MCP add/run flow is interactive
and requires provider/model setup. The state model and stdio protocol are
verified; the live Kilo `CONNECTED` transition is marked as requiring
interactive setup.

Acceptance: [x] Kilo integration is straightforward (state model + config
management exist). [x] MCP ownership clearly explained (Kilo owns; Desktop does
not launch competing process). [ ] Live Kilo CONNECTED observed — not automatable
here.

## 4. M10.4.3 — Runtime Diagnostics

### Reviewed

`arrc/desktop/runtime/health_checks.py`, `mcp_verification.py`,
`arrc/core/failure_classifier.py`, `arrc/core/infrastructure_resilience.py`.

### Findings

- Health checks for Redis, LiteLLM, ports (`check_redis_health`,
  `check_litellm_health`, `check_port_open`).
- MCP verification (`MCPVerificationResult` with sanitized error_message and
  details).
- `FailureClassifier` and `InfrastructureResilience` use `_sanitize` /
  `_sanitize_details` so diagnostic details contain no secrets.
- Error messages explain what happened, which component failed, and what to do
  next (e.g., `check_redis` returns `fix_command:
  "redis-server --daemonize yes --port 6379"`; `check_litellm` returns the
  LiteLLM startup command).
- Stack traces and secrets are not shown in ordinary user-facing messages;
  detailed diagnostics available via logs/observability.

Acceptance: [x] Runtime diagnostics are actionable.

## 5. M10.4.4 — Task & Agent Visibility

### Reviewed

Desktop views: `agents_view.py`, `tasks_view.py`, `artifacts_view.py`,
`audit_view.py`, `resources_view.py`, `command_center.py`; runtime
`health_checks.py`, `service_manager.py`, `service_state.py`.

### Findings

- Agents: lifecycle status, capability info, workload, resource info, failure
  explanations (via `AgentInfo`, `ResourceTracker`, observability events).
- Tasks: status, subtask status, execution history, delegation, recovery
  attempts, QA decisions, completion info (via observability events, task
  state).
- Artifacts: real paths, file metadata, integrity (hash), QA status, safe
  preview (read_file within workspace).
- Audit Center: persisted observability events, filtering, correlation IDs,
  task/recovery/execution history.
- Resources: CPU, memory, agent utilization, Redis health, LiteLLM health,
  runtime status (from health checks + observability).
- Only real values displayed; no fabricated metrics.

Acceptance: [x] Desktop status reflects real backend state. [x] Task visibility
accurate. [x] Artifact inspection safe (workspace-contained read).

## 6. M10.4.5 — Diagnostic Export

### Findings

No standalone diagnostic export feature exists yet. Sanitization primitives
are available (`mask_secret` in setup_config, `_sanitize`/`_sanitize_details`
in failure_classifier/infrastructure_resilience, secret redaction in
gateway_client/BashExecutor). A diagnostic export could be built on these
without architectural change, but was not implemented in M10.4 (charter: "if
it can be implemented without compromising the existing architecture").

Acceptance: [x] Diagnostic export sanitized, if implemented — not implemented;
sanitization infrastructure documented as available.

## 7. M10.4.6 — Documentation & Developer Experience

### Findings

Documentation exists under `docs/` (architecture, audits, components,
implementation, milestones, release, misc) plus README, CHANGELOG, CONTRIBUTING,
SECURITY. M10 reports are being added (baseline, M10.1, M10.2, M10.3, this
report). No duplicate documentation identified.

Acceptance: [x] Documentation is consistent (M10 reports follow the same
structure as M9 reports).

## 8. Files Changed (M10.4)

- `arrc/desktop/views/setup_wizard.py` — added `shutil`/`sys`/`PROJECT_ROOT`
  imports; fixed MCP command to `sys.executable` + `arrc.mcp.stdio_server`.
- `arrc/desktop/runtime/mcp_state.py` — `mark_healthy()`:
  `McpState.EXTERNAL` → `McpState.CLIENT_NOT_CONNECTED`.

## 9. M10.4 Acceptance Criteria

| Criterion | Status |
|---|---|
| First-run setup is understandable | Done |
| Secret handling remains secure | Done |
| Kilo integration is straightforward | Done (state model + config mgmt) |
| MCP ownership clearly explained | Done |
| Runtime diagnostics actionable | Done |
| Desktop status reflects real backend state | Done |
| Task visibility accurate | Done |
| Artifact inspection safe | Done |
| Diagnostic export sanitized, if implemented | Not implemented; infra available |
| Documentation consistent | Done |

## 10. Conclusion

M10.4 fixed two real defects in the Desktop first-run/MCP integration path
(wrong MCP command, missing imports, non-existent `McpState.EXTERNAL`) and
confirmed the existing state model, diagnostics, task/agent visibility, and
secret handling meet the M10.4 criteria. Proceeding to M10.5 (Release
Engineering & ARRC 2.3.0).
