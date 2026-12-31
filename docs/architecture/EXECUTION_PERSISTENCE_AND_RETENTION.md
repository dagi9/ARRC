# ELRS Persistence & Retention

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/elrs/store.py`

## Purpose

Durable SQLite persistence for all ELRS state. Reuses the existing ARRC
database — no second database is created.

## Schema Version

ELRS migrations start at v22 (right after DB v21) and end at v31. CEFS
migrations start at v59, so ELRS occupies v22-31.

## Tables

| Table | Version | Purpose |
|-------|---------|---------|
| elrs_execution_events | 22 | Full execution event model |
| elrs_execution_sessions | 23 | Execution session tracking |
| elrs_event_relationships | 24 | Parent/causation/correlation links |
| elrs_checkpoints | 25 | Extended checkpoints (6 types) |
| elrs_checkpoint_artifacts | 26 | Checkpoint artifact references |
| elrs_replay_requests | 27 | Replay requests with safety/auth state |
| elrs_replay_operations | 28 | Individual replay operation records |
| elrs_replay_safety | 29 | Safety assessments per operation |
| elrs_provenance | 30 | Provenance relationships |
| elrs_execution_branches | 31 | Replay-created execution branches |

## Indexes

Indexes on objective_id, workflow_id, task_id, agent_id, session_id,
correlation_id, parent_event_id, causation_id, sequence_number, timestamp,
event_type, checkpoint_type, recovery_eligibility, replay_mode, final_status,
classification, and other commonly-queried fields.

## Persistence Guarantees

- **Additive only**: No existing tables modified or dropped
- **Transactional**: Uses `executescript` within migration transactions
- **Idempotent**: INSERT OR IGNORE for event dedup; INSERT OR REPLACE for updates
- **Schema versioning**: PRAGMA user_version tracked per migration
- **Foreign keys**: Enabled (PRAGMA foreign_keys=ON)

## Retention Policy

- Checkpoints are preserved until explicitly deleted after successful completion/resumption
- Execution events are never automatically purged
- No retention policy deletes records needed for active execution, auditability, or recovery
- Retention does not destroy active recovery dependencies

## Resource Constraints

- Optimized for Intel Celeron N4120, ~8 GB RAM, eMMC storage
- SQLite indexing for common queries
- Timeline pagination (LIMIT/OFFSET)
- Bounded metadata (no unbounded payloads)
- No large artifacts stored directly in ledger — references only
