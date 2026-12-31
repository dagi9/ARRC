# Change-Set Model

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**File:** `arrc/ewis/change_set.py`

## ChangeSet

A change set represents the modifications contributed by an agent or
coordinated task. Changes are captured from authorized workspaces with
actual diff inspection — never trusting agent-reported summaries alone.

### ChangeSet Fields

| Field | Type | Description |
|---|---|---|
| change_set_id | ChangeSetID | Unique ID (`changeset-*`) |
| project_id | ProjectID | Owning project |
| session_id | SessionID | Collective session |
| agent_id | AgentID | Contributing agent |
| task_id | TaskID | Associated task |
| workspace_id | WorkspaceID | Source workspace |
| base_revision | str | Base revision (nullable) |
| changed_files | list[FileChange] | Individual file changes |
| change_summary | str | Human-readable summary |
| artifact_ids | list[str] | Associated artifact IDs |
| validation_state | str | pending / validated / rejected |
| integration_state | str | pending / integrating / integrated / conflicted |
| provenance | dict | Change provenance information |
| created_at | str | ISO-8601 timestamp |
| updated_at | str | Last update timestamp |

### ChangeType

| Type | Description |
|---|---|
| ADDED | New file created |
| MODIFIED | Existing file changed |
| DELETED | File removed |
| RENAMED | File renamed (old_path → new_path) |
| METADATA | Metadata-only change |

### FileChange Fields

| Field | Type | Description |
|---|---|---|
| new_path | str | New file path |
| change_type | ChangeType | Type of change |
| old_path | str | Old path (for renames, nullable) |
| old_hash | str | SHA-256 of old content (nullable) |
| new_hash | str | SHA-256 of new content (nullable) |
| old_size | int | Old file size in bytes (nullable) |
| new_size | int | New file size in bytes (nullable) |
| patch | str | Unified diff for modified files (nullable) |
| is_binary | bool | Whether file is binary |
| is_secret | bool | Detected secret/credential file |
| is_protected | bool | Protected resource |
| is_outside_workspace | bool | Change outside approved workspace |

### ChangeSetStatus

| State | Description | Terminal |
|---|---|---|
| DRAFT | Being constructed | No |
| SUBMITTED | Submitted for validation | No |
| VALIDATING | Under validation | No |
| VALIDATED | Passed validation | No |
| REJECTED | Failed validation | No |
| AWAITING_INTEGRATION | Ready to integrate | No |
| INTEGRATING | Being integrated | No |
| INTEGRATED | Successfully integrated | Yes |
| CONFLICTED | Conflicts block integration | No |
| ROLLED_BACK | Integration rolled back | Yes |
| ABANDONED | Abandoned by agent | Yes |

### Validation Rules

A change set is valid only when:
1. `validation_state == "validated"`
2. No secret changes (`has_secret_changes() == False`)
3. No protected changes (`has_protected_changes() == False`)
4. No outside-workspace changes (`has_outside_workspace_changes() == False`)

Never trust agent-reported change summaries alone — inspect actual diffs.

---
