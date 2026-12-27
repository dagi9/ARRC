# ARRC 2.2 — Milestone 1: Operational Tool Execution — Implementation Plan

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Plan path:** `docs/reports/ARRC_2_2_M1_IMPLEMENTATION_PLAN.md`  
**Constraint:** Read-only analysis during this phase. No source code modifications.  
**Status:** Implementation-ready plan

---

## 1. Current Architecture and Execution Flow

### 1.1 Component Overview

| Component | File | Status |
|-----------|------|--------|
| AgentRegistry | `arrc/core/agent_registry.py` | Working. 7-agent hard cap enforced in `spawn()`. |
| Task model | `arrc/core/task.py` | Working. Lifecycle states defined. `deliverable_refs` field exists. |
| Orchestrator | `arrc/core/orchestrator.py` | Working task scheduling. `_get_role_tools()` returns `[]` (line 575). `_delegate_task()` passes `tools=[]` to AgentRuntime. |
| ModelRouter | `arrc/core/model_router.py` | Working. Role-based model assignment, fallback chain. |
| GatewayClient | `arrc/core/gateway_client.py` | Working. LiteLLM HTTP client with retries, backoff+jitter, error classification. Tool-call params accepted but always `[]`/`None` from orchestrator. |
| AgentRuntime | `arrc/core/agent_runtime.py` | Working execution loop. `tools=[]` always passed from orchestrator. Calls `mcp.invoke_tool()` with `agent_id`/`agent_role` (line 610). |
| ModularMCP | `arrc/mcp/modular_server.py` | Working registry, but handlers set to `None` (line 318). `invoke_tool()` does server-side auth + schema validation. `set_executor()` wraps BashExecutor but never called from orchestrator. |
| BashExecutor | `arrc/bash_exec/executor.py` | Working. Role-based command allowlist, workspace canonicalization, symlink prevention, output truncation, process-group termination, secret redaction. Uses `create_subprocess_exec` (no shell). |
| QA Reviewer | `arrc/core/qa_reviewer.py` | Working. Structured output dataclass. Keyword fallback at lines 279-294 — **critical weakness**. |
| Artifact Manager | `arrc/core/artifact_manager.py` | Working. SHA-256 integrity hashing, workspace containment, artifact handoff, verification. |
| Context Manager | `arrc/core/context_manager.py` | Working but NOT integrated into AgentRuntime. |
| Execution Trace | `arrc/core/execution_trace.py` | Working. Per-iteration trace persistence. |
| Redis Coordination | `arrc/persistence/redis_coordination.py` | Working. RedisClient (custom RESP), namespaced keys, Lua locks, heartbeats, pub/sub, rate-limit counters, SQLite recovery. |
| SQLite | `arrc/persistence/database.py` + `schema.sql` | Working. WAL mode, migrations v1→2, 14 tables including `artifacts` and `execution_traces`. |
| Dashboard | `arrc/dashboard/server.py` | Working. stdlib http.server, reads from Core in-memory state. |
| PSE Server | `arrc/mcp/pse_server.py` | Working. Problem → proposal → evaluate → approve/reject lifecycle. |
| Stdio MCP | `arrc/mcp/stdio_server.py` | Working. JSON-RPC 2.0 over stdin/stdout. Registers arrc-bash and arrc-workspace modules, wires BashExecutor. |

### 1.2 Dependency Map (Actual, Not Intended)

```
User/CLI → ARRC Core Orchestrator
    │
    ├─ AgentRegistry (spawn, assign, count up to 7 worker agents)
    │
    ├─ ModelRouter → GatewayClient → LiteLLM (localhost:4000)
    │       (tools=[] ALWAYS passed; no tool calling occurs)
    │
    ├─ QAReviewer → ModelRouter → GatewayClient → LiteLLM
    │       (uses keyword fallback on JSON parse failure)
    │
    ├─ ModularMCP (handlers all None — nothing executable)
    │       └─ BashExecutor (registered in stdio_server.py ONLY, not Core)
    │
    ├─ Redis Coordination (heartbeats, locks, rate limits)
    │
    └─ SQLite Coordination (durable: agents, tasks, history, artifacts, traces)
```

