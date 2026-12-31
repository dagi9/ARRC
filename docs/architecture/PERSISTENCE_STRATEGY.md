# Persistence Strategy — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## Database Architecture

ARRC uses a single SQLite database as the durable source of truth. No second
database is created. Redis is used only for ephemeral coordination.

## Schema Versioning

The database uses `PRAGMA user_version` for schema version tracking:

| Version | Subsystem | Tables |
|---------|-----------|--------|
| v1-21 | Base ARRC | tasks, agents, artifacts, audit_logs, observability_events, etc. |
| v22-31 | ELRS (NG5 Prompt 2) | elrs_execution_events, elrs_execution_sessions, elrs_event_relationships, elrs_checkpoints, elrs_checkpoint_artifacts, elrs_replay_requests, elrs_replay_operations, elrs_replay_safety, elrs_provenance, elrs_execution_branches |
| v32-51 | Reserved | Future subsystem migrations |
| v52-58 | EWIS (NG4) | ewise_workspaces, ewise_workspace_ownership, ewise_change_sets, ewise_conflicts, ewise_integration_plans, ewise_rollbacks, ewise_events |
| v59-67 | CEFS (NG5 Prompt 1) | cefs_verification_plans, cefs_quality_gate_results, cefs_verification_runs, cefs_tool_results, cefs_evidence, cefs_failures, cefs_feedback, cefs_remediation, cefs_events |

## Migration Principles

1. **Additive only** — No existing tables modified or dropped
2. **Transactional** — Each migration applied within a transaction
3. **Tested** — Migrations tested against existing data
4. **Documented** — Each migration recorded in schema version
5. **Reversible where practical** — Rollback paths documented

## Table Categories

### Core ARRC Tables (v1-21)

| Table | Purpose |
|-------|---------|
| tasks | Task lifecycle and state |
| agents | Agent registration and status |
| artifacts | Build artifacts and deliverables |
| audit_logs | Security audit events |
| observability_events | NG1 observability events |
| task_checkpoints | M9.4 task-level checkpoints |
| task_history | Task status transition history |

### ELRS Tables (v22-31)

| Table | Purpose |
|-------|---------|
| elrs_execution_events | Full execution event model |
| elrs_execution_sessions | Execution session tracking |
| elrs_event_relationships | Parent/causation/correlation links |
| elrs_checkpoints | Extended checkpoints (6 types) |
| elrs_checkpoint_artifacts | Checkpoint artifact references |
| elrs_replay_requests | Replay requests with safety/auth state |
| elrs_replay_operations | Individual replay operation records |
| elrs_replay_safety | Safety assessments per operation |
| elrs_provenance | Provenance relationships |
| elrs_execution_branches | Replay-created execution branches |

### EWIS Tables (v52-58)

| Table | Purpose |
|-------|---------|
| ewise_workspaces | Workspace records |
| ewise_workspace_ownership | Workspace ownership and leases |
| ewise_change_sets | Change set records |
| ewise_conflicts | Conflict detection records |
| ewise_integration_plans | Integration plan records |
| ewise_rollbacks | Rollback records |
| ewise_events | EWIS lifecycle events |

### CEFS Tables (v59-67)

| Table | Purpose |
|-------|---------|
| cefs_verification_plans | Verification plans |
| cefs_quality_gate_results | Quality gate evaluation results |
| cefs_verification_runs | Verification run records |
| cefs_tool_results | Individual tool execution results |
| cefs_evidence | Verification evidence |
| cefs_failures | Classified failures |
| cefs_feedback | Feedback messages |
| cefs_remediation | Remediation attempts |
| cefs_events | CEFS lifecycle events |

## Index Strategy

Indexes on all commonly-queried fields:

- `elrs_execution_events`: objective_id, workflow_id, task_id, agent_id, session_id, correlation_id, parent_event_id, causation_id, sequence_number, timestamp, event_type
- `elrs_checkpoints`: objective_id, execution_session, checkpoint_type, recovery_eligibility, creation_timestamp
- `elrs_provenance`: objective_id, agent_id, workflow_id, change_set_id, deliverable_id, verification_evidence_id
- `cefs_evidence`: plan_id, gate_id, run_id
- `cefs_failures`: gate_id

## Retention Policy

- **Execution events**: Never automatically purged
- **Checkpoints**: Preserved until explicitly deleted after successful completion/resumption
- **Provenance**: Never deleted; needed for accountability
- **Replay requests**: Preserved for audit trail
- **Retention does not destroy active recovery dependencies**

## Desktop Data Access

Desktop accesses data through BackendClient, not direct SQLite:

1. BackendClient queries SQLite via `get_db()`
2. BackendAdapter transforms raw data for UI
3. BackendSignals deliver results to UI thread
4. Desktop adapters (CEFS, ELRS, PIS, AWE, M-Ma'ed, EWIS) read directly from SQLite for read-only inspection

## Performance Characteristics

- Optimized for Intel Celeron N4120, ~8 GB RAM, eMMC storage
- SQLite WAL mode with NORMAL synchronous
- Indexed queries for common access patterns
- Bounded metadata (2000 char limit via EventRecorder)
- No large artifacts stored directly in ledger — references only
