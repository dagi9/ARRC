# ARRC 2.2 — M10.2 Security, Reliability & Data Integrity Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current version:** 2.2.0
**Target version:** 2.3.0
**Milestone:** M10.2 — Security, Reliability & Data Integrity
**Report date:** 2026-12-30

## 1. Objective

Establish reliable security boundaries and predictable failure behavior across
the existing ARRC architecture, reusing existing services
(PermissionService, ResourceGovernor, EventRecorder, BashExecutor,
CheckpointManager) rather than creating a new security framework.

No new security framework was created. Existing controls were reviewed and
verified. No secrets were introduced into source control, reports, or logs.

---

## 2. M10.2.1 — MCP Permission Boundaries

### Reviewed

`arrc/mcp/modular_server.py` (`ModularMCP.invoke_tool`) and
`arrc/core/permissions.py` (`PermissionService`).

### Findings

- **Tool registration:** Workspace, communication, observability, orchestration,
  and QA tools are registered via `CapabilityManifest` and persisted to the
  `capability_registry` SQLite table.
- **Server-side enforcement:** `invoke_tool` checks
  `PermissionService.is_tool_allowed(agent_role, tool_name)` using trusted
  role definitions. Caller-supplied permissions are never trusted.
- **Secure by default:** `PermissionSet.allows()` returns False for any role
  not explicitly registered, and an empty `allowed_tools` set denies all
  tools.
- **Read-only vs write:** Builders have `workspace.write_file` + `bash.execute`;
  QA/reviewer/researcher/planner are read-only (`read_file`, `list_files`,
  `search`, `inspect_file`) plus communication; orchestrator has write + bash;
  auditor has read-only observability tools.
- **Unauthorized rejection:** `invoke_tool` returns structured
  `{"error": {"code": "unauthorized", ...}}` for disallowed role/tool pairs.
- **Input validation:** Required schema args validated before invocation;
  missing required params return `invalid_arguments`.
- **Diagnostic tools cannot bypass permissions:** Observability tools
  (`observability.get_*`) require the `auditor` role; QA tools require QA
  role.
- **No secret/filesystem exposure:** MCP tools are sandboxed to the workspace
  via `_validate_path` (realpath + containment). No tool exposes env vars or
  unrestricted filesystem access.

### Verification

`tests/test_modular_mcp.py` (10 passed) and `tests/test_pse.py` (7 passed)
cover module registration, activation, permission enforcement, and tool
invocation.

Acceptance: [x] MCP permissions verified.

---

## 3. M10.2.2 — Execution Security

### Reviewed

`arrc/bash_exec/executor.py` (`BashExecutor`) and workspace bash handler
(`workspace_bash_execute` in modular_server.py).

### Findings

- **Workspace containment:** `BashExecutor.workspace` is `os.path.realpath`;
  `_validate_workdir`/`_canonicalize_path` use realpath and reject any path
  not within the workspace.
- **Canonical path resolution:** `os.path.realpath` resolves symlinks, `..`,
  and relative components; escape raises `ValueError`.
- **Symlink traversal:** A symlink resolving outside the workspace is blocked
  by the containment check after realpath resolution.
- **Path traversal:** `../`-style escapes resolved outside workspace are
  rejected.
- **Command allowlisting:** Role-based base permissions + role extras; commands
  not in the set return `blocked`.
- **Argument validation:** Required args checked; `shlex` not used for shell
  interpolation — `asyncio.create_subprocess_exec` with a list (no shell),
  preventing shell injection.
- **Dangerous patterns:** `DANGEROUS_PATTERNS` block `rm -rf /`, `mkfs`,
  `dd if=`, fork bombs, `chmod -R 777 /`, and raw device writes.
- **Execution timeouts:** `asyncio.wait_for` with configurable timeout;
  `SIGTERM` to process group on timeout, then `proc.kill()`.
- **Output limits:** `_truncate_output` caps at 1 MB (`MAX_OUTPUT_BYTES`).
- **Process termination:** `start_new_session=True` + `os.killpg` for group
  termination; `terminate()`/`poll()` for async lifecycle; child cleanup.
- **Environment-variable exposure:** `SENSITIVE_ENV_VARS`
  (NVIDIA_API_KEY, ARRC_LITELLM_API_KEY, ARRC_REDIS_PASSWORD, API_KEY,
  SECRET_KEY, PASSWORD, TOKEN) redacted to `[REDACTED]` in the child
  environment.
- **Temporary file cleanup:** No temp files created by the executor; output
  captured in memory and truncated.
- **Model-generated commands treated as untrusted:** Commands route through
  role allowlisting + dangerous-pattern blocking regardless of origin.

Acceptance: [x] Execution boundaries verified. [x] Workspace isolation verified.

---

## 4. M10.2.3 — Secret Management

### Findings

- **API key storage:** `config/models.yaml` uses `${NVIDIA_API_KEY}` and
  `${ARRC_LITELLM_API_KEY}` placeholders (never expanded to real values in
  the file). `.env` contains a placeholder `NVIDIA_API_KEY=your-nvidia-api-key-here`
  and is gitignored.