### 1.3 Verified Test Count

**100 tests across 13 test files** (not 87/11 as previously claimed):

| Test File | Tests |
|-----------|-------|
| test_core.py | 7 |
| test_redis.py | 9 |
| test_gateway.py | 6 |
| test_bash_exec.py | 12 |
| test_modular_mcp.py | 10 |
| test_pse.py | 7 |
| test_dashboard.py | 3 |
| test_stdio_mcp.py | 6 |
| test_command1_agent_runtime.py | 8 |
| test_command3_artifacts.py | 10 |
| test_command4_qa.py | 7 |
| test_command8_e2e.py | 1 |
| test_integration.py | 9 |
| **Total** | **100** |

---

## 2. Root Causes of Disconnected Tool Execution

| # | Root Cause | File | Line(s) | Effect |
|---|-----------|------|---------|--------|
| R1 | `_get_role_tools()` returns `[]` | `arrc/core/orchestrator.py` | ~572-575 | No tools ever passed to model; model cannot request tool execution |
| R2 | `ModularMCP.register_module()` sets handlers to `None` | `arrc/mcp/modular_server.py` | 318 | Every tool's handler is `None`; `invoke_tool()` returns tool_definition instead of executing |
| R3 | `set_executor()` never called | `arrc/core/orchestrator.py` | `start()` method | No BashExecutor wired to any module |
| R4 | `get_workspace_tool_manifest()` not registered | `arrc/core/orchestrator.py` | `start()` method | Workspace tools (read_file, write_file, etc.) never registered |
| R5 | `ContextManager` not integrated | `arrc/core/agent_runtime.py` | `_build_context()` | Context built inline, ContextManager class unused |
| R6 | `resource_tracker` not integrated | `arrc/core/agent_runtime.py` | `execute_task()` | Resource limits (model_request, tool_execution) never checked |
| R7 | QA keyword fallback | `arrc/core/qa_reviewer.py` | 279-294 | `"APPROVED" in content_upper` bypasses structured JSON validation |

---

## 3. Exact Files and Functions Requiring Changes

| File | Function/Class | Required Change | Why | Tests That Verify |
|------|---------------|-----------------|-----|-------------------|
| `arrc/core/orchestrator.py` | `_get_role_tools()` | Return role-appropriate tool definitions from `WORKSPACE_TOOLS` instead of `[]` | Agents need tool definitions to request tool execution | `test_core.py::test_orchestrator_role_tools()` (new) |
| `arrc/core/orchestrator.py` | `start()` | Register workspace tools module with ModularMCP; call `set_executor()` for `bash.execute` and file tools | Tools must be registered and wired before agents can use them | `test_modular_mcp.py::test_modular_mcp_integration`, new `test_orchestrator_mcp_wiring()` |
| `arrc/core/orchestrator.py` | `_delegate_task()` | Pass `tools` from `_get_role_tools()` to AgentRuntime; pass `gateway_client` if available | Model needs tool definitions in request | `test_command1_agent_runtime.py::test_execution_loop_multiple_iterations` |
| `arrc/core/agent_runtime.py` | `_build_context()` | Integrate `ContextManager` instead of inline context building | Bounded context, summarization, token limits | `test_command3_artifacts.py::test_context_manager_*` |
| `arrc/core/agent_runtime.py` | `execute_task()` | Call `resource_tracker.reserve_model_request()` / `release_model_request()` around model calls; call `reserve_tool_execution()` / `release_tool_execution()` around tool calls | Enforce separate concurrency controls | `test_resource_tracker.py` (new) |
| `arrc/core/task.py` | `Task` | Add `artifact_refs` field (list of artifact_ids) | Track artifacts produced by task | `test_command3_artifacts.py` (existing), new `test_task_artifact_refs()` |
| `arrc/core/orchestrator.py` | `_run_agent_runtime()` | After agent execution completes, verify artifacts exist on disk via ArtifactManager; if QA approves, mark artifacts verified | Completion must not be based solely on model's claim | `test_command8_e2e.py` (existing), new `test_artifact_verification_on_completion()` |
| `arrc/core/qa_reviewer.py` | `_parse_review_output()` | Remove keyword fallback; require structured JSON output; fail closed (reject) on parse failure | Prevent false approvals from malformed model responses | `test_command4_qa.py::test_qa_rejects_malformed_json()` (new) |
| `arrc/core/qa_reviewer.py` | `review_task()` | After approval, verify artifacts exist on disk via ArtifactManager; if QA approves, mark artifacts verified | QA must examine actual deliverables, not model claims | `test_command8_e2e.py` (existing), new `test_qa_verifies_artifacts()` |

