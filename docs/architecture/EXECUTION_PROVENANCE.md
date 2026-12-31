# ELRS Execution Provenance

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/elrs/provenance.py`

## Purpose

Connects every meaningful engineering contribution to its origin. Enables
traceability from deliverables back to requirements, agents, tools, changes,
decisions, and verification evidence.

## Provenance Record Fields

| Field | Description |
|-------|-------------|
| provenance_id | Unique identifier |
| objective_id | Owning objective |
| specification_id | IES specification reference |
| workflow_id / workflow_node_id | AWE workflow context |
| agent_id | Agent that performed the action |
| agent_configuration_snapshot_id | Config snapshot at time of action |
| model_reference | Model alias used |
| capability_id / tool_id | ACTIS capability and tool |
| tool_invocation_id | Specific tool invocation |
| input_refs / output_refs | Input and output references |
| workspace_id / change_set_id | EWIS workspace and change set |
| file_modifications | List of modified files |
| decision_id | Engineering decision reference |
| verification_plan_id / verification_evidence_id | CEFS verification link |
| deliverable_id | Final deliverable reference |
| is_modified | Whether the artifact was later modified |
| in_final_deliverable | Whether included in accepted deliverable |

## Provenance Queries Supported

- Who created this change?
- Which task produced it?
- Which agent configuration was used?
- Which tool executed the operation?
- Which requirement motivated the change?
- Which verification evidence supports it?
- Was it later modified?
- Was it included in the final accepted deliverable?

## CEFS Evidence Linking

Every verification record references the exact code revision or ChangeSet it
verifies. When relevant changes occur:
- Old evidence is preserved (never deleted)
- Affected evidence is marked stale where appropriate
- The invalidation event is recorded
- New verification is required before claiming the latest revision is verified

## Stale Evidence Policy

Stale evidence remains preserved in the ledger but cannot be used to verify
newer code changes. `verify_evidence_link(evidence_id, change_set_id)` returns
whether evidence is linked to a specific change set.

## Security

- No API keys, secrets, or credentials stored
- `_redact()` patterns applied to sensitive data (matching EventRecorder)
- Existing permission boundaries enforced on historical records
