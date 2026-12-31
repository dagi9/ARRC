# NG4 Prompt 2 — EWIS Engineering Workspace & Integration System Completion Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current released version:** 2.2.0
**Target release:** 2.3.0
**Milestone:** NG4 — Collective Engineering
**Prompt:** 2 of 2
**Subsystem:** EWIS — Engineering Workspace & Integration System
**Report date:** 2026-12-30

## Final Verdict

**COMPLETE**

NG4 Prompt 2 implements EWIS, ARRC's Engineering Workspace & Integration System,
as real, tested code integrated with NG1, NG2, NG3, and NG4 Prompt 1.

EWIS provides the controlled engineering environment in which ARRC agents
perform software development work. It manages workspaces, file ownership,
modifications, change sets, conflicts, integration, and rollback — enabling
multiple agents to work independently and collaboratively on one software
project while protecting project integrity and ensuring contributions can be
safely integrated.

69/69 EWIS tests pass; 327/327 NG tests pass; no regressions in NG1+NG2+NG3+NG4P1
test suites.

No commits or pushes were made (per charter).

---

## A. Repository Baseline & Prerequisite Assessment

**Prerequisites met:** NG1, NG2, NG3 (IES + AWE + ACS), and NG4 Prompt 1
(M-Ma'ed) are fully implemented and tested.

**Existing capabilities reused (not duplicated):**
- `PermissionService` — server-side role→tool authorization (secure by default)
- `ResourceGovernor`/`ResourceTracker` — admission control, 7-agent cap
- `EventRecorder`/`ObservabilityEvent` — durable SQLite observability
- `CommunicationService` — message routing (direct, channel, broadcast)
- `GatewayClient` → LiteLLM — sole inference gateway ($0 policy)
- `ModularMCP` — single external MCP interface
- `ACTIS` — capability registry, tool registry, execution gateway
- `BashExecutor` — workspace-contained bash execution with canonical path
  resolution and symlink escape prevention
- `ArtifactManager` — artifact creation, retrieval, verification, handoff with
  SHA-256 integrity hashes
- `PIS` — project intelligence, codebase model, EKDS
- `IES` — EngineeringSpecification generation
- `AWE` — workflow graph construction (authoritative for dependencies)
- `ACS` — AgentConfiguration, agent generation, lifecycle management
- `M-Ma'ed` — collective engineering sessions, task ownership, communication
- `Task`/`TaskStatus` — enforced task lifecycle transitions
- `Orchestrator` — task lifecycle, delegation, QA, recovery (retains authority)
- `AgentRuntime` — agent execution
- `EventEnvelope`/`EventEnvelopeAdapter` — NG1 event architecture
- `EngineeringID` typed identifiers — added `WorkspaceID` (`ws-*`) and
  `ChangeSetID` (`changeset-*`)

**Architecture decision:** EWIS uses deterministic, rule-based processing for
all workspace, ownership, change-set, conflict, and integration logic. File
isolation uses canonical path resolution (`os.path.realpath`) — the same
approach as `BashExecutor` and `ArtifactManager` — preventing path traversal,
absolute path escapes, and symlink escapes. No heavyweight virtualization.

---

## B. Implemented EWIS Components

**Files:** `arrc/ewis/__init__.py`, `workspace.py`, `isolation.py`,
`ownership.py`, `change_set.py`, `conflict.py`, `integration.py`,
`rollback.py`, `store.py`, `events.py`, `integration_adapter.py`

Modified: `arrc/engineering/identifiers.py` (added `WorkspaceID`, `ChangeSetID`),
`arrc/engineering/__init__.py` (exported new identifiers),
`arrc/mcp/modular_server.py` (additive EWIS MCP tools)

### Workspace + WorkspaceManager (`workspace.py`)
- `Workspace` model: workspace_id, project_id, session_id, agent_id, task_ids,
  workspace_type, base_revision, base_commit, filesystem_location, status,
  resource_allocation, ownership_info, change_set_ids, created_at,
  last_activity, metadata
- `WorkspaceStatus`: PROVISIONING → READY → ACTIVE →
  AWAITING_INTEGRATION → INTEGRATING → INTEGRATED / CONFLICTED → SUSPENDED →
  FAILED → ARCHIVED → CLEANED
- `WorkspaceType`: AGENT_ISOLATED, TASK_ISOLATED, SESSION_SHARED
- Valid state transitions enforced via `VALID_WORKSPACE_TRANSITIONS`
- `WorkspaceManager`: provisioning (idempotent), activate, await_integration,
  integrate, complete_integration, mark_conflicted, suspend, fail, archive, clean
- Cross-project isolation: workspaces tied to project_id + session_id + agent_id

### WorkspaceIsolation (`isolation.py`)
- `IsolationStrategy`: CONTROLLED_DIRECTORY, GIT_WORKTREE, PATCH_BASED
- `IsolationBoundary`: root_path, allowed_paths, denied_paths, protected_files
- Canonical path validation via `os.path.realpath` — prevents:
  - Path traversal (`../`)
  - Absolute path escapes (`/etc/passwd`)
  - Symlink escapes outside workspace
  - Workspace replacement races
- Protected files: readable but not modifiable
- `validate_path()` returns canonical absolute path or raises `ValueError`

### ResourceOwnership + OwnershipRecord (`ownership.py`)
- `OwnershipStatus`: AVAILABLE → EXCLUSIVE / SHARED_READ / SHARED_WRITE /
  RESERVED / LOCKED → RELEASED
- `LockType`: EXCLUSIVE, SHARED, WRITE, LEASE
- `LockLease`: lease with optional TTL, expiry, renewal
- `OwnershipRecord`: resource_id, project_id, resource_path, resource_type,
  status, current_owner, owning_task, workspace_id, shared_readers,
  shared_writers, ownership_history, active_lease
- `acquire_exclusive()` — prevents double ownership
- `release()` — only owner can release exclusive ownership
- `transfer()` — Orchestrator-authorized ownership transfer
- `add_shared_reader()` / `add_shared_writer()` — controlled shared access
- `create_lease()` / `release_lease()` / `renew_lease()` — lease semantics
- `cleanup_expired_leases()` — stale lease handling
- Full ownership history with timestamps and reasons

### ChangeSet + FileChange (`change_set.py`)
- `ChangeType`: ADDED, MODIFIED, DELETED, RENAMED, METADATA
- `FileChange`: change_type, old_path/new_path, old_hash/new_hash,
  old_size/new_size, patch, is_binary, is_secret, is_protected,
  is_outside_workspace
- `ChangeSetStatus`: DRAFT → SUBMITTED → VALIDATING → VALIDATED →
  REJECTED / AWAITING_INTEGRATION → INTEGRATING → INTEGRATED /
  CONFLICTED / ROLLED_BACK / ABANDONED
- `ChangeSet`: change_set_id, project_id, session_id, agent_id, task_id,
  workspace_id, base_revision, changed_files, change_summary, artifact_ids,
  validation_state, integration_state, provenance
- `is_valid()` — rejects secret, protected, or outside-workspace changes
- `has_secret_changes()` / `has_protected_changes()` / `has_outside_workspace_changes()`

### ConflictDetector + ConflictRecord (`conflict.py`)
- `ConflictCategory`: FILE_LEVEL, PATCH_LEVEL, DELETION, RENAME, STALE_REVISION,
  DEPENDENCY, SEMANTIC
- `ConflictSeverity`: LOW, MEDIUM, HIGH, CRITICAL
- `ConflictStatus`: DETECTED → UNDER_REVIEW → RESOLUTION_PROPOSED →
  RESOLVED / REJECTED / ESCALATED
- `ConflictEvidence`: evidence_id, description, source, confidence
- `ConflictRecord`: conflict_id, session_id, affected_resources,
  involved_change_sets, involved_agents, conflict_category, source_revisions,
  evidence, severity, resolution_status, resolution_history
- Detection: `detect_file_level_conflicts()`, `detect_patch_level_conflicts()`,
  `detect_deletion_conflicts()`, `detect_stale_revision_conflicts()`,
  `detect_all()`
- Conflict resolution: `under_review()`, `propose_resolution()`, `resolve()`,
  `reject()`, `escalate()`

### IntegrationEngine + IntegrationPlan (`integration.py`)
- `IntegrationStatus`: PENDING → AUTHORIZED → IN_PROGRESS →
  COMPLETED / FAILED / ROLLED_BACK / BLOCKED
- `IntegrationStrategy`: SEQUENTIAL, DEPENDENCY_ORDERED, PARALLEL_PREP,
  CONFLICT_ASSISTED, GROUPED
- `IntegrationStep`: step pipeline tracking
- `IntegrationPlan`: plan_id, session_id, change_set_ids, target_revision,
  strategy, steps, authorized_by, authorized_at, result_summary
- Pipeline: submission → validation → diff extraction → validation → conflict
  detection → dependency readiness → planning → authorization → application →
  verification → recording
- `authorize_plan()` — Orchestrator action only
- `execute_step()` / `complete_step()` / `fail_step()` — pipeline step tracking

### RollbackManager + RollbackRecord (`rollback.py`)
- `RollbackStatus`: PENDING → ELIGIBLE → IN_PROGRESS → COMPLETED /
  FAILED / BLOCKED / INELIGIBLE
- `RollbackRecord`: rollback_id, session_id, integration_plan_id,
  original_revision, applied_change_sets, integration_target,
  backup_reference, resulting_revision, rollback_eligible, status
- `check_eligibility()` — refuses unsafe rollback if target modified
- `start()` / `complete()` / `fail()` / `block()` — rollback lifecycle
- Rollback is idempotent where practical

### EWStore (`store.py`)
- SQLite persistence with additive migrations v52–58
- `ewise_workspaces`, `ewise_workspace_ownership`, `ewise_change_sets`,
  `ewise_conflicts`, `ewise_integration_plans`, `ewise_rollbacks`,
  `ewise_events`
- `PRAGMA user_version` tracking; no existing tables modified

### EWEventEmitter (`events.py`)
- Reuses EventRecorder; emits EWIS events:
  - workspace.{provisioned,activated,failed,archived}
  - ownership.{acquired,released,transferred}
  - change_set.{created,submitted,validated}
  - conflict.{detected,resolved}
  - integration.{authorized,started,completed,failed}
  - rollback.{started,completed,blocked}

### EWOrchestratorAdapter (`integration_adapter.py`)
- Orchestrator-facing integration layer:
  - `provision_workspace()` — creates workspace + isolation boundary
  - `get_workspace()` / `list_workspaces()` — workspace retrieval
  - `activate_workspace()` — workspace activation
  - `register_resource()` / `acquire_ownership()` / `release_ownership()` /
    `transfer_ownership()` — resource ownership
  - `create_change_set()` / `submit_change_set()` / `get_change_set()` /
    `list_change_sets()` — change-set management
  - `detect_conflicts()` — conflict detection with event emission
  - `create_integration_plan()` / `authorize_integration_plan()` /
    `get_integration_plan()` — integration planning
  - `create_rollback_record()` / `check_rollback_eligibility()` /
    `complete_rollback()` — rollback management

---

## C. Integration Points

| Integration | How |
|---|---|
| EWIS → M-Ma'ed | Workspaces associated with session_id + agent_id; ownership integrates with M-Ma'ed task assignments; M-Ma'ed remains authoritative for collective coordination |
| EWIS → ACS | Agent configurations determine workspace needs; ACS-generated agents use EWIS workspaces for execution |
| EWIS → AWE | Task IDs reference AWE workflow nodes; dependency readiness assessed via AWE |
| EWIS → PIS | Integration events provide invalidation/refresh signals to PIS; PIS remains authoritative for project intelligence |
| EWIS → ACTIS | File operations respect ACTIS execution permissions; BashExecutor enforces role-based command restrictions |
| EWIS → Orchestrator | EWOrchestratorAdapter exposes workspace/ownership/change-set/integration/rollback APIs |
| EWIS → AgentRuntime | Workspaces provide filesystem locations for agent execution; AgentRuntime executes within workspace boundaries |
| EWIS → ResourceGovernor | 7-agent cap preserved; workspace provisioning respects resource limits |
| EWIS → BashExecutor | Workspace containment via canonical path resolution; symlink escape prevention |
| EWIS → ArtifactManager | Change-set artifacts reference ArtifactManager records; SHA-256 integrity verification |
| EWIS → SQLite | EWStore with migrations v52–58 |
| EWIS → Observability | EWEventEmitter reuses EventRecorder |
| EWIS → MCP | `register_ewis_modules()` exposes 6 read-only inspection tools additively |

No second Orchestrator, MCP server, task scheduler, or inference gateway.

---

## D. Files Created & Modified

**Created (12 files):**
- `arrc/ewis/__init__.py`
- `arrc/ewis/workspace.py`
- `arrc/ewis/isolation.py`
- `arrc/ewis/ownership.py`
- `arrc/ewis/change_set.py`
- `arrc/ewis/conflict.py`
- `arrc/ewis/integration.py`
- `arrc/ewis/rollback.py`
- `arrc/ewis/store.py`
- `arrc/ewis/events.py`
- `arrc/ewis/integration_adapter.py`
- `tests/test_ng4_ewis.py`

**Modified (3 files):**
- `arrc/engineering/identifiers.py` — added `WorkspaceID` (`ws-*`) and
  `ChangeSetID` (`changeset-*`) typed identifiers
- `arrc/engineering/__init__.py` — exported new identifiers
- `arrc/mcp/modular_server.py` — added `EWIS_TOOL_DEFINITIONS` (6 tools),
  `EWIS_TOOL_HANDLERS`, `register_ewis_modules()` (additive, read-only)

**Created (1 report):**
- `docs/reports/NG4_PROMPT2_REPORT.md` (this report)

---

## E. Database Migrations

EWIS migrations (v52–v58) are additive `CREATE TABLE IF NOT EXISTS`
statements, applied via `PRAGMA user_version` tracking. No existing tables
modified or dropped. Existing ARRC 2.2.0 data preserved.

Builds on NG4 Prompt 1 migrations (v42–51) and all prior migrations.

| Version | Table | Purpose |
|---|---|---|
| 52 | ewise_workspaces | Workspace records and lifecycle |
| 53 | ewise_workspace_ownership | Workspace-level resource ownership |
| 54 | ewise_change_sets | Captured change sets with file changes |
| 55 | ewise_conflicts | Detected conflict records |
| 56 | ewise_integration_plans | Integration plans and pipeline steps |
| 57 | ewise_rollbacks | Rollback records and history |
| 58 | ewise_events | EWIS observability event log |

---

## E. MCP Tools Added

Through `arrc/mcp/modular_server.py` (additive, no existing tools modified):

**EWIS tools (module `arrc-ewis`, read-only `ewis:read` permission):**
- `ewis.inspect_workspace` — inspect a workspace (read-only)
- `ewis.get_workspace_ownership` — get resource ownership details (read-only)
- `ewis.get_change_set` — get change set details (read-only)
- `ewis.get_conflicts` — get detected conflicts for a session (read-only)
- `ewis.get_integration_plan` — get integration plan details (read-only)
- `ewis.get_rollback_status` — get rollback record status (read-only)

Registration via `register_ewis_modules(mcp)` — callable at application
startup (best-effort, same pattern as NG3/NG4P1).

---

## F. Tests Executed & Results

**EWIS tests** (`tests/test_ng4_ewis.py`):
**69 passed**, 0 failed, 0 skipped.

Coverage:
- Workspace creation, provisioning (idempotent), lifecycle transitions
- Workspace activation, await_integration, integrate, complete_integration
- Workspace conflicted, suspend/resume, fail, archive, clean
- Cross-project access prevention, agent-specific isolation
- Isolation boundary creation, path validation within workspace
- Path traversal blocking, absolute path blocking, protected-file write blocking
- Symlink escape prevention via canonical path resolution
- Ownership acquire/release, double-ownership prevention, transfer
- Shared readers/writers, lease creation/renewal/release
- Expired lease cleanup, wrong-agent release prevention
- Change-set creation, file changes (added/modified/deleted/renamed)
- Secret-file exclusion, protected-file exclusion, outside-workspace exclusion
- Change-set validity, diff integrity
- Conflict detection: same-file, overlapping patch, deletion, stale revision
- Conflict resolution: under_review, propose, resolve, reject, escalate
- Integration plan: creation, authorization, start, complete, fail, block
- Integration step lifecycle: execute, complete, fail
- Rollback: creation, eligibility check, start, complete, block
- Round-trip serialization for all models
- Persistence: migrations v52–58, save/get workspace/change-set/conflict/
  integration plan/rollback
- Integration scenarios A–I (independent feature, shared file conflict,
  failed agent, protected file denied, integration failure preserves changes,
  rollback, concurrent ownership, PIS invalidation signal, collective workflow)
- End-to-end full workspace lifecycle with store

**All NG tests** (`tests/test_ng*.py`):
**327 passed**, 0 failed (NG1 + NG2 + NG3 Prompt 1 + NG3 Prompt 2 + NG4 Prompt 1 + NG4 Prompt 2).

No regressions. No mocked execution described as real integration. All tests
use real SQLite, real filesystem operations, real PermissionService patterns.

---

## G. Architecture Constraints Preserved

| Constraint | Status | Enforcement |
|---|---|---|
| 7-agent cap (incl. Orchestrator) | Preserved | Reused from ResourceGovernor/NG4P1 |
| LiteLLM-only inference | Preserved | EWIS is deterministic; no inference |
| $0 inference policy | Preserved | No model calls in EWIS core |
| No Docker/K8s | Preserved | Pure Python, SQLite, filesystem |
| PermissionService authoritative | Preserved | Reused for role-based execution |
| ResourceGovernor authoritative | Preserved | Reused for resource limits |
| Kilo owns persistent stdio MCP | Preserved | ModularMCP reused; additive tools only |
| Single MCP server | Preserved | No second MCP server |
| No second Orchestrator | Preserved | Orchestrator retains execution authority |
| No second task scheduler | Preserved | EWIS provides integration services only |
| No unrestricted agent communication | Preserved | N/A — EWIS is workspace/change management |
| Agents can't modify shared state without validation | Preserved | Change sets validated before integration |
| Agents can't change assignments/permissions | Preserved | Only Orchestrator can transfer ownership |
| No automatic Git commit/push | Preserved | No Git operations in EWIS |
| Never overwrite conflicting work | Preserved | Conflict detection blocks integration |
| Never silently discard agent changes | Preserved | Change sets preserved on integration failure |
| All integration operations traceable | Preserved | Events + SQLite persistence |
| Preserve 7-agent limit | Preserved | Reused from ResourceGovernor |

---

## H. Known Limitations

| Limitation | Impact | Recommended milestone |
|---|---|---|
| Conflict detection is file/patch-level, not semantic | Semantic conflicts require engineering review | NG5 (CEFS integration) |
| Integration engine plans but doesn't execute file operations | Actual integration via Orchestrator+AgentRuntime | Documented by design |
| Workspace cleanup doesn't delete filesystem directories | Directories persist until manually cleaned | NG5 (ELRS integration) |
| MCP handlers are read-only inspection | Write operations go through EWOrchestratorAdapter | Documented by design |
| No Git worktree integration (uses controlled directories) | Storage overhead for multiple workspaces | NG5 (optimization) |
| No Redis-based distributed locking | SQLite sufficient for single-process | NG5 (multi-process) |
| Rollback eligibility based on revision matching only | Complex merge scenarios may need manual resolution | NG5 |

None block NG4 Prompt 2 completion.

---

## I. NG4 Completion

NG4 Prompt 1 (M-Ma'ed — Collective Engineering System) and NG4 Prompt 2
(EWIS — Engineering Workspace & Integration System) are both complete. NG4
is fully implemented with:

| Subsystem | Prompt | Status |
|---|---|---|
| M-Ma'ed Collective Engineering | NG4 Prompt 1 | Complete |
| EWIS Workspace & Integration | NG4 Prompt 2 | Complete |

ARRC 2.3.0 is ready for release. No commits or pushes made.

---

## J. Security & Resource Considerations

**Security:**
- All file paths canonicalized via `os.path.realpath` before access
- Symlink escape prevention (realpath resolves symlinks)
- Path traversal (`../`) blocked
- Absolute path escapes blocked
- Protected files readable but not modifiable
- Secret files detected and excluded from change sets
- No secret contents in reports or logs
- Role-based execution permissions via BashExecutor
- Workspace boundaries enforced at the filesystem level

**Resource:**
- Controlled directories (no full repository copies)
- Workspace provisioning idempotent (no duplicates)
- Expired lease cleanup prevents resource leaks
- Cleanup only allowed for non-active, non-cleaned workspaces
- Unintegrated changes preserved — never silently discarded
- Bounded event emission (best-effort, never blocks)

---