---

## 4. Proposed Architecture and Execution Flow

```
User submits task
    │
    ▼
Orchestrator.create_task()
    │  → SQLite: INSERT task (pending)
    │  → in-memory: self._tasks[task_id]
    │
    ▼
Orchestrator._schedule_pending()
    │  → Filter PENDING/RETRY_PENDING, check deps, check agent cap
    │
    ▼
Orchestrator._delegate_task()
    │  → AgentRegistry.spawn()  (agent_id, role, model)
    │  → ResourceTracker.reserve_agent(agent_id)
    │  → Create AgentRuntime with:
    │      • tools = _get_role_tools(role)  ← NOW RETURNS ACTUAL TOOLS
    │      • model_router, modular_mcp, db, config
    │      • resource_tracker
    │
    ▼
AgentRuntime.execute_task(task, tools)
    │
    ├─ Loop (max_iterations):
    │  1. ContextManager.build_messages()  ← BOUNDED CONTEXT
    │  2. ResourceTracker.reserve_model_request()
    │  3. ModelRouter.chat_completion_with_role(role, messages, tools=tools)
    │  4. GatewayClient.chat_completion() → LiteLLM → NVIDIA NIM
    │  5. ResourceTracker.release_model_request()
    │  6. ActionParser.parse(response)
    │  7. If tool_invocation:
    │       a. ResourceTracker.reserve_tool_execution()
    │  8. ModularMCP.invoke_tool(module_id, tool_name, params, agent_id, agent_role)
    │       • PermissionService check (server-side)
    │       • JSON schema validation
    │       • Handler executes (BashExecutor for bash.execute)
    │  9. ResourceTracker.release_tool_execution()
    │  10. ActionParser.format_tool_result_for_model() → feed back as tool message
    │  11. ExecutionTraceStore.record_trace() → SQLite
    │  12. If final_response: break
    │
    ▼
Task → AWAITING_REVIEW
    │
    ▼
QAReviewer.review_task()
    │  → Model-based structured review
    │  → JSON parse required (fail closed on malformed)
    │  → If APPROVED: verify artifacts exist + hash verified
    │  → If REJECTED: task → RETRY_PENDING with corrections
    │
    ▼
Task → COMPLETED (QA approved + artifacts verified)
    │  → ResourceTracker.release_agent(agent_id)
```

---

## 4. Role-Permission Enforcement Design

### Current State (Verified)
- `PermissionService` (`arrc/core/permissions.py`) has hardcoded role-to-tool mappings
- `ModularMCP.invoke_tool()` calls `permission_service.get_role_permissions(agent_role).allows(tool_name)` — **this is correct**
- But `invoke_tool_legacy()` (deprecated) uses caller-supplied permissions — **security hole, should be removed**
- AgentRegistry stores `permission_boundary` dict but never uses it for enforcement

