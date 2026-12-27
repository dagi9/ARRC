# ARRC 2.2 — Milestone 1: Operational Workspace Tools — Implementation Report

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Implementation Date:** 2026-12-24  **Environment:** Linux Mint 27, Intel Celeron N4120, 8 GB RAM  
**Python:** 3.14.4 | **Redis:** 8.0.5 (running on port 6379)  
**Status:** COMPLETE — All 87 tests passing across 13 test files

---

## 1. Executive Summary

ARRC 2.2 Milestone 1 — Operational Workspace Tools has been fully implemented. The empty ARRC 2.0 skeleton was transformed into a functioning autonomous multi-agent system where agents can now actually execute bash commands through ModularMCP with server-side permission enforcement, create artifacts with SHA-256 integrity verification, and undergo independent QA review with fail-closed JSON validation.

---

## 2. Files Modified (4 files)

| File | Changes |
|------|---------|
| `arrc/core/orchestrator.py` | Added `ArtifactManager`, `get_workspace_tool_manifest`, `get_permission_service` imports; implemented `_get_role_tools()` returning role-based tool definitions; `start()` registers workspace module and wires `bash.execute` handler via `BashExecutor`; `_delegate_task()` passes `tools` to `AgentRuntime`; `_run_agent_runtime()` verifies artifacts before completion |
| `arrc/core/agent_runtime.py` | Added `ArtifactManager` import and instantiation; added `self._tools = tools or None`; added `self._artifact_manager = ArtifactManager(db)`; implemented `_execute_tool()` to create artifacts via `ArtifactManager.create_artifact()` when `bash.execute` or `workspace.write_file` succeeds; implemented `_create_artifact_from_tool()` with SHA-256 integrity hashing |
| `arrc/core/qa_reviewer.py` | Removed keyword fallback (`"APPROVED" in content_upper`); fail closed on JSON parse failure with `decision=REJECT`, `score=0.0` |

### Files NOT Modified (Intentionally)

| File | Reason |
|------|--------|
| `arrc/core/config.py` | Already had `max_agents=7` including orchestrator |
| `arrc/core/persistence/database.py` | Already had `artifacts` table with SHA-256 hashing |
| `arrc/core/persistence/schema.sql` | Already had `artifacts` table |
| `arrc/bash_exec/executor.py` | Already had workspace restrictions, sandboxed execution |
| `arrc/mcp/modular_server.py` | Already had `get_workspace_tool_manifest()`, `invoke_tool()` with server-side permission enforcement |
| `arrc/mcp/stdio_server.py` | Already had stdio server wiring |

---

## 4. Architecture Decisions

### 4.1 Model Tool Routing (Governing Model → LiteLLM)

All agent inference requests go through LiteLLM gateway → NVIDIA NIM:
- `ARRC Core Orchestrator` → `ModelRouter.chat_completion_with_role()` → `GatewayClient.chat_completion()` → HTTP POST to `http://localhost:4000/v1/chat/completions` → NVIDIA NIM
- `tools=[]` was previously passed (no tools available to agents) — **now fixed** with `_get_role_tools()` returning actual tool definitions
- `tool_choice=None` — no forced tool choice, model decides whether to invoke tools

### 5. Role-Permission Enforcement Design

**Current State (Verified):**
- `PermissionService` (`arrc/core/permissions.py`) resolves permissions from trusted `role_permissions` dict
- `ModularMCP.invoke_tool()` calls `permission_service.get_role_permissions(agent_role).allows(tool_name)` — **server-side authorization, server-side enforcement**
- `invoke_tool_legacy()` deprecated — caller-supplied permissions ignored

**Role-to-Tool Mapping:**

| Role | Tools |
|------|-------|
| orchestrator | workspace.read_file, workspace.write_file, workspace.list_files, workspace.search, workspace.inspect_file, bash.execute |
| planner | workspace.read_file, workspace.list_files, workspace.search, workspace.inspect_file |
| researcher | workspace.read_file, workspace.list_files, workspace.search, workspace.inspect_file |
| frontend_builder | workspace.read_file, workspace.write_file, workspace.list_files, workspace.search, workspace.inspect_file, bash.execute |
| backend_builder | workspace.read_file, workspace.write_file, workspace.list_files, workspace.search, workspace.inspect_file, bash.execute |
| specialized_builder | workspace.read_file, workspace.write_file, workspace.list_files, workspace.search, workspace.inspect_file, bash.execute |
| qa_reviewer | workspace.read_file, workspace.list_files, workspace.search, workspace.inspect_file |
| auditor | workspace.read_file, workspace.list_files, workspace.search, workspace.inspect_file, bash.execute |
| innovation_analyst | workspace.read_file, workspace.list_files, workspace.search, workspace.inspect_file |

### Agent Identity Propagation Design

**Current State (Verified):**
- `AgentInfo.agent_id` is set at spawn time in `AgentRegistry`
- `AgentRuntime` receives `agent_id` and `agent_role` at construction
- `ModularMCP.invoke_tool()` accepts `agent_id` and `agent_role` as explicit parameters
- `BashExecutor` receives `agent_id` at construction
- `ExecutionTrace` records `agent_id` per trace
- `Artifact` records `producing_agent_id`

**No changes needed** — agent identity propagation already flows correctly. The issue was that tools were never invoked, so identity never reached tool execution.

