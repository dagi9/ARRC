# Integration Engine

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**Files:** `arrc/ewis/integration.py`, `arrc/ewis/integration_adapter.py`

## Overview

The integration engine provides controlled change integration services.
EWIS provides integration services; it does not independently schedule
engineering tasks. The Orchestrator retains execution authority.

## EWOrchestratorAdapter

Orchestrator-facing integration layer exposing:

### Workspace Lifecycle
- `provision_workspace()` — creates workspace + isolation boundary
- `get_workspace()` / `list_workspaces()` — workspace retrieval
- `activate_workspace()` — workspace activation

### Resource Ownership
- `register_resource()` — register a protected resource
- `acquire_ownership()` — acquire exclusive ownership
- `release_ownership()` — release ownership
- `transfer_ownership()` — Orchestrator-authorized transfer
- `cleanup_expired_leases()` — clean stale leases

### Change Sets
- `create_change_set()` — create a new change set
- `submit_change_set()` — submit with captured file changes
- `get_change_set()` / `list_change_sets()` — retrieval

### Conflict Detection
- `detect_conflicts()` — run conflict detection on change sets
- `get_conflict()` — get a specific conflict

### Integration
- `create_integration_plan()` — create an integration plan
- `authorize_integration_plan()` — Orchestrator authorizes
- `get_integration_plan()` — get plan details

### Rollback
- `create_rollback_record()` — create rollback record
- `check_rollback_eligibility()` — check if rollback is safe
- `complete_rollback()` — complete a rollback

## Integration Authorization

| Actor | Can |
|---|---|
| Agent | Submit change sets, request workspaces, acquire/release ownership |
| Orchestrator | Authorize integration plans, transfer ownership, approve rollbacks |
| User | Authorize actions outside established execution authority |

## Pipeline Steps

1. change_set_submission
2. workspace_validation
3. diff_extraction
4. change_set_validation
5. conflict_detection
6. dependency_readiness
7. integration_planning
8. integration_authorization
9. controlled_application
10. post_integration_verification
11. integration_result_recording

## Safety Guarantees

- Integration never leaves project in unknown partially modified state
- Failed integration preserves original workspaces and patches
- Original change sets retained after failure
- Recovery path provided for failed integrations

---