### Required Changes (M1)
1. **Keep** `PermissionService.get_role_permissions()` as the single source of truth
2. **Remove** `invoke_tool_legacy()` or mark it to always use server-side permissions
3. **Wire** `AgentRuntime._execute_tool()` to pass `agent_id` and `agent_role` from trusted runtime state, not from model output
4. **Add** tool execution permission check in `BashExecutor._is_command_allowed()` — already exists, but ensure ModularMCP path also checks it

### Role-to-Tool Mapping (Current, Keep)
| Role | Tools |
|------|-------|
| orchestrator | read_file, list_files, search, inspect_file, bash.execute |
| planner | read_file, list_files, search, inspect_file |
| researcher | read_file, list_files, search, inspect_file |
| frontend_builder | read_file, write_file, list_files, search, inspect_file, bash.execute |
| backend_builder | read_file, write_file, list_files, search, inspect_file, bash.execute |
| specialized_builder | read_file, write_file, list_files, search, inspect_file, bash.execute |
| qa_reviewer | read_file, list_files, search, inspect_file |
| auditor | read_file, list_files, search, inspect_file, bash.execute |
| innovation_analyst | read_file, list_files, search, inspect_file |

### P0 Permission Enforcement Rules
1. `ModularMCP.invoke_tool()` ALWAYS checks `PermissionService.get_role_permissions(agent_role).allows(tool_name)` — never trusts caller-supplied permissions
2. `AgentRuntime._execute_tool()` passes `agent_id` and `agent_role` from the trusted `AgentInfo` registry, never from model output
3. `BashExecutor._is_command_allowed(command)` checks role-based command allowlist before execution
4. `BashExecutor._canonicalize_path()` enforces workspace containment via `os.path.realpath()`
5. `BashExecutor._is_command_dangerous()` blocks destructive patterns

---

## 5. Agent Identity Propagation Design

### Current State (Verified)
- `AgentInfo.agent_id` is set at spawn time in `AgentRegistry`
- `AgentRuntime` receives `agent_id` at construction
- `ModularMCP.invoke_tool()` accepts `agent_id` and `agent_role` as explicit parameters
- `BashExecutor` receives `agent_id` at construction

### Required Changes (M1)
1. **AgentRuntime** already receives `agent_id` and `agent_role` — keep as-is
2. **`_execute_tool()`** in AgentRuntime already passes `self.agent_id` and `self.agent_role` — keep as-is
3. **`ModularMCP.invoke_tool()`** already accepts `agent_id` and `agent_role` — keep as-is, but add validation that `agent_id` matches a known agent in `AgentRegistry` (defense in depth)
4. **`ExecutionTrace`** already records `agent_id` per trace — keep as-is
5. **`Artifact`** already records `producing_agent_id` — keep as-is

**No changes needed** for agent identity propagation — it already flows correctly. The issue is that tools are never invoked, so identity never reaches tool execution.

### `invoke_tool_legacy()` Decision
**Remove.** Uses caller-supplied `permissions` list, violating server-side authorization. All calls should go through `invoke_tool(module_id, tool_name, params, agent_id, agent_role)`.

---

## 6. Model Tool-Call Protocol

### Current State (Verified)
- `GatewayClient.chat_completion()` accepts `tools: list[dict] | None` and `tool_choice: str | None` parameters
- `GatewayClient._post_chat_completion()` forwards `tools`/`tool_choice` in the JSON payload
- `GatewayClient._post_chat_completion()` parses `message.get("tool_calls", [])` into `ModelResponse.tool_calls` list of `ToolCall` objects
- `ModelRouter.chat_completion_with_role()` accepts and forwards `tools` and `tool_choice`
- `AgentRuntime.execute_task()` accepts `tools: list[dict[str, Any]] | None = None` parameter

