# ARRC 2.1 — Command 0: Implementation Plan

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Based on:** `docs/ARRC_2_1_INSPECTION.md` (inspection report)  
**Status:** Implementation-ready plan — no code modified yet

---

## 1. Existing Architecture (Summary)

ARRC 2.0 has all infrastructure components built but disconnected:

| Component | Status | Used by Orchestrator? |
|-----------|--------|----------------------|
| AgentRegistry (7-agent cap) | ✅ Working | Yes |
| Task model + SQLite persistence | ✅ Working | Yes |
| DelegationTracker | ✅ Working | Yes |
| QAReviewer (keyword-based) | ✅ Working | Yes |
| GatewayClient (LiteLLM HTTP) | ✅ Working | **No** |
| ModelRouter (role + fallback) | ✅ Working | **No** |
| ModularMCP (registry + invoke) | ✅ Working | **No** |
| BashExecutor (real subprocess) | ✅ Working | **No** |
| PSEServer (problem → proposal) | ✅ Working | **No** |
| stdio MCP server (Kilo) | ✅ Working | N/A |
| Dashboard (stdlib http.server) | ✅ Working | N/A |
| Redis coordination | ✅ Working | **No** |

**Core defect:** `Orchestrator._simulate_agent_execution()` (line 292) fabricates results with `asyncio.sleep(2)`. No model calls, no tool invocations, no real work.

---

## 2. Missing Functionality

| # | Missing | Priority | Files to Create/Modify |
|---|---------|----------|----------------------|
| 1 | `AgentRuntime` class — real execution loop | Critical | NEW: `arrc/core/agent_runtime.py` |
| 2 | Structured model action parsing (tool_invocation / final_response) | Critical | NEW: `arrc/core/action_parser.py` |
| 3 | Tool schema validation before execution | Critical | Modify: `arrc/mcp/modular_server.py` |
| 4 | Role-based tool permissions | Critical | Modify: `arrc/mcp/modular_server.py`, NEW: `arrc/core/permissions.py` |
| 5 | Artifact management (create, retrieve, verify, handoff) | High | NEW: `arrc/core/artifact_manager.py` |
| 6 | Context management/summarization (bounded history) | High | NEW: `arrc/core/context_manager.py` |
| 7 | Enforced task lifecycle (AWAITING_REVIEW, REJECTED, RETRY_PENDING) | High | Modify: `arrc/core/task.py` |
| 8 | Structured QA output (APPROVE/REJECT + findings + evidence) | High | Modify: `arrc/core/qa_reviewer.py` |
| 9 | Bounded retry and reassignment | Medium | Modify: `arrc/core/orchestrator.py` |
| 10 | Model-request concurrency tracking (separate from agent concurrency) | Medium | NEW: `arrc/core/resource_tracker.py` |
| 11 | Execution trace persistence (per-iteration) | High | NEW: `arrc/core/execution_trace.py` |
| 12 | Configurable limits (max_iterations, max_tool_calls, etc.) | Medium | Modify: `arrc/core/config.py` |
| 13 | GatewayClient structured tool-call support | Critical | Modify: `arrc/core/gateway_client.py` |
| 14 | Bash execution hardening (symlink, output size, process group) | High | Modify: `arrc/bash_exec/executor.py` |

---

## 3. Files to Modify (in order)

### 3.1 `arrc/core/task.py`
- Add new TaskStatus values: `AWAITING_REVIEW`, `REJECTED`, `RETRY_PENDING`
- Add `acceptance_criteria` field
- Add `deliverable_refs` field (list of artifact IDs)
- Add `execution_id` field
- Add transition validation (reject invalid transitions)

### 3.2 `arrc/core/config.py`
- Add `ExecutionLimits` dataclass: `max_iterations`, `max_tool_calls`, `max_model_requests`, `max_execution_seconds`, `max_context_tokens`, `max_retries`
- Add to `ARRCConfig`
- Add `role_tool_permissions` mapping

### 3.3 `arrc/core/gateway_client.py`
- Add `tools` parameter to `chat_completion()`
- Forward `tools` and `tool_choice` in HTTP payload
- Parse `tool_calls` from response
- Return `ModelResponse` with `tool_calls` field (list of `{id, type, function: {name, arguments}}`)

### 3.4 `arrc/core/model_router.py`
- No changes needed (already passes through to GatewayClient)

### 3.5 `arrc/core/qa_reviewer.py`
- Replace keyword-based approval with structured output
- QA returns: `decision` (APPROVE/REJECT), `findings`, `evidence`, `failed_criteria`, `required_corrections`
- QA reviewer must be different agent from builder (already enforced)

### 3.6 `arrc/core/orchestrator.py`
- Remove `_simulate_agent_execution()`
- Replace with `AgentRuntime` invocation
- Add task decomposition (planner creates subtasks)
- Add dependency-based scheduling (parallel independent tasks)
- Add bounded retry/reassignment
- Record delegation failures with reasons

