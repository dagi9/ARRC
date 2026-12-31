# Workspace Isolation and Ownership

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**Files:** `arrc/ewis/workspace.py`, `arrc/ewis/isolation.py`, `arrc/ewis/ownership.py`

## Workspace Model

A workspace represents an isolated engineering environment for an agent
working on a task within a collective session.

### Workspace Fields

| Field | Type | Description |
|---|---|---|
| workspace_id | WorkspaceID | Unique ID (`ws-*`) |
| project_id | ProjectID | Owning project |
| session_id | SessionID | Collective session |
| agent_id | AgentID | Owning agent |
| task_ids | list[str] | Associated task IDs |
| workspace_type | WorkspaceType | agent_isolated / task_isolated / session_shared |
| base_revision | str | Base revision (nullable) |
| base_commit | str | Git commit hash (nullable) |
| filesystem_location | str | Absolute path to workspace directory |
| status | WorkspaceStatus | Lifecycle state |
| resource_allocation | dict | Resource allocation details |
| ownership_info | dict | Ownership information |
| change_set_ids | list[str] | Associated change set IDs |
| created_at | str | ISO-8601 timestamp |
| last_activity | str | Last activity timestamp |

### WorkspaceStatus

| State | Description | Terminal |
|---|---|---|
| PROVISIONING | Workspace being created | No |
| READY | Ready for use | No |
| ACTIVE | Agent actively working | No |
| AWAITING_INTEGRATION | Work complete, waiting to integrate | No |
| INTEGRATING | Changes being integrated | No |
| INTEGRATED | All changes integrated | No |
| CONFLICTED | Conflicts block integration | No |
| SUSPENDED | Temporarily paused | No |
| FAILED | Workspace operation failed | No |
| ARCHIVED | Closed for record-keeping | No (→ CLEANED) |
| CLEANED | Resources released | Yes |

### Valid Transitions

PROVISIONING → READY / FAILED
READY → ACTIVE / SUSPENDED / FAILED / ARCHIVED
ACTIVE → AWAITING_INTEGRATION / SUSPENDED / FAILED / ARCHIVED
AWAITING_INTEGRATION → INTEGRATING / CONFLICTED / ACTIVE / SUSPENDED / FAILED
INTEGRATING → INTEGRATED / CONFLICTED / FAILED
INTEGRATED → ARCHIVED / CLEANED
CONFLICTED → ACTIVE / AWAITING_INTEGRATION / SUSPENDED / FAILED / ARCHIVED
SUSPENDED → ACTIVE / AWAITING_INTEGRATION / FAILED / ARCHIVED
FAILED → PROVISIONING / ARCHIVED / CLEANED
ARCHIVED → CLEANED

## Isolation Strategy

EWIS uses **controlled directory isolation** with canonical path resolution
(`os.path.realpath`) — the same approach as `BashExecutor` and
`ArtifactManager`.

### IsolationBoundary

| Field | Type | Description |
|---|---|---|
| workspace_id | WorkspaceID | Owning workspace |
| agent_id | AgentID | Owning agent |
| session_id | SessionID | Owning session |
| strategy | IsolationStrategy | controlled_directory / git_worktree / patch_based |
| root_path | str | Canonical workspace root |
| allowed_paths | list[str] | Allowed relative paths |
| denied_paths | list[str] | Denied relative paths |
| protected_files | list[str] | Files that cannot be modified |

### Path Validation Rules

- Path traversal (`../`) — **blocked**
- Absolute paths (`/etc/passwd`) — **blocked**
- Symlink escapes outside workspace — **blocked** (realpath resolves symlinks)
- Protected files — readable but **not modifiable**
- Allowed paths — if specified, path must match one

### WorkspaceType

| Type | Description |
|---|---|
| AGENT_ISOLATED | Single agent, exclusive access |
| TASK_ISOLATED | Single task, may have multiple agents |
| SESSION_SHARED | Shared across session members |

## Resource Ownership

Ownership integrates with M-Ma'ed assignments. M-Ma'ed manages task
responsibility; EWIS manages resource ownership.

### OwnershipStatus

| State | Description |
|---|---|
| AVAILABLE | No owner, can be claimed |
| EXCLUSIVE | Exclusively owned by one agent |
| SHARED_READ | Multiple agents can read |
| SHARED_WRITE | Multiple agents can write (requires policy) |
| RESERVED | Temporarily reserved |
| LOCKED | Locked by system, no access |
| RELEASED | Ownership released |

### Ownership Rules

1. A task owner may request ownership of required resources
2. Ownership must be validated before write access
3. Two agents cannot silently acquire conflicting exclusive ownership
4. Shared write access requires an explicit compatible policy
5. Ownership transfers must be recorded
6. Failed agents must not permanently retain ownership
7. Expired leases must be handled safely

### LockType

| Type | Description |
|---|---|
| EXCLUSIVE | Only owner can access |
| SHARED | Multiple readers allowed |
| WRITE | Write lock, excludes others |
| LEASE | Temporary lease with expiry |

### Lease Semantics

- Leases have optional TTL (time-to-live)
- Leases can be renewed before expiry
- Expired leases are automatically cleaned up
- Only the lease holder can release or renew

---