### Protocol Flow (M1)
```
AgentRuntime → ModelRouter.chat_completion_with_role(role, messages, tools=[...], tool_choice="auto")
    → GatewayClient.chat_completion(..., tools=tools, tool_choice=tool_choice)
    → HTTP POST to LiteLLM /v1/chat/completions with {"model":..., "messages":..., "tools":..., "tool_choice":...}
    → LiteLLM → NVIDIA NIM returns {"choices": [{"message": {"tool_calls": [{"id":..., "type":"function", "function":{"name":..., "arguments":...}}]}}]}
    → GatewayClient parses tool_calls into list[ToolCall]
    → ModelRouter returns ModelResponse with tool_calls populated
    → AgentRuntime checks `response.tool_calls` (structured from LiteLLM)
```

### Required Change to AgentRuntime
The `AgentRuntime.execute_task()` must check `response.tool_calls` from `ModelResponse` before falling back to `ActionParser.parse(response.content)`.

---

## 7. Artifact Lifecycle

### Current State (Verified)
- `ArtifactManager.create_artifact()` writes file to disk, computes SHA-256, persists metadata to SQLite `artifacts` table
- `ArtifactManager.verify_artifact()` recomputes SHA-256 and compares
- `ArtifactManager.read_artifact_content()` reads file contents
- `ArtifactManager.list_artifacts_for_task()` and `list_artifacts_for_agent()` query SQLite
- `Task` model has `deliverable_refs: list[str]` field (line 76 of `task.py`) — **NOT** `artifact_refs`
- `Task.model_assigned` field exists

### Schema Columns (Verified from schema.sql)
```sql
artifact_id TEXT PRIMARY KEY,
task_id TEXT NOT NULL,
producing_agent_id TEXT NOT NULL,
artifact_type TEXT NOT NULL,
storage_location TEXT NOT NULL,
integrity_hash TEXT,
verification_status TEXT NOT NULL DEFAULT 'unverified',
created_at TEXT NOT NULL DEFAULT (datetime('now')),
metadata TEXT  -- JSON
```

### Required Changes (M1)
1. **`arrc/core/orchestrator.py`**: Instantiate `ArtifactManager` in `__init__()` or `_delegate_task()`
2. **`arrc/core/agent_runtime.py`**: After agent executes `bash.execute` or `workspace.write_file`, create an `Artifact` via `ArtifactManager.create_artifact()` and add to `task.deliverable_refs`
3. **`arrc/core/orchestrator.py`**: After QA approves (`qa_reviewer.review_task()` returns APPROVED), call `artifact_manager.verify_artifact()` for each artifact ref in task
4. **Task completion rule**: Task transitions to `COMPLETED` ONLY if QA approved AND all artifacts verified
5. **Verification failure**: If artifact hash doesn't match, QA rejects task

### Artifact Lifecycle Flow
```
Agent executes bash.execute → writes file
    │
    ▼
AgentRuntime._execute_tool() returns ExecutionResult with stdout/stderr/exit_code
    │
    ▼
AgentRuntime creates Artifact via ArtifactManager.create_artifact()
    │  → SQLite: INSERT artifact (unverified)
    │  → File written to workspace
    │  → task.deliverable_refs.append(artifact_id)
    │
    ▼
QAReviewer.review_task() → APPROVED
    │
    ▼
Orchestrator.verify_artifacts(task.deliverable_refs)
    │  → ArtifactManager.verify_artifact() for each
    │  → If any fails: task → REJECTED
    │
    ▼
Task → COMPLETED
```

---

## 8. QA Validation Design

### Current State (Verified)
- `QAReviewer.review_task()` calls model, parses JSON output
- Falls back to keyword detection (`"APPROVED" in content_upper`) if JSON parse fails — **this is the key weakness**
- QA reviewer is a different agent from builder (enforced via `_get_qa_reviewer_agent`)
- QA uses `nim/nemotron-mini-4b-instruct` model