### 3.7 `arrc/mcp/modular_server.py`
- Add `validate_tool_call()` — schema validation of arguments
- Add role-based permission checking
- Add output size limits
- Keep `set_executor()` and `register_handler()`

### 3.8 `arrc/bash_exec/executor.py`
- Add canonical path resolution (`os.path.realpath`)
- Add symlink escape prevention
- Add output size limits (stdout/stderr truncation)
- Add process-group termination (`killpg`)
- Add secret redaction in logs

---

## 4. New Files Required

| File | Purpose |
|------|---------|
| `arrc/core/agent_runtime.py` | AgentRuntime class — execution loop, model calls, tool execution, result production |
| `arrc/core/action_parser.py` | Parse model output into structured actions (tool_invocation / final_response) |
| `arrc/core/artifact_manager.py` | Artifact CRUD, integrity hashing, workspace containment, handoff |
| `arrc/core/context_manager.py` | Bounded context, summarization, relevant previous results |
| `arrc/core/execution_trace.py` | Per-iteration execution trace persistence |
| `arrc/core/resource_tracker.py` | Model-request concurrency, RPM tracking separate from agent concurrency |
| `arrc/core/permissions.py` | Role-based tool permission definitions and checking |

---

## 5. Database Changes

New tables needed:

```sql
-- Artifacts
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    producing_agent_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    storage_location TEXT NOT NULL,
    integrity_hash TEXT,
    verification_status TEXT DEFAULT 'unverified',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id),
    FOREIGN KEY (producing_agent_id) REFERENCES agents(agent_id)
);

-- Execution traces (per-iteration)
CREATE TABLE IF NOT EXISTS execution_traces (
    trace_id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    iteration INTEGER NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    model_used TEXT NOT NULL,
    request_metadata TEXT,       -- JSON
    action_requested TEXT,       -- JSON (tool_invocation or final_response)
    tool_result TEXT,            -- JSON (nullable)
    error_info TEXT,             -- JSON (nullable)
    start_timestamp TEXT NOT NULL,
    finish_timestamp TEXT,
    final_status TEXT NOT NULL,  -- success, failed, timed_out, cancelled, budget_exhausted
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);

-- Task lifecycle transitions (extends task_history with validation)
-- Already exists in schema.sql; add new status values
```

---

## 6. API/Interface Changes

### 6.1 `GatewayClient.chat_completion()`
**Before:** `(model_alias, messages, temperature, max_tokens, role, correlation_id)` → `ModelResponse(content, model, ...)`

**After:** `(model_alias, messages, temperature, max_tokens, role, correlation_id, tools=None, tool_choice=None)` → `ModelResponse(content, model, tool_calls=[], ...)`

### 6.2 `ModelResponse`
Add field: `tool_calls: list[dict] = field(default_factory=list)` — each entry: `{"id": str, "type": "function", "function": {"name": str, "arguments": str}}`

### 6.3 `TaskStatus`
Add: `AWAITING_REVIEW`, `REJECTED`, `RETRY_PENDING`

### 6.4 `ModularMCP.invoke_tool()`
Add schema validation before handler invocation. Return structured validation errors.

---

## 7. Dependencies

No new external dependencies. All changes use Python stdlib + existing packages:
- `asyncio`, `json`, `uuid`, `hashlib`, `os`, `shutil`, `shlex`, `time`, `urllib`
- Existing: `sqlite3`, `yaml` (optional), `python-dotenv` (optional)

---

## 8. Risks

| Risk | Mitigation |
|------|------------|
| Model output parsing failures | Action parser returns malformed_action error; agent retries with corrected prompt |
| Infinite tool-calling loops | `max_iterations` and `max_tool_calls` limits; repeated identical call detection |
| Context growth unbounded | ContextManager with summarization and sliding window |
| Agent cap exhaustion during retry | 7-agent limit enforced; retries use existing agents, not new spawns |
| Workspace escape via symlinks | Canonical path resolution + symlink checks in BashExecutor |
| Secret leakage in logs | Redact `NVIDIA_API_KEY`, `ARRC_LITELLM_API_KEY`, `ARRC_REDIS_PASSWORD` |
| LiteLLM unavailable | Fallback chain in ModelRouter; graceful degradation |

---

## 9. Test Strategy

### Command 1 Tests (AgentRuntime)
- Real execution loop with mocked gateway
- Multiple reasoning iterations
- Final answer handling
- Iteration exhaustion (`max_iterations`)
- Request exhaustion (`max_model_requests`)
- Timeout (`max_execution_seconds`)
- Cancellation
- Provider failure
- Invalid model response
- Repeated tool call prevention
- Execution trace persistence

### Command 2 Tests (Tool-Call System)
- Tool discovery
- Schema retrieval
- Valid tool invocation
- Invalid arguments
- Unknown tool
- Unauthorized tool
- Malformed action
- Tool failure
- Multiple tool calls in one execution
- Tool result returned to model
- Permission enforcement