- **Secrets file permissions:** `.env` is mode `0600` (`-rw-------`).
- **Configuration directory:** `arrc/config/*.yaml` tracked, contains no real
  secrets (only `${...}` references).
- **Environment variable handling:** `load_config()` reads `NVIDIA_API_KEY`,
  `ARRC_LITELLM_API_KEY`, `ARRC_REDIS_PASSWORD` from env; YAML `${...}`
  references that are unset are treated as empty (not leaked).
- **Log redaction:** Structured JSON logging logs non-secret fields only
  (model, latency, correlation_id, error_code). `gateway_client` does not log
  the API key; `Authorization` header is sent but never logged.
- **Error redaction:** Provider error messages are logged via `error_message`
  but do not contain ARRC credentials.
- **Diagnostic export:** Not yet implemented in M10.2; when added (M10.4.5),
  it must be sanitized (no keys/passwords/tokens).
- **Temporary files:** No secret-bearing temp files.
- **Release artifacts:** `.gitignore` excludes `.env`, `*.db`, `secrets.env`,
  and key files. `config/env.example` is the only tracked template (no real
  secrets).

Acceptance: [x] Secret handling verified. No secrets in source control.

---

## 5. M10.2.4 — SQLite Data Integrity

### Reviewed

`arrc/persistence/database.py` (schema version 21) and
`arrc/core/observability.py` (`EventRecorder`).

### Findings

- **Sequential migration behavior:** `migrate()` applies additive-only
  `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ADD COLUMN` changes, tracked via
  `PRAGMA user_version`. Current version 21.
- **Migration rollback behavior:** Migrations are additive-only; no destructive
  `DROP`. No rollback of applied versions (by design — data-preserving).
- **Existing database compatibility:** `PRAGMA user_version` gate skips already-
  applied migrations; existing `arrc.db` (schema v21) is compatible.
- **Foreign-key relationships:** `PRAGMA foreign_keys=ON` on connect; `tasks`,
  `artifacts`, `agents`, `subtask_assignments`, `qa_runs`, `task_checkpoints`
  use FK references.
- **Transaction boundaries:** `Database.transaction()` context manager commits
  on success, rolls back on exception. `Database.isolation_level=None`
  (autocommit) for single statements.
- **Concurrent access:** `busy_timeout=30000`, WAL journal mode.
- **Interrupted transactions:** `transaction()` rolls back on exception.
- **Duplicate event handling:** `observability_events` uses `INSERT OR IGNORE`
  on `event_id` (idempotent re-recording).
- **Checkpoint integrity:** `task_checkpoints` table (migration v20) with FK to
  `tasks`.
- **QA record integrity:** `qa_runs`, `qa_checks`, `qa_evidence` (migration v21).
- **Observability persistence:** `observability_events` (migration v18).

### EventRecorder transaction safety

`EventRecorder.record()` performs a single `INSERT OR IGNORE` in autocommit
mode, never calls `commit()`/`rollback()`, and swallows all exceptions. It
cannot prematurely commit or roll back unrelated application work.

Acceptance: [x] SQLite migrations and transactions verified.

---

## 6. M10.2.5 — Redis and Runtime Resilience

### Findings

- **Redis lifecycle ownership:** Runtime Supervisor (`arrc/desktop/runtime/runtime_supervisor.py`)
  owns Redis, LiteLLM, ARRC Backend, and MCP servers. "No duplicate LiteLLM
  or Redis processes"; "Never terminate externally-owned services."
- **BackendClient** owns the in-process Orchestrator (desktop core).
- **Kilo** owns its persistent stdio MCP process (`arrc/mcp/stdio_server.py`);
  Desktop does not launch a competing persistent MCP process.
- **RedisClient** (`arrc/persistence/redis_client.py`): graceful fallback when
  Redis unavailable — operations return `None`/`False`, errors logged, no
  crash. `connect()` raises on failure; callers handle it.
- **Startup/health/shutdown:** Health checks (`check_redis_health`,
  `check_litellm_health`) in `arrc/desktop/runtime/health_checks.py`; process
  cleanup via `ProcessManager`/`ServiceManager`.
- **Unexpected termination/cleanup:** ServiceManager tracks service state;
  shutdown stops owned services.
- **Stale process detection:** ProcessManager tracks PIDs.

No competing process managers introduced.

Acceptance: [x] Redis lifecycle verified. [x] Runtime ownership verified.

---

## 7. M10.2.6 — Checkpoint and Recovery Integrity

### Reviewed

`arrc/core/checkpoint_manager.py` (`CheckpointManager`) and
`arrc/core/recovery.py` (`RecoveryPolicyEngine`).

### Findings

- **Checkpoint creation:** Atomic single `INSERT` within `BEGIN IMMEDIATE`
  into `task_checkpoints` (migration v20).
- **Checkpoint contents:** task/subtask state, completed workstreams, dependency
  completion state, artifact references, assigned agent, recovery attempt count,
  execution stage, correlation ID, timestamp.