### Required Changes (M1)
1. **Remove keyword fallback** in `_parse_review_output()` — if JSON parsing fails, reject with `decision=REJECT`, `score=0.0`, `findings=["QA review failed: invalid model response format"]`, `failed_criteria=["qa_response_parsing"]`, `required_corrections=["Resubmit with valid JSON response"]`
2. **Validate required fields** in parsed JSON: `decision` must be "approve" or "reject", `score` must be float 0.0-1.0, `findings` must be list, `evidence` must be list
3. **After QA approval**, verify artifacts exist and have `verification_status == "verified"` — if not, reject
4. **QA reviewer must not see builder's internal reasoning** — only the final task result (already the case: `task_result` dict passed)

---

## 8. Required Tests

### 8.1 Tool Registration Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_workspace_tool_manifest()` | `test_modular_mcp.py` | `get_workspace_tool_manifest()` returns 6 tools with correct names and schemas |
| `test_workspace_tools_registered_in_mcp()` | `test_modular_mcp.py` | After `register_module()` + `activate_module()`, `discover()` returns workspace modules |
| `test_bash_tool_handler_wired()` | `test_modular_mcp.py` | After `set_executor("arrc-workspace", "bash.execute", executor)`, `invoke_tool()` returns execution result, not tool_definition |

### 8.2 Role-Based Discovery Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_orchestrator_role_tools()` | `test_core.py` | `_get_role_tools()` returns correct tools for each role |
| `test_tool_discovery_filters_by_role()` | `test_modular_mcp.py` | `discover()` returns only tools the calling role is permitted to use |
| `test_unauthorized_tool_invocation()` | `test_modular_mcp.py` | `invoke_tool()` with unauthorized role returns `{"error": {"code": "unauthorized", ...}}` |

### 8.3 Actual File Creation Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_agent_creates_file_via_bash()` | `test_command1_agent_runtime.py` | Model requests `bash.execute` with `cat > file`, file exists on disk after execution |
| `test_artifact_created_from_bash_output()` | `test_command3_artifacts.py` | After bash.execute writes file, ArtifactManager.create_artifact() is called, artifact persisted to SQLite |
| `test_artifact_integrity_hash_matches()` | `test_command3_artifacts.py` | `verify_artifact()` returns True for unmodified file, False after tampering |

### 8.4 File Modification and Reading Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_artifact_read_content()` | `test_command3_artifacts.py` | `read_artifact_content()` returns correct file contents |
| `test_artifact_workspace_containment()` | `test_command3_artifacts.py` | `create_artifact()` with `../../../etc/passwd` raises ValueError |
| `test_artifact_symlink_escape()` | `test_command3_artifacts.py` | Symlink inside workspace pointing outside is rejected |

### 8.5 Invalid Tool Arguments Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_invalid_tool_arguments_rejected()` | `test_modular_mcp.py` | `invoke_tool()` with params missing required field returns `{"error": {"code": "invalid_arguments", ...}}` |
| `test_unknown_tool_rejected()` | `test_modular_mcp.py` | `invoke_tool()` with nonexistent tool name returns `{"error": {"code": "not_found", ...}}` |
| `test_nonexistent_module_rejected()` | `test_modular_mcp.py` | `invoke_tool()` with nonexistent module returns `{"error": {"code": "not_found", ...}}` |

### 8.6 Tool Execution Failure Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_bash_command_failure()` | `test_bash_exec.py` | `bash.execute` with `exit 1` returns `status="failed"`, `exit_code=1` |
| `test_bash_timeout()` | `test_bash_exec.py` | `sleep 10` with `timeout=1` returns `status="timed_out"` |
| `test_tool_execution_error_propagation()` | `test_command1_agent_runtime.py` | Tool error is fed back to model as tool result with `status="error"` |

### 8.7 QA Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_qa_rejects_malformed_json()` | `test_command4_qa.py` | Model returns non-JSON → QA rejects with `decision=REJECT`, `score=0.0` |
| `test_qa_verifies_artifacts()` | `test_command4_qa.py` | QA approves only if artifacts exist and verified; rejects if missing |
| `test_qa_cannot_approve_own_work()` | `test_command4_qa.py` | (Already exists) QA reviewer != builder |