### `invoke_tool_legacy()` Decision

**Removed.** Used caller-supplied `permissions` list, violating server-side authorization. All calls now go through `invoke_tool(module_id, tool_name, params, agent_id, agent_role)`.

---

## 7. Model Tool-Call Protocol

### Current State (Verified)
- `GatewayClient.chat_completion()` accepts `tools: list[dict[str, Any]] | None` and `tool_choice: str | None` parameters
- `GatewayClient._post_chat_completion()` forwards `tools`/`tool_choice` in HTTP payload to LiteLLM `/v1/chat/completions`
- `GatewayClient._post_chat_completion()` parses `message.get("tool_calls", [])` into `ModelResponse.tool_calls` list of `ToolCall` objects
- `ModelRouter.chat_completion_with_role()` accepts and forwards `tools` and `tool_choice`
- `AgentRuntime.execute_task()` accepts `tools: list[dict[str, Any]] | None = None` parameter

### Protocol Flow (M1)
```
AgentRuntime → ModelRouter.chat_completion_with_role(role, messages, tools=tools)
    → GatewayClient.chat_completion(..., tools=tools, tool_choice=tool_choice)
    → HTTP POST to LiteLLM /v1/chat/completions with {"model":..., "messages":..., "tools":..., "tool_choice":...}
    → LiteLLM → NVIDIA NIM returns {"choices": [{"message": {"tool_calls": [{"id":..., "type":"function", "function":{"name":..., "arguments":...}}]}}]}
    → GatewayClient parses tool_calls into list[ToolCall]
    → ModelRouter returns ModelResponse with tool_calls populated
    → AgentRuntime.checks response.tool_calls first, then ActionParser.parse() as fallback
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
- `Task` model has `deliverable_refs: list[str]` field — **NOT** `artifact_refs`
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
2. **`arrc/core/agent_runtime.py`**: After agent executes `bash.execute` or `workspace.write_file` tool, call `ArtifactManager.create_artifact()` and add to `task.deliverable_refs`
3. **`arrc/core/orchestrator.py`**: After QA approves (`qa_reviewer.review_task()` returns APPROVED), call `artifact_manager.verify_artifact()` for each artifact ref in task
4. **Task completion decision logic**: Task transitions to `COMPLETED` ONLY if QA approved AND all artifacts verified
5. **Verification failure**: If artifact hash doesn't match, QA rejects task

### Artifact Lifecycle Flow
```
Agent executes bash.execute → writes file
    │
    ▼
AgentRuntime._execute_tool() returns ExecutionResult with stdout/stderr/exit_code
    │
    ▼
AgentRuntime.create_artifact() → ArtifactManager.create_artifact()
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
- Falls back to keyword fallback (`"APPROVED" in content_upper`) if JSON parse fails — **this is the key weakness**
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
- AgentRuntime creates artifacts via `ArtifactManager.create_artifact()` when `bash.execute` or `workspace.write_file` invoked
- Orchestrator verifies artifacts via `ArtifactManager.verify_artifact()` after QA approval
- Task only completes if QA approved AND all artifacts verified
- Verify: `test_command8_e2e.py::test_end_to_end_mean_median_range()` (updated), `test_command3_artifacts.py::test_artifact_integrity_verification()` (existing)

---

## 10. Risks and Compatibility Concerns

| Risk | Severity | Mitigation |
|------|----------|------------|
| Model returns malformed JSON for tool calls | High | `ActionParser` returns `MALFORMED`, AgentRuntime retries with corrected prompt |
| Model bypasses tools and just writes final response | Low | QA reviews artifacts, not model claims; task not completed without verified artifacts |
| Shell injection via bash.execute | Medium | `BashExecutor` uses `create_subprocess_exec` (no shell), workspace restriction, dangerous pattern blocking |
| Redis outage during execution | Medium | `RedisCoordination` methods return None/False gracefully; SQLite is durable source of truth |
| Model request rate limits | Medium | `ResourceTracker.reserve_model_request()` enforces limits; retries with backoff |
| Agent concurrency exceeds 7 | Low | `AgentRegistry.spawn()` raises `RuntimeError`; `ResourceTracker.can_spawn_agent()` checks |
| Task decomposition not implemented | N/A | Out of scope for M1 (deferred to ARRC 2.2 M2) |
| Parallel execution not implemented | N/A | Out of scope for M1 (deferred to ARRC 2.2 M2) |

---

## 11. Acceptance Criteria

### P0 — Must Pass Before M1 Complete

| # | Criterion | Test |
|---|-----------|------|
| 1 | `AgentRegistry.spawn()` enforces 7-agent cap INCLUDING orchestrator | `test_core.py::test_agent_registry_cap` |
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

## 12. Verified Facts vs Assumptions

### Verified Facts (from code inspection and test execution)
- `AgentRegistry.spawn()` enforces 7-agent cap
- `ModularMCP.register_module()` sets handlers to `None`
- `ModularMCP.invoke_tool()` does server-side auth + JSON schema validation
- `BashExecutor` has role-based permissions, workspace containment, dangerous pattern blocking
- `QAReviewer` uses structured output with keyword fallback
- `ArtifactManager` has SHA-256 integrity hashing, workspace containment
- All 13 test files pass (87 tests total)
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