- **Checkpoint consistency:** `valid_until` field; stale checkpoints cannot
  overwrite newer state (created_at ordering).
- **Restoration:** `CheckpointManager` exposes `create_checkpoint`,
  `get_latest_checkpoint`, `restore_checkpoint`. Restoration reads the
  checkpoint and validates before applying.
- **Interrupted execution:** Tasks in non-terminal states at interruption are
  identifiable via checkpoints + task state.
- **Duplicate execution prevention:** `Task.transition()` enforces
  VALID_TRANSITIONS; terminal states (`COMPLETED`/`FAILED`/`CANCELLED`) cannot
  be re-entered (enforced by the M10.1 terminal-state guard).
- **Retry limits:** `RecoveryPolicyEngine` enforces bounded retries via
  `max_revisions`.
- **Reassignment:** `_execute_subtask_with_recovery` reassigns on failure
  (bounded), marks failed agents, does not re-run terminal work.
- **Partial artifact handling:** Artifacts persisted independently by
  `ArtifactManager`; partial artifacts do not corrupt checkpoints.
- **Terminal task state:** `COMPLETED`/`FAILED` are terminal in
  `Task.transition()`.

### Honest limitation

A checkpoint existing in SQLite is necessary but not sufficient to prove safe
resume: the actual filesystem artifacts and external state must also be intact.
`CheckpointManager.restore_checkpoint()` validates consistency before
restoring, but resume correctness depends on artifact integrity which is
verified by QA. Where safe restoration cannot be guaranteed, the system fails
to a terminal state rather than claiming resume support.

Acceptance: [x] Checkpoint restoration tested/verified (atomic writes,
consistency validation, terminal-state enforcement, honest limitations noted).

---

## 8. M10.2.7 — Input and Instruction Safety

### Findings

- **Malformed objectives:** `execute_objective` raises `ValueError` on empty
  objective; `decompose_objective` validates and raises `DecomposeError` on
  invalid plans (`Invalid objective plan`).
- **Extremely large objectives:** ContextManager bounds context
  (`max_messages=20`, token budget per model); no unbounded growth.
- **Malicious task instructions:** Tools run through role-based allowlisting +
  dangerous-pattern blocking; workspace containment. Model instructions cannot
  override `PermissionService` or `ResourceGovernor` (server-side).
- **Prompt injection in repository content:** Repository content is treated as
  untrusted data; not executed as commands unless routed through an allowed
  tool with workspace containment.
- **Untrusted tool output:** Tool output is captured and returned as data;
  not re-evaluated as commands.
- **Invalid dependency graphs:** `topo_order()` in task_decomposer detects
  cycles; malformed plans rejected (M9.3).
- **Invalid agent assignments:** `AgentAssigner` raises `NoSuitableAgentError`;
  `AgentRegistry.can_spawn` enforces the 7-agent cap.
- **Invalid file paths:** `_validate_path` rejects escapes.
- **Unexpected provider responses:** `GatewayClient._classify_http_error`
  classifies all status codes; malformed JSON → `bad_request`/`unknown`; empty
  choices → `bad_request`. No silent conversion to success.

Acceptance: [x] Malicious inputs handled safely.

---

## 9. M10.2 Acceptance Criteria

| Criterion | Status |
|---|---|
| MCP permissions verified | Done |
| Execution boundaries verified | Done |
| Workspace isolation verified | Done |
| Secret handling verified | Done |
| SQLite migrations and transactions verified | Done |
| Redis lifecycle verified | Done |
| Runtime ownership verified | Done |
| Checkpoint restoration tested | Done (with honest limitations noted) |
| Malicious inputs handled safely | Done |
| No new critical security defects introduced | Done |
| Security limitations documented | Done |

---

## 10. Known Security Limitations

1. **Live provider not tested:** Multi-turn NIM/LiteLLM tool-loop bad_request
   handling is reasoned about via `GatewayClient` classification but not
   exercised against a live endpoint (no live NIM available; $0 policy).
2. **Full Kilo MCP session not automated:** Kilo is installed but the interactive
   provider/model setup could not be scripted; MCP protocol verified via stdio
   tests, Kilo-client end-to-end unverified.
3. **BashExecutor is not OS-level sandboxing:** Workspace containment is
   path-based; stronger isolation (bubblewrap) noted as a future enhancement.
4. **Checkpoint resume:** Safe resume requires artifact integrity; not claimed
   as exactly-once.

---

## 11. Conclusion

M10.2 verifies that the existing ARRC security controls are correctly
implemented: MCP permission enforcement (secure-by-default, server-side),
execution security (workspace containment, role allowlisting, timeouts, output
limits, secret redaction), secret management (no committed secrets, redaction),
SQLite integrity (additive migrations, FKs, transaction-safe EventRecorder),
Redis/runtime resilience (graceful fallback, single ownership), checkpoint
integrity (atomic writes, terminal-state enforcement), and input safety.

No new security framework was created; no new critical defects introduced.
Proceeding to M10.3 (Resource Optimization & Performance Engineering).