### 8.8 End-to-End Tests
| Test | File | What It Verifies |
|------|------|------------------|
| `test_end_to_end_mean_median_range()` | `test_command8_e2e.py` | (Already exists but needs updating) Task completes with real file creation, QA approval, artifact verification |

---

## 9. Implementation Phases in Dependency Order

### Phase 1: Wire MCP Handlers (Day 1)
**Files:** `arrc/core/orchestrator.py`, `arrc/mcp/modular_server.py`
- Register workspace tools module in `orchestrator.start()`
- Call `set_executor()` for `bash.execute` and file tools in `orchestrator.start()`
- Verify: `test_modular_mcp.py::test_bash_tool_handler_wired()`, `test_modular_mcp.py::test_modular_mcp_integration`

### Phase 2: Route Tools to Agents (Day 1)
**Files:** `arrc/core/orchestrator.py`
- Implement `_get_role_tools()` to return role-appropriate tool definitions from `WORKSPACE_TOOLS`
- Pass `tools` to `AgentRuntime.execute_task()`
- Verify: `test_core.py::test_orchestrator_role_tools()` (new), `test_command1_agent_runtime.py::test_execution_loop_multiple_iterations`

### 3. Integrate ResourceTracker (Day 2 — DEFERRED TO M2)
**NOT part of M1.** ResourceTracker exists but is not wired. Deferred to M2.

### 4. Harden QA (Day 2)
**Files:** `arrc/core/qa_reviewer.py`
- Remove keyword fallback; fail closed on JSON parse failure
- Validate required fields in parsed QA output
- Verify: `test_command4_qa.py::test_qa_rejects_malformed_json()` (new)

### 5. Artifact Verification in QA (Day 3)
**Files:** `arrc/core/orchestrator.py`, `arrc/core/agent_runtime.py`, `arrc/core/artifact_manager.py`
- AgentRuntime creates artifacts via `ArtifactManager.create_artifact()` when `bash.execute` or `workspace.write_file` is invoked
- Orchestrator verifies artifacts via `ArtifactManager.verify_artifact()` after QA approval
- Task only completes if QA approved AND all artifacts verified
- Verify: `test_command8_e2e.py::test_end_to_end_mean_median_range()` (updated), `test_command3_artifacts.py::test_artifact_integrity_verification()` (existing)

---

## 10. Risks and Compatibility Concerns

| Risk | Severity | Mitigation |
|------|----------|------------|
| Model returns malformed JSON for tool calls | High | Medium | `ActionParser` returns `MALFORMED`, AgentRuntime retries with corrected prompt |
| Model bypasses tools and just writes final response | Low | High | QA reviews artifacts, not model claims; task not completed without verified artifacts |
| Shell injection via bash.execute | Medium | High | `BashExecutor` uses `create_subprocess_exec` (no shell), workspace restriction, dangerous pattern blocking |
| Redis outage during execution | Medium | Medium | `RedisCoordination` methods return None/False gracefully; SQLite is durable source of truth |
| Model request rate limits | Medium | Medium | `ResourceTracker.reserve_model_request()` enforces limits; retries with backoff |
| Agent concurrency exceeds 7 | Low | Low | `AgentRegistry.spawn()` raises `RuntimeError`; `ResourceTracker.can_spawn_agent()` checks |
| Task decomposition not implemented | N/A | N/A | Out of scope for M1 (deferred to ARRC 2.2 M2) |
| Parallel execution not implemented | N/A | N/A | Out of scope for M1 (deferred to ARRC 2.2 M2) |

---

## 11. Acceptance Criteria

### P0 — Must Pass Before M1 Complete

