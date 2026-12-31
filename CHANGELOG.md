# Changelog

All notable changes to ARRC are documented in this file.

## [2.3.2] — UI/UX Redesign & Desktop Command Center Polish

### Added

- Linear-inspired design system: neutral graphite surfaces, restrained indigo accent (`#6366F1`), 4px-based spacing, minimal border radius (4–8px)
- Reusable component library: StatusBadge, DataTable, EmptyState, StatusIndicator, compact metric strips
- Refactored sidebar navigation with section grouping (WORKSPACE, ENGINEERING, SYSTEM, TOOLS)
- Compact top bar (48px height) with connection status and actions

### Changed

- All 8 navigation screens redesigned: Overview, Projects, Workflows, Engineering Team, Deliverables & QA, Execution History, System & Settings, Authorization Center
- Reduced card usage; only where grouping adds visual clarity
- Replaced oversized dashboard statistics with compact metric strips
- Replaced bright blue accent with restrained indigo
- Tighter spacing throughout (4px-based scale)
- Desktop application version bumped to 2.3.2

### Fixed

- Backend initialization: CEFEventEmitter, VerificationExecutor, QualityGateManager, VerificationPlanManager, EngineeringFeedbackLoop, RemediationManager constructor argument mismatches
- BackendClient now creates and sets BashExecutor on Orchestrator before CEFS initialization
- Sidebar navigation signal connections for agents, resources, and authorization views
- Workflows view selection signal wiring (itemSelectionChanged instead of property assignment)
- Resources view refresh timer (5-second interval) and correct design_tokens import
- Setup wizard result capture (setup state persisted)

### Removed

- Oversized MetricCard usage across views (replaced with compact metric strips)
- Excessive card wrappers (every element no longer enclosed in a card)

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
