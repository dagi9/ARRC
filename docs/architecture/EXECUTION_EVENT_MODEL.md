# ELRS Execution Event Model

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/elrs/event_model.py`

## Purpose

Canonical execution event model for durable, traceable engineering history.
All important events are traceable to their origin. Event schema versioning
is preserved for compatibility. Large artifacts and model conversations are
referenced, not stored inline.

## Event Categories

| Category | Description |
|----------|-------------|
| intent | Objective received, specification created/revised, acceptance criteria updated |
| workflow | Workflow created/revised, node started/completed, branch selected, blocked, adapted |
| project_intelligence | Project discovered, model updated, decision recorded |
| agent_configuration | Agent configuration resolved, snapshotted |
| agent_lifecycle | Agent spawned, assigned, completed, failed, terminated |
| capability_execution | Capability registered, capability executed |
| collaboration | Session created, message exchanged, finding published, decision proposed/accepted/rejected, ownership assigned/transferred |
| workspace | Workspace created, file ownership acquired, change set created, change recorded, conflict detected, integration performed, rollback performed |
| integration | Integration requested, conflict, merged |
| verification | Plan created, quality gate executed, evidence recorded, failure classified, feedback issued, remediation performed, re-verification completed |
| recovery | Recovery attempted, recovery exhausted |
| execution_history | Session started/completed, checkpoint |
| replay | Replay requested, executed, completed, rejected |
| checkpoint | Checkpoint created, validated, restored |
| provenance | Provenance linked |

## ExecutionEvent Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| event_id | ExecutionEventID | Yes | Unique identifier (evt-*) |
| event_type | str | Yes | Human-readable event type |
| event_version | int | Yes | Schema version (default: 1) |
| timestamp | str | Yes | ISO-8601 UTC |
| source_subsystem | str | Yes | Owning subsystem (ies, awe, cefs, eewis, elrs, etc.) |
| category | str | Yes | Event category (see above) |
| objective_id | ObjectiveID | No | Owning objective |
| workflow_id | WorkflowID | No | Owning workflow |
| workflow_node_id | str | No | Workflow node reference |
| task_id | TaskID | No | Associated task |
| agent_id | AgentID | No | Agent that performed the action |
| agent_configuration_snapshot_id | str | No | Agent config snapshot at time of action |
| session_id | ExecutionSessionID | No | Execution session |
| workspace_id | WorkspaceID | No | Workspace reference |
| change_set_id | ChangeSetID | No | Change set reference |
| verification_run_id | VerificationRunID | No | CEFS verification run |
| parent_event_id | ExecutionEventID | No | Parent event (causal chain) |
| correlation_id | str | No | Cross-subsystem trace identifier |
| causation_id | str | No | Direct causation reference |
| sequence_number | int | No | Sequence within objective |
| payload | dict | No | Structured event data |
| provenance | str | No | How data was established (default: "inferred") |
| artifact_refs | list[str] | No | Secure references to artifacts |

## Causal Chain Fields

Three fields support causal tracing (not all required for every event):

- **parent_event_id**: The event that directly preceded this one in the execution flow
- **causation_id**: The event that caused this one to happen (may differ from parent)
- **correlation_id**: Shared identifier for all events in the same execution flow

Timestamp order alone does not prove causality. These fields must be used
together to build accurate causal chains.

## Schema Versioning

`event_version` field enables migration of event payloads as the schema
evolves. Current version: 1.

## Builder Function

`new_execution_event()` creates an ExecutionEvent with auto-generated
`event_id` and `timestamp`. All fields are optional except `event_type`,
`source_subsystem`, and `category`.

## Integration

Events are written to both:
1. `elrs_execution_events` table (full model with causal fields)
2. `observability_events` table via `EventRecorder` (backward compatibility)

Duplicate event_ids are handled idempotently (INSERT OR IGNORE).