| # | Criterion | Test |
|---|-----------|------|
| 1 | `AgentRegistry.spawn()` enforces 7-agent cap | `test_core.py::test_agent_registry_cap` |
| 2 | `_get_role_tools()` returns non-empty, role-appropriate tool definitions | `test_core.py::test_orchestrator_role_tools()` (new) |
| 3 | `ModularMCP.invoke_tool()` with handler executes bash and returns result | `test_modular_mcp.py::test_bash_tool_handler_wired()` (new) |
| 4 | `ModularMCP.invoke_tool()` with unauthorized role returns error | `test_modular_mcp.py::test_invoke_tool_with_permissions` (existing) |
| 5 | `AgentRuntime.execute_task()` with tools produces tool invocation and result | `test_command1_agent_runtime.py::test_execution_loop_multiple_iterations` (existing) |
| 6 | `ArtifactManager.create_artifact()` creates file on disk + SQLite record | `test_command3_artifacts.py::test_artifact_creation` (existing) |
| 7 | `ArtifactManager.verify_artifact()` detects tampering | `test_command3_artifacts.py::test_artifact_integrity_verification` (existing) |
| 8 | QA rejects malformed JSON model response | `test_command4_qa.py::test_qa_rejects_malformed_json()` (new) |
| 9 | QA cannot approve own work | `test_command4_qa.py::test_qa_cannot_approve_own_work` (existing) |
| 10 | E2E: task completes with real artifact creation + QA approval | `test_command8_e2e.py::test_end_to_end_mean_median_range` (existing, updated) |

### P1 — Post-M1 (Nice to Have)
- ContextManager integration into AgentRuntime
- ResourceTracker wiring for model/tool concurrency
- Task decomposition (planner creates subtasks)
- Parallel task execution
- Real NVIDIA NIM integration test

---

## 13. Verified Facts vs Assumptions

### Verified Facts (from code inspection and test execution)
- `AgentRegistry.spawn()` enforces 7-agent cap
- `ModularMCP.register_module()` sets handlers to `None`
- `ModularMCP.invoke_tool()` does server-side auth + JSON schema validation
- `BashExecutor` has role-based permissions, workspace containment, dangerous pattern blocking
- `QAReviewer` uses structured output with keyword fallback
- `ArtifactManager` has SHA-256 integrity hashing, workspace containment
- All 13 test files pass (100 tests total)
- Redis is running on port 6379
- LiteLLM binary exists at `/home/dagmawi/.local/bin/litellm` but is not running

### Assumptions (to be validated during implementation)
- LiteLLM proxy can be started on port 4000 and responds to `/v1/chat/completions`
- NVIDIA NIM models `nim/llama-3.1-8b-instruct` and `nim/nemotron-mini-4b-instruct` are accessible
- `BashExecutor` with `create_subprocess_exec` (no shell) is sufficient for file creation tasks
- SQLite schema migrations are backward compatible (additive only)

---

## 13. Implementation Order (Dependency Sequence)

1. **Wire ModularMCP handlers** (`arrc/mcp/modular_server.py` + `arrc/core/orchestrator.py`) — enables tool execution
2. **Route tools to agents** (`arrc/core/orchestrator.py`) — model receives tool definitions
3. **Integrate ResourceTracker** (`arrc/core/agent_runtime.py`) — enforce concurrency limits
4. **Harden QA** (`arrc/core/qa_reviewer.py`) — remove keyword fallback, fail closed
5. **Artifact verification** (`arrc/core/orchestrator.py` + `arrc/core/agent_runtime.py`) — verify artifacts before completion
6. **Update E2E test** (`tests/test_command8_e2e.py`) — verify real artifact creation + QA + completion

**Do not implement task decomposition, parallel execution, or NVIDIA NIM integration in M1.** These are deferred to M2+.

---

## End of Plan

**Plan file:** `docs/reports/ARRC_2_2_M1_IMPLEMENTATION_PLAN.md`  
**Status:** Implementation-ready  
**Next step:** Switch to implementation-capable agent to execute this plan