### Command 3 Tests (Artifacts + Context)
- Artifact creation
- Artifact retrieval
- Artifact ownership
- Integrity verification
- Workspace containment
- Artifact handoff
- Context persistence
- Context recovery
- Context size limits

### Command 4 Tests (Task Lifecycle + QA)
- Valid transitions
- Invalid transitions
- Independent QA approval
- QA rejection
- Builder cannot approve own work
- Failed verification
- Retry limits
- Reassignment
- Cancellation
- Persistence after restart

### Command 5 Tests (Orchestration)
- Multiple agents
- Multiple agents with same role
- Concurrent spawning
- Seven-agent hard cap
- Independent parallel tasks
- Dependency ordering
- Conflicting file ownership
- Agent failure
- Reassignment
- Resource allocation
- Provider rate-limit handling

### Command 6 Tests (Bash Security)
- Workspace escape
- Symlink traversal
- Invalid working directory
- Timeout
- Child-process cleanup
- Secret leakage
- Dangerous operations
- Excessive output
- Unauthorized execution
- Normal valid execution

### Command 7 Tests (Dashboard)
- Dashboard data matches backend state
- Agent view, task view, execution view, artifact view, resource view, PSE view
- No fabricated progress

### Command 8 Tests (End-to-End)
- Deterministic mock-gateway demonstration
- Real NVIDIA NIM demonstration (only if credentials available)
- Run twice (mock + live if available)

---

## 10. Implementation Order (Commands 1–9)

```
Command 1: Build the Real Agent Runtime
  └─ Create arrc/core/agent_runtime.py
  └─ Create arrc/core/action_parser.py
  └─ Create arrc/core/execution_trace.py
  └─ Modify arrc/core/gateway_client.py (tool-call support)
  └─ Modify arrc/core/task.py (execution_id field)
  └─ Tests: real execution loop with mocked gateway

Command 2: Structured Tool-Call System
  └─ Modify arrc/mcp/modular_server.py (schema validation, role permissions)
  └─ Create arrc/core/permissions.py
  └─ Tests: tool discovery, schema validation, permission enforcement

Command 3: Artifacts and Shared Context
  └─ Create arrc/core/artifact_manager.py
  └─ Create arrc/core/context_manager.py
  └─ Modify arrc/persistence/schema.sql (artifacts table)
  └─ Tests: artifact CRUD, context bounds

Command 4: Task Lifecycle and Independent QA
  └─ Modify arrc/core/task.py (new statuses, acceptance_criteria)
  └─ Modify arrc/core/qa_reviewer.py (structured output)
  └─ Modify arrc/core/orchestrator.py (bounded retry, reassignment)
  └─ Tests: lifecycle transitions, QA approval/rejection

Command 5: Real Orchestration and Scheduling
  └─ Modify arrc/core/orchestrator.py (task decomposition, parallel scheduling)
  └─ Create arrc/core/resource_tracker.py
  └─ Tests: 7-agent cap, parallel tasks, dependency ordering

Command 6: Bash Execution Security
  └─ Modify arrc/bash_exec/executor.py (canonical paths, symlink checks, output limits)
  └─ Tests: workspace escape, symlink, timeout, secret leakage

Command 7: Dashboard Integration
  └─ Modify arrc/dashboard/server.py (execution view, artifact view, resource view)
  └─ Tests: dashboard data matches backend

Command 8: End-to-End Validation
  └─ Run mock-gateway demonstration
  └─ Run real NVIDIA NIM demonstration (if credentials available)

Command 9: Final Audit and Hardening
  └─ Run all tests
  └─ Write documentation (ARCHITECTURE.md, AGENT_RUNTIME.md, TOOL_ORCHESTRATION.md, EXECUTION_SECURITY.md, END_TO_END_DEMO.md, VERIFICATION.md)
```

---

## 11. Validation Criteria (Phase Completion)

A phase is complete only when:
- All its tests pass
- No simulated execution remains in production paths
- All model requests pass through LiteLLM GatewayClient
- Agents invoke real authorized tools via ModularMCP
- Artifacts are actually created on disk
- QA evaluates actual deliverables (not keyword-based)
- Completion requires verification
- 7-agent limit holds under concurrent spawn
- Redis coordination works
- SQLite persistence survives restarts

---

## 12. Open Questions (for implementation agent)

1. Should the AgentRuntime run as a separate asyncio task per agent, or be invoked synchronously by the orchestrator? (Recommended: separate asyncio task per agent, matching the "independent agent" model)
2. Should tool results be fed back to the model as `tool` role messages (OpenAI format) or as custom text? (Recommended: OpenAI-compatible `tool` role messages via LiteLLM)
3. What should the initial `max_iterations` default be? (Recommended: 10)
4. What should the initial `max_tool_calls` default be? (Recommended: 20)
5. Should artifacts be stored as files on disk or as BLOBs in SQLite? (Recommended: files on disk, metadata + hash in SQLite)

Stopping for review. The plan is implementation-ready.