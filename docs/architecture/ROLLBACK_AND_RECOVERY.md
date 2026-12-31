# Rollback and Recovery

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**File:** `arrc/ewis/rollback.py`

## Overview

Implements safe rollback of EWIS-managed integration operations based on
actual recorded integration operations. Never implements a dangerous
generic "restore any project file" operation.

## RollbackStatus

| State | Description |
|---|---|
| PENDING | Rollback record created |
| ELIGIBLE | Safe to rollback |
| INELIGIBLE | Subsequent work prevents safe rollback |
| IN_PROGRESS | Rollback executing |
| COMPLETED | Rollback successful |
| FAILED | Rollback failed |
| BLOCKED | Rollback blocked by conflicts |

Terminal states: COMPLETED, FAILED, BLOCKED.

## RollbackRecord Fields

| Field | Type | Description |
|---|---|---|
| rollback_id | str | Unique rollback ID |
| session_id | SessionID | Owning session |
| integration_plan_id | str | Associated integration plan |
| original_revision | str | Project revision before integration |
| applied_change_sets | list[ChangeSetID] | Change sets that were integrated |
| integration_target | str | Integration target path |
| backup_reference | str | Backup reference (nullable) |
| resulting_revision | str | Resulting revision (nullable) |
| rollback_eligible | bool | Whether rollback is safe |
| status | RollbackStatus | Current state |
| rollback_history | list[dict] | Rollback action history |
| created_at | str | Creation timestamp |
| completed_at | str | Completion timestamp (nullable) |
| error_details | str | Error message (nullable) |
| notes | str | Additional notes (nullable) |

## Rollback Eligibility

Rollback is **ineligible** when:
1. The target revision has changed since integration (would lose subsequent work)
2. Subsequent modifications exist that depend on the integrated changes

When ineligible, rollback is blocked and a conflict/escalation record is
produced.

## Rollback Behavior

1. Verify the target is still compatible with the recorded operation
2. Detect later modifications
3. Refuse unsafe rollback where subsequent work would be overwritten
4. Preserve the original change sets
5. Record rollback provenance
6. Restore the previous state when safe
7. Verify the resulting project state

Rollback should be idempotent where practical.

## RollbackManager Methods

| Method | Description |
|---|---|
| create_rollback_record() | Create a rollback record |
| get_rollback() | Get a rollback record by ID |
| list_rollbacks() | List all rollback records |
| check_eligibility() | Check if rollback is still eligible |
| start_rollback() | Start a rollback operation |
| complete_rollback() | Complete a rollback |
| fail_rollback() | Mark rollback as failed |
| block_rollback() | Block rollback (unsafe) |
| get_eligible_rollbacks() | Get rollbacks eligible for execution |

## Design Principles

- Based on actual recorded integration operations (not generic restore)
- Never silently discard original workspaces or patches
- Preserve original change sets
- Record rollback provenance
- Idempotent where practical
- When safe rollback is impossible, produce clear conflict and escalation record

---
