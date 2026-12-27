# Changelog

All notable changes to ARRC 2.2 are documented in this file.

## [2.2.0] — Unreleased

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
