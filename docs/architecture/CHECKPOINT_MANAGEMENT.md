# ELRS Checkpoint Management

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/elrs/checkpoint.py`

## Purpose

Extended checkpoint manager that creates, validates, and manages execution
checkpoints with integrity validation. Extends the existing M9.4.4
`CheckpointManager` (`task_checkpoints` table) with broader checkpoint types.

## Checkpoint Types

| Type | Description |
|------|-------------|
| workflow | Workflow-level boundary checkpoint |
| task | Individual task execution checkpoint |
| agent_handoff | Checkpoint when work is handed off between agents |
| workspace_integration | Checkpoint after workspace integration |
| verification | Checkpoint after CEFS verification |
| recovery | Checkpoint created during recovery operations |

## Checkpoint Validity Classification

| Classification | Meaning |
|---------------|---------|
| VALID | All checks passed — safe to resume |
| VALID_WITH_LIMITATIONS | Valid but with known limitations |
| STALE | Checkpoint expired (past valid_until) |
| CORRUPTED | Integrity hash mismatch or not found |
| INCOMPLETE | Referenced artifacts or evidence missing |
| UNSAFE_TO_RESUME | Checkpoint marked unsafe — side effects possible |

## Validation Checks

A checkpoint is validated against:

1. **Integrity hash** — SHA-256 of checkpoint content must match stored hash
2. **Validity window** — must not be past `valid_until` timestamp
3. **Recovery eligibility** — must not be UNSAFE or LIMITED without acknowledgement
4. **Artifact references** — referenced artifacts must still exist in `artifacts` table
5. **CEFS evidence references** — referenced evidence must still exist in `cefs_evidence` table

## Checkpoint Fields

| Field | Description |
|-------|-------------|
| checkpoint_id | Unique identifier (ckpt-*) |
| checkpoint_type | One of 6 checkpoint types |
| objective_id | Owning objective |
| workflow_id / workflow_node_id | Workflow context |
| execution_session | Owning execution session |
| task_state | JSON snapshot of task state |
| agent_references | List of agent IDs involved |
| agent_configuration_snapshots | List of config snapshot IDs |
| workspace_references | List of workspace IDs |
| change_set_references | List of change set IDs |
| last_verified_revisions | JSON map of verified code revisions |
| artifact_references | List of artifact IDs |
| cefs_evidence_references | List of CEFS evidence IDs |
| execution_sequence_position | Position in event sequence |
| creation_timestamp | When checkpoint was created |
| schema_version | Checkpoint schema version |
| integrity_hash | SHA-256 of checkpoint content |
| recovery_eligibility | ELIGIBLE, LIMITED, or UNSAFE |
| recovery_limitations | List of limitation descriptions |
| valid_until | Optional expiration timestamp |

## Integration with M9.4.4 CheckpointManager

ELRS extended checkpoints are stored in `elrs_checkpoints` (separate from
`task_checkpoints`). The existing M9.4.4 `CheckpointManager` continues to
manage task-level checkpoints; ELRS manages broader execution-boundary
checkpoints.

## Checkpoint Creation

Checkpoints are created at meaningful execution boundaries — not after every
small action. References to immutable or versioned records are used where
possible rather than snapshotting entire contexts.
