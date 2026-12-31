# Changelog

All notable changes to ARRC are documented in this file.

## [2.3.0] — ARRC 2.3 Production Maturity & Product Readiness (M10)

### Added

- M10.1: E2E validation hardening — strict recovery-outcome assertions,
  duplicate side-effect prevention, isolated temp workspaces/databases,
  new E2E-2b (recovery exhausted → terminal FAILED) scenario
- M10.3: Real performance baselines (scripts/m10_3_baseline.py): config load,
  SQLite migrate, agent spawn, orchestrator init, task creation, RSS, CPU
- M10.4: Desktop first-run MCP configuration fix — MCP server launched via
  `sys.executable -m arrc.mcp.stdio_server` (not the Kilo binary); added
  missing `shutil`/`sys`/`PROJECT_ROOT` imports; fixed `McpState.EXTERNAL`
  → `McpState.CLIENT_NOT_CONNECTED` in `McpInfo.mark_healthy()`
- M10.5: Version bump 2.2.0 → 2.3.0 across pyproject.toml and arrc/__init__.py

### Changed

- Orchestrator `execute_objective()` recovery loop no longer re-runs tasks
  that have reached a terminal state (prevents `failed -> failed` transition
  crash during bounded recovery)
- Orchestrator imports `delegation_event` from observability (fixes
  `NameError` in delegation path)

### Fixed

- `test_orchestrator_delegates` (`delegation_event` missing import)
- `_execute_subtask_with_recovery` terminal-state crash
- Setup wizard MCP configuration (wrong command / missing imports)
- Desktop MCP state (`McpState.EXTERNAL` did not exist)

## [2.2.0]

### Added

- M6.7: Agent Execution Intelligence — task decomposition, capability-aware agent assignment, dependency-aware concurrent execution, artifact persistence, QA review with bounded retries, consolidated result assembly
- M6.8: Swarm Reliability & Operational Resilience — worker health monitoring, task leases with bounded validity, failure detection and recovery, safe agent reassignment, resource governance extensions, gateway/provider resilience, Redis degraded-mode handling, execution timeouts and cancellation, concurrency and data integrity, observability via system_events and audit_logs
- Database migration 16 → 17: `task_leases` table, agent health columns (`health_status`, `last_heartbeat_ts`, `failure_count`)

### Changed

- Orchestrator `execute_objective()` now executes independent subtasks concurrently in dependency-respecting waves
- TaskStatus expanded with READY and BLOCKED states
- QAReviewer adds `REVISION_REQUIRED` decision mapped to `NEEDS_REVISION`
- AgentRuntime accepts `tool_timeout_seconds` and wraps tool invocation in `asyncio.wait_for`
- GatewayClient records gateway failure events to `system_events` when retries are exhausted
- ResourceGovernor adds `release_provider_request_safe()` (never releases quota if provider request was dispatched)
- RedisCoordination adds `degraded_mode` property and `record_degraded_mode()`

## [2.1.0] — Previous release

See `docs/reports/ARRC_2_1_FINAL_REPORT_00.md` and milestone reports under
`docs/reports/` for earlier release history.

## Versioning

ARRC uses semantic versioning. The strict $0 inference policy and seven-agent
maximum are project principles preserved across all versions.
