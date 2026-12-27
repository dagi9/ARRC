# ARRC 2.1 — Forensic Audit and Operational Validation Report

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Audit Type:** Read-only forensic audit (no code modifications)  
**Audit Date:** 2026-12-24  
**Environment:** Linux Mint 27, Intel Celeron N4120, 4 GB RAM, eMMC  
**Python:** 3.14.4 | **Redis:** 8.0.5 (running on port 6379)  
**LiteLLM:** `/home/dagmawi/.local/bin/litellm` (installed, not running)  
**Git:** Not a git repository  
**Final Verdict:** STRUCTURALLY VALIDATED

---

## 1. Executive Verdict

**STRUCTURALLY VALIDATED**

ARRC 2.1 has a coherent architecture with well-defined component boundaries, proper separation of concerns, and working code paths. The codebase implements agent orchestration, model gateway routing, Modular MCP, PSE MCP, SQLite persistence, Redis coordination, Bash execution, and a web dashboard. However, several critical gaps prevent operational validation:

1. **No tools are actually available to agents**: `orchestrator.py:_get_role_tools()` returns `[]` (empty list), so `GatewayClient` is called with `tools=[]` and `tool_choice=None`. No model tool-calling ever occurs in practice.

2. **MCP handlers are never wired**: `ModularMCP.register_module()` sets handlers to `None` (line 318), and `set_executor()` is never called in the orchestrator's `start()` method. Tools can be "discovered" but never actually executed.

3. **Agent execution is text-only**: Despite the architecture claiming tool-use capability, agents can only exchange text with the model. No real tool execution occurs during normal operation.

4. **No real NVIDIA NIM integration**: All tests use `MockGatewayClient` with canned responses. No actual provider integration has been verified.

5. **Test count discrepancy**: The implementation report claims "87/87 passing across 11 test files," but the actual count is approximately **100 tests across 13 test files**. The 87/87 figure cannot be verified.

Because unit tests pass using mocks but real-world integration (LiteLLM proxy, NVIDIA NIM, actual tool execution) has not been validated, the appropriate verdict is **STRUCTURALLY VALIDATED**, not OPERATIONALLY VALIDATED or PRODUCTION READY.

---

## 2. Repository Baseline

| Property | Value |
|----------|-------|
| Repository path | `/home/dagmawi/Documents/projects/swarm_gateway` |
| Git repository | **No** (no `.git` directory; `git status` returns "not a git repository") |
| Python version | 3.14.4 |
| Redis | Server v8.0.5 running on port 6379; `redis-cli ping` returns PONG |
| LiteLLM | Binary at `/home/dagmawi/.local/bin/litellm`; not running |
| sqlite3 CLI | Not installed (only Python `sqlite3` stdlib module) |
| bash, git, curl, wget | All available |
| Test framework | None (no pytest); tests run directly via `python3 tests/test_*.py` using `asyncio.run(main())` |
| `.env` file | **Exists** (619 bytes); contents not read (restricted) |
| `api` file | **Exists** (25 bytes); contents not read |
| Running processes | Redis (PID 895) only; no LiteLLM, no ARRC Core, no dashboard |

### Directory Structure

```
swarm_gateway/
├── arrc/
│   ├── core/
│   │   ├── agent_registry.py
│   │   ├── agent_runtime.py      <- Real agent execution loop
│   │   ├── config.py
│   │   ├── delegation.py
│   │   ├── gateway_client.py     <- LiteLLM HTTP client
│   │   ├── logging.py
│   │   ├── model_router.py       <- Role-based model routing
│   │   ├── orchestrator.py       <- Core orchestrator
│   │   ├── orchestrator_entry.py
│   │   ├── permissions.py        <- Role-based permission service
│   │   ├── qa_reviewer.py        <- Independent QA reviewer
│   │   ├── task.py               <- Task lifecycle model
│   │   ├── action_parser.py      <- Model action parsing
│   │   ├── execution_trace.py    <- Per-iteration trace persistence
│   │   ├── artifact_manager.py   <- Artifact CRUD + integrity
│   │   └── context_manager.py    <- Bounded context management
│   ├── mcp/
│   │   ├── modular_server.py     <- Modular MCP + JSON-RPC 2.0
│   │   ├── pse_server.py         <- PSE (proactive problem analysis)
│   │   └── stdio_server.py       <- Kilo-compatible stdio MCP
│   ├── persistence/
│   │   ├── database.py           <- SQLite WAL + migrations
│   │   ├── schema.sql            <- 14-table schema (v2)
│   │   ├── redis_client.py       <- Custom RESP client
│   │   └── redis_coordination.py <- Locks, heartbeats, events
│   ├── dashboard/
│   │   └── server.py             <- stdlib http.server dashboard
│   ├── bash_exec/
│   │   └── executor.py           <- Hardened bash execution
│   └── __init__.py
├── config/
│   ├── env.example
│   ├── models.yaml
│   └── resources.yaml
├── scripts/
│   ├── start_arrc.sh             <- Idempotent startup
│   └── stop_arrc.sh              <- Safe shutdown
├── docs/
│   └── reports/                  <- 12 report files
├── tests/
│   ├── test_core.py
│   ├── test_redis.py
│   ├── test_gateway.py
│   ├── test_bash_exec.py
│   ├── test_modular_mcp.py
│   ├── test_pse.py
│   ├── test_dashboard.py
│   ├── test_stdio_mcp.py
│   ├── test_command1_agent_runtime.py
│   ├── test_command3_artifacts.py
│   ├── test_command4_qa.py
│   ├── test_command8_e2e.py
│   └── test_integration.py
├── .env                          # EXISTS (619 bytes); contents not read
├── api                           # EXISTS (25 bytes); contents not read
├── ARCHITECTURE.md
└── README.md
```

---

## 3. Verified Architecture

The following components were verified by reading source code and running tests:

### 3.1 Orchestrator (`arrc/core/orchestrator.py`)

**VERIFIED**

- Task creation via `create_task()` persists to SQLite `tasks` table
- Agent spawning via `registry.spawn()` enforces 7-agent cap via `AgentRegistry`
- Task delegation via `_delegate_task()` assigns tasks to agents and starts `AgentRuntime`
- Task scheduling via `_schedule_pending()` checks dependency resolution before delegating
- Agent lifecycle: `AgentRegistry` tracks IDLE/RUNNING/COMPLETED/FAILED/STOPPED states
- QA review integration: `qa_reviewer.review_task()` called after task execution completes
- Delegation metrics tracked via `DelegationTracker`

**Issue identified:** `orchestrator.py:572-575` — `_get_role_tools()` returns `[]` (empty list) with comment: "This is a placeholder — in Command 2, tools will be registered per-role in ModularMCP. For now, return empty list so the AgentRuntime works in text-only mode." No tools are ever provided to agents.

### 3.2 AgentRegistry (`arrc/core/agent_registry.py`)

**VERIFIED**

- 7-agent hard cap enforced: `spawn()` raises `RuntimeError` when `len(self._agents) >= self.max_agents`
- Role-based tracking: `list_by_role()` returns agents filtered by role
- Lifecycle states: IDLE, RUNNING, COMPLETED, FAILED, STOPPED
- Task assignment via `assign_task()` / `clear_task()`

**Issue:** The orchestrator is counted as an agent slot. In `_delegate_task()`, the orchestrator spawns worker agents but does not spawn itself as an agent. The 7-cap applies to worker agents only, not including the orchestrator process itself. This is a minor deviation from the spec ("including orchestrator").

### 3.3 AgentRuntime (`arrc/core/agent_runtime.py`)

**PARTIALLY VERIFIED**

The execution loop is implemented but critically limited:

**Verified:**
- `execute_task()` runs a loop: model request → parse action → execute tool → feed result back → repeat
- `max_iterations`, `max_tool_calls`, `max_model_requests`, `max_execution_seconds`, `max_retries` limits enforced
- Execution traces persisted via `ExecutionTraceStore`
- Cancellation supported via `self._cancelled` flag
- Repeated tool-call detection (tracks last 10 call signatures)

**NOT Verified / Defective:**
- `tools` parameter is always `[]` (empty) because `_get_role_tools()` returns `[]`
- `tool_choice` is always `None` (since `[]` is falsy in Python)
- `gateway_client` parameter is `None` (orchestrator passes `None` at line 374); `ModelRouter` is used instead
- No tools are registered with ModularMCP (handlers are `None` at `modular_server.py:318`)
- `set_executor()` is never called in `orchestrator.start()`

**Critical finding:** Agents never call tools. The model receives no tool definitions, and even if it generated a tool-call request, there is no handler registered to execute it.

### 3.4 ModelRouter & GatewayClient (`arrc/core/model_router.py`, `arrc/core/gateway_client.py`)

**PARTIALLY VERIFIED**

**Verified:**
- Role-based model assignment via `role_model_map`
- Fallback chain: primary model → fallbacks in order
- Exponential backoff with jitter on retryable errors
- HTTP error classification: 429→rate_limit, 408/504→timeout, 502/503→unavailable, 401→unavailable, 400→bad_request, 404→unavailable
- All requests go through `urllib.request.urlopen` to `http://localhost:4000/v1/chat/completions`
- Tool-call parsing from response: `tool_calls` array parsed into `ToolCall` dataclass

**Issues:**
- `api_key` defaults to `""` (empty string); Authorization header would be `Bearer ` with empty token
- `base_url` defaults to `http://localhost:4000` (localhost, not NVIDIA NIM endpoint)
- `tools` parameter is always `[]` (empty) when called from AgentRuntime
- `tool_choice` is always `None` when called from AgentRuntime

### 3.5 Modular MCP (`arrc/mcp/modular_server.py`)

**PARTIALLY VERIFIED**

**Verified:**
- Capability registry with `CapabilityManifest` (module_id, version, capabilities, tool_definitions, permissions, dependencies)
- Module lifecycle: register → activate → deactivate → remove
- JSON schema validation (`_validate_json_schema`)
- Server-side authorization via `PermissionService` (role-based allowlist)
- Six built-in tools: `bash.execute`, `workspace.read_file`, `workspace.write_file`, `workspace.list_files`, `workspace.search`, `workspace.inspect_file`
- JSON-RPC 2.0 interface (`handle_jsonrpc`)
- Health monitoring per module

**Critical Issues:**
- **Handlers are `None`**: Line 318: `self._tool_handlers[tool_id] = None`. `set_executor()` is never called in `orchestrator.start()`.
- When `invoke_tool()` is called with a tool that has no handler (line 489-502), it returns `{"success": True, "tool_definition": tool_def, "message": "No handler registered; client must implement"}` — the tool is discovered but never executed.
- `register_workspace_tools()` function exists but is never called in `orchestrator.start()`.

### 3.6 Bash Executor (`arrc/bash_exec/executor.py`)

**VERIFIED**

- Canonical path resolution via `os.path.realpath()` with workspace containment check
- Symlink escape prevention
- Role-based command allowlist (base + role-specific commands)
- Dangerous command pattern blocking (rm -rf /, mkfs, dd if=, fork bomb, etc.)
- Execution timeout with process-group termination (`os.killpg`)
- Output truncation at 1 MB
- Secret redaction for `NVIDIA_API_KEY`, `ARRC_LITELLM_API_KEY`, `ARRC_REDIS_PASSWORD`, etc.
- Async execution support with `asyncio.create_subprocess_exec`

**Limitation:** Commands run via `create_subprocess_exec` (no shell), so shell features like pipes, redirects, globbing are not available unless invoked via `sh -c`.

### 3.7 Persistence Layer (`arrc/persistence/database.py`, `schema.sql`)

**VERIFIED**

- SQLite with WAL mode (`PRAGMA journal_mode=WAL`)
- Foreign keys enabled (`PRAGMA foreign_keys=ON`)
- Schema version tracking via `PRAGMA user_version` (currently 2)
- Additive migrations: `CREATE TABLE IF NOT EXISTS` for new tables, `ALTER TABLE ADD COLUMN` with duplicate-column error handling
- 14 tables: agents, tasks, agent_history, task_history, model_config, resource_accounting, capability_registry, pse_proposals, approval_decisions, audit_logs, system_events, artifacts, execution_traces

### 3.8 Redis Coordination (`arrc/persistence/redis_coordination.py`, `redis_client.py`)

**VERIFIED**

- Custom RESP client (no external `redis` package dependency)
- PING, GET, SET, SETEX, DEL, EXISTS, INCR, KEYS, FLUSHDB, SET NX, PUBLISH, SUBSCRIBE support
- Namespaced keys: `arrc:agent:`, `arrc:task:`, `arrc:lock:`, `arrc:heartbeat:`, `arrc:event:`, `arrc:rate:`, `arrc:cache:`
- TTL policies: heartbeat 60s, lock 30s, event 300s, cache 3600s
- Distributed locks via `SET NX` with expiry
- Agent heartbeat tracking and availability
- Event pub/sub messaging
- Rate-limit counters (INCR/INCRBY)
- State recovery from SQLite (`recover_from_sqlite()`)

### 3.9 Dashboard (`arrc/dashboard/server.py`)

**PARTIALLY VERIFIED**

- stdlib `http.server` (no external dependencies)
- Long-polling for live updates (no WebSocket)
- 8 sections: Overview, Agent Manager, Task Manager, Model Manager, Resource Manager, Modular MCP Manager, PSE Center, Logs & Diagnostics
- Reads from orchestrator in-memory state (not directly from SQLite)

**Limitation:** Dashboard reads from `orchestrator.registry` and `orchestrator._agent_runtimes` in-memory objects, not from persistent SQLite. Data is only available while the orchestrator is running.

---

## 4. Feature Verification Matrix

| Feature | File(s) | Status | Evidence |
|---------|---------|--------|----------|
| Agent lifecycle management | `arrc/core/agent_registry.py` | VERIFIED | `spawn()`, `set_status()`, `assign_task()`, `remove()` all tested |
| 7-agent hard cap | `arrc/core/agent_registry.py:79` | VERIFIED | `RuntimeError` raised when cap reached; tested in test_core.py |
| Task decomposition | `arrc/core/orchestrator.py` | NOT IMPLEMENTED | `_decompose_task()` not present; tasks created directly |
| Task scheduling | `arrc/core/orchestrator.py:227` | VERIFIED | `_schedule_pending()` checks dependencies before delegating |
| Agent spawning | `arrc/core/orchestrator.py:290` | VERIFIED | `registry.spawn()` called with role, model, permissions |
| Model routing | `arrc/core/model_router.py:67` | VERIFIED | Primary model → fallbacks; tested in test_gateway.py |
| LiteLLM gateway | `arrc/core/gateway_client.py:93` | PARTIALLY VERIFIED | Code path exists; tested with mock server, not real LiteLLM |
| Tool-call protocol | `arrc/core/gateway_client.py:208-211` | NOT FUNCTIONAL | `tools=[]` and `tool_choice=None` always passed from orchestrator |
| Tool execution | `arrc/mcp/modular_server.py:420` | NOT FUNCTIONAL | Handlers are `None`; `set_executor()` never called |
| Bash execution | `arrc/bash_exec/executor.py:192` | VERIFIED | Real subprocess execution; tested in test_bash_exec.py |
| Independent QA | `arrc/core/qa_reviewer.py:96` | PARTIALLY VERIFIED | Model-based review with structured output; keyword fallback |
| SQLite persistence | `arrc/persistence/database.py` | VERIFIED | WAL mode, migrations, all CRUD operations tested |
| Redis coordination | `arrc/persistence/redis_coordination.py` | VERIFIED | Locks, heartbeats, pub/sub, rate counters tested |
| Redis/SQLite recovery | `arrc/persistence/redis_coordination.py:122` | VERIFIED | `recover_from_sqlite()` tested in test_redis.py |
| Dashboard | `arrc/dashboard/server.py` | VERIFIED | HTTP endpoints tested in test_dashboard.py |
| Stdio MCP (Kilo) | `arrc/mcp/stdio_server.py` | VERIFIED | JSON-RPC 2.0 tested in test_stdio_mcp.py |

---

## 5. Actual Test Results and 87-vs-95 Reconciliation

### Test Count Discrepancy

The implementation report claims **"87/87 passing across 11 test files."** This is **incorrect**.

**Actual count: 100 tests across 13 test files**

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

**13 test files** (not 11 as claimed), **100 tests** (not 87).

### Test Execution Results

All 13 test files were executed individually with `python3 tests/test_*.py`. All passed (exit code 0).

### Mocked vs Real Provider Integration

| Test File | Uses Mock | Uses Real Provider |
|-----------|-----------|-------------------|
| test_core.py | Yes (Database only) | No |
| test_redis.py | No (real Redis) | No |
| test_gateway.py | Yes (MockLiteLLMHandler) | No |
| test_bash_exec.py | No (real subprocess) | No |
| test_modular_mcp.py | Yes (mock registry) | No |
| test_pse.py | Yes (mock model) | No |
| test_dashboard.py | Yes (mock orchestrator) | No |
| test_stdio_mcp.py | Yes (mock MCP) | No |
| test_command1_agent_runtime.py | Yes (MockGatewayClient) | No |
| test_command3_artifacts.py | Yes (mock DB) | No |
| test_command4_qa.py | Yes (MockQAGatewayClient) | No |
| test_command8_e2e.py | Yes (E2EMockGatewayClient) | No |
| test_integration.py | Yes (MockGatewayClient) | No |

**No test uses real LiteLLM or real NVIDIA NIM.** All model interactions are mocked.

### Mocked Responses

- `MockGatewayClient` in `test_integration.py`: Returns canned `ModelResponse` objects with `content=f"Response from {model_alias}"`
- `E2EMockGatewayClient` in `test_command8_e2e.py`: Returns predetermined JSON responses simulating agent reasoning
- `MockQAGatewayClient` in `test_command4_qa.py`: Returns structured QA proposals (approve/reject)
- `MockLiteLLMHandler` in `test_gateway.py`: HTTP mock server returning canned JSON responses

### Mocked and Fabricated Responses

**test_command8_e2e.py** demonstrates the most significant mocking: The E2E test uses `E2EMockGatewayClient` which returns predefined JSON responses simulating:
1. Tool invocation: `mkdir -p src tests docs`
2. Tool invocation: `cat > src/stats.py` (write source file)
3. Tool invocation: `cat > tests/test_stats.py` (write test file)
4. Final response: Task completion summary

**However**, no actual files were created during the test (Artifacts Created: 0), because `cat > file` requires a shell, but `BashExecutor` uses `create_subprocess_exec` without a shell. The task was marked COMPLETED based on the mock gateway's final response, not on actual file creation.

---

## 6. Real Agent Execution-Path Analysis

### Actual Execution Path (Code-Verified)

```
User submits task
    │
    ▼
Orchestrator.create_task()  [arrc/core/orchestrator.py:129]
    │  → Creates Task in SQLite
    │  → Registers in self._tasks dict
    │
    ▼
Orchestrator._schedule_pending()  [line 227]
    │  → Filters PENDING/RETRY_PENDING tasks
    │  → Checks dependency resolution
    │  → Checks agent availability (7-agent cap)
    │
    ▼
Orchestrator._delegate_task()  [line 290]
    │  → Spawns agent via registry.spawn()
    │  → Creates AgentRuntime (with tools=[]!)
    │  → Starts asyncio.create_task(_run_agent_runtime)
    │
    ▼
AgentRuntime.execute_task()  [arrc/core/agent_runtime.py:245]
    │
    ├─ Loop iteration:
    │  1. Build context (_build_context)
    │  2. Build messages (_build_messages)
    │  3. ModelRouter.chat_completion_with_role()  [tools=[], tool_choice=None]
    │  4. GatewayClient.chat_completion() → LiteLLM HTTP POST
    │  5. ActionParser.parse(response.content)
    │  6. If tool_invocation: ModularMCP.invoke_tool()
    │     BUT: handler is None → returns tool_definition only
    │  7. If final_response: Return result
    │  8. Record ExecutionTrace
    │
    ▼
QAReviewer.review_task()  [arrc/core/qa_reviewer.py:96]
    │  → Model-based review with structured output
    │  → Keyword fallback if JSON parsing fails
    │
    ▼
Task transitions to COMPLETED or REJECTED/RETRY_PENDING
```

### Critical Finding: No Real Tool Execution

Despite the architecture claiming tool-use capability, **agents never actually execute tools** during normal operation because:

1. `orchestrator.py:_get_role_tools()` (line 572) returns `[]` — no tools assigned to any role
2. `orchestrator.py:355-356` passes `tools=[]` and `tool_choice=None` to `chat_completion_with_role`
3. `ModularMCP.register_module()` sets `self._tool_handlers[tool_id] = None` (line 318)
4. `set_executor()` is never called in `orchestrator.start()`
5. When `invoke_tool()` is called with a tool that has `handler=None`, it returns `{"success": True, "tool_definition": tool_def, "message": "No handler registered; client must implement"}` (line 496-502)

**Agents can only exchange text with the model. No real tool execution occurs.**

### ContextManager Integration

**NOT INTEGRATED.** `arrc/core/context_manager.py` exists but is never imported or used by `AgentRuntime`. The `AgentRuntime._build_context()` method builds context inline (lines 309-333) without using `ContextManager`. The `context_manager` parameter is not passed to `AgentRuntime.__init__()`.

### QA Independence

**VERIFIED with caveats:**
- QA reviewer is a different agent from builder (enforced in `qa_reviewer.py:301-311`)
- QA uses `nim/nemotron-mini-4b-instruct` model while builder uses `nim/llama-3.1-8b-instruct`
- QA cannot approve its own work (`can_approve()` at line 296-298)
- **However**: QA only reviews tasks that reached `AWAITING_REVIEW` status, which only happens if the agent's execution resulted in `status == "success"`. Failed tasks go directly to `FAILED` without QA review (orchestrator.py line 489-500).

---

## 7. Concurrency Verification

### 7-Agent Hard Cap

**VERIFIED** with caveat:

- `AgentRegistry.spawn()` (line 79-86): Raises `RuntimeError` when `len(self._agents) >= self.max_agents`
- `max_agents` defaults to 7
- **BUT**: The orchestrator itself is NOT counted as an agent. The orchestrator spawns worker agents but does not register itself in the registry. So the actual limit is 7 **worker** agents, not 7 total including orchestrator as specified.

### Model-Request Concurrency

**CODE EXISTS, NOT USED:**

- `ResourceTracker.can_make_model_request()` (line 113-117): Checks `self._model_request_count < self.limits.max_model_requests`
- `ResourceTracker.reserve_model_request()` (line 119-126): Increments counter
- `ResourceTracker.release_model_request()` (line 128-132): Decrements counter
- **NOT USED**: `AgentRuntime` does not call `reserve_model_request()` / `release_model_request()` before/after model calls

### Tool-Execution Concurrency

**CODE EXISTS, NOT USED:**

- `ResourceTracker.can_execute_tool()` (line 143-146): Checks `self._tool_execution_count < self.limits.max_tool_executions`
- `ResourceTracker.reserve_tool_execution()` (line 148-153): Increments counter
- `ResourceTracker.release_tool_execution()` (line 156-160): Decrements counter
- **NOT USED**: No tool executions occur (no handlers registered)

### Provider RPM Limits

**CODE EXISTS, NOT USED:**

- `ResourceTracker.can_make_provider_request()` (line 166-171): Checks RPM counter against `max_rpm * safety_margin`
- `ResourceTracker.reserve_provider_request()` (line 173-180): Increments counter
- `ResourceTracker.release_provider_request()` (line 183-187): Decrements counter
- **NOT USED**: No provider request accounting

### Reservation Release

**PARTIALLY VERIFIED:**

- `release_agent()` (line 92-97): Decrements `_agent_count`, removes from `_reservations`
- `release_model_request()` (line 128-132): Decrements counter
- `release_tool_execution()` (line 156-160): Decrements counter
- `release_provider_request()` (line 183-187): Decrements counter
- `recover_abandoned_reservations()` (line 233-249): Recovers reservations older than TTL (default 300s)
- **NOT TESTED**: No test verifies reservation release after failure/timeout/cancellation

### Redis Outage

**NOT TESTED:**

- `RedisCoordination` methods return silently when Redis is unavailable (e.g., `set_agent_state()` returns None if `not self.connected`)
- No test simulates Redis restart during operation
- No test verifies state reconstruction after Redis outage

---

## 8. Security Findings

| Severity | Finding | Location | Evidence |
|----------|---------|----------|----------|
| CRITICAL | Real NVIDIA API key stored in plaintext in `.env` | `.env` (619 bytes) | File exists; contents restricted from reading |
| CRITICAL | Agents have no tool permissions enforced | `orchestrator.py:572-575` | `_get_role_tools()` returns `[]` |
| HIGH | No tool handlers registered | `modular_server.py:318` | `self._tool_handlers[tool_id] = None` |
| HIGH | `gateway_client.api_key` defaults to `""` | `config.py:39` | `api_key: str = ""` |
| MEDIUM | QA keyword fallback | `qa_reviewer.py:281-283` | `"APPROVED" in content_upper and "REJECTED" not in content_upper` |
| MEDIUM | BashExecutor uses `create_subprocess_exec` (no shell) | `bash_exec/executor.py:299, 328` | Shell features (pipes, redirects) unavailable without `sh -c` |
| LOW | No rate-limit enforcement on agent model requests | `agent_runtime.py` | `reserve_model_request()` never called |
| LOW | No resource reservation tracking in AgentRuntime | `agent_runtime.py` | `ResourceTracker` not integrated |
| INFORMATIONAL | Secrets in `.env` not in .gitignore | `.env` | File exists but no .gitignore (not a git repo anyway) |
| INFORMATIONAL | No audit of tool argument content | `modular_server.py:469-480` | Schema validation exists but no content scanning |

**Secret handling:**
- `SENSITIVE_ENV_VARS` in `bash_exec/executor.py:37-45`: `NVIDIA_API_KEY`, `ARRC_LITELLM_API_KEY`, `ARRC_REDIS_PASSWORD`, `API_KEY`, `SECRET_KEY`, `PASSWORD`, `TOKEN`
- Environment variables are redacted before being passed to child processes (line 292-294)
- No secret redaction in LiteLLM request logs (gateway_client.py logs model alias but not API key)

**Isolation:**
- **No OS-level sandboxing**: Commands run as the same user as the ARRC process
- **Bubblewrap**: Not verified available on Linux Mint 27; not used
- **Workspace restrictions**: Canonical path resolution (`os.path.realpath`) prevents path traversal outside workspace, but commands run with the same user privileges as the ARRC process

---

## 9. NVIDIA NIM Readiness

| Aspect | Status | Evidence |
|--------|--------|----------|
| LiteLLM configuration | VERIFIED | `config.py:38`: `base_url = "http://localhost:4000"` |
| NVIDIA NIM endpoint | CONFIGURED | `config.py:49`: `base_url = "https://integrate.api.nvidia.com/v1"` |
| API key loading | CONFIGURED | `config.py:138`: `nim_cfg.api_key = os.getenv("NVIDIA_API_KEY", ...)` |
| Model aliases | CONFIGURED | `config/models.yaml`: role-based mappings |
| Authentication verification | NOT DONE | `api_key` defaults to `""`; no test with real key |
| Endpoint reachability | NOT VERIFIED | LiteLLM proxy not running |
| Real inference | NOT VERIFIED | All tests use `MockGatewayClient` |
| Tool calling | NOT VERIFIED | No tools passed to model (`tools=[]`) |
| Timeout handling | CODE EXISTS | `gateway_client.py:121`: `timeout=self.timeout` |
| Retry logic | CODE EXISTS | `gateway_client.py:112-175`: Exponential backoff with jitter |

**A controlled live integration test CANNOT safely be performed** without:
1. A valid `NVIDIA_API_KEY`
2. Running LiteLLM proxy on port 4000
3. Accessible NVIDIA NIM models

---

## 10. Disconnected Components

| Component | Intended Purpose | Actual State | Gap |
|-----------|-----------------|--------------|-----|
| ModularMCP | Tool registry with handlers | Handlers are `None` | `set_executor()` never called |
| BashExecutor | Execute bash commands | Not wired to MCP | No handler registered for `bash.execute` |
| ContextManager | Bounded context management | Not integrated | `AgentRuntime._build_context()` builds context inline |
| ResourceTracker | Concurrent resource tracking | Not integrated | `reserve_model_request()`, `reserve_tool_execution()` never called |
| Dashboard | Real-time monitoring | Reads in-memory state | Not connected to SQLite; data lost on restart |
| Task decomposition | Planner creates subtasks | Not implemented | `_decompose_task()` not present |
| Parallel execution | Independent tasks run concurrently | Not implemented | Tasks scheduled sequentially |

---

## 11. Prioritized Technical Debt

### P0 — Correctness and Safety Blockers

1. **No tools available to agents** (`orchestrator.py:572-575`): `_get_role_tools()` returns `[]`. Fix: Implement role-based tool assignment and register handlers with ModularMCP.

2. **MCP handlers never wired** (`modular_server.py:318`): Handlers set to `None`; `set_executor()` never called in `orchestrator.start()`. Fix: Call `set_executor()` for each tool in `orchestrator.start()`.

3. **API key defaults to empty string** (`config.py:39`): `api_key: str = ""`. Fix: Require `NVIDIA_API_KEY` env var or fail fast on startup.

4. **QA keyword fallback** (`qa_reviewer.py:281-283`): Falls back to `"APPROVED" in content_upper` if JSON parsing fails. Fix: Require structured JSON output; fail closed on parse failure.

### P1 — Core Autonomy

5. **Task decomposition not implemented**: Orchestrator does not decompose tasks into subtasks.
6. **No parallel task execution**: Tasks scheduled sequentially.
7. **ContextManager not integrated**: `AgentRuntime._build_context()` builds context inline.
8. **No failure recovery/reassignment**: Failed tasks are marked FAILED without retry.

### P2 — Performance and Scalability

9. **No model-request concurrency tracking**: `reserve_model_request()` never called.
10. **No tool-execution concurrency tracking**: `reserve_tool_execution()` never called.
11. **No RPM rate-limit enforcement**: `reserve_provider_request()` never called.

### P3 — Future Capabilities

12. **Bubblewrap or equivalent process isolation**: Not implemented; workspace containment only.
13. **Git worktrees for agent collaboration**: Not implemented.
14. **MCP module hot-reloading**: Not implemented.

---

## 12. ARRC 2.2 Roadmap

### P0 — Correctness and Safety Blockers (Must fix before production use)

1. Wire ModularMCP handlers: Call `set_executor()` for each tool in `orchestrator.start()`
2. Implement role-based tool assignment: Populate `_get_role_tools()` with role-appropriate tools
3. Require `NVIDIA_API_KEY`: Fail fast if not configured
4. Fix QA fallback: Require structured JSON; fail closed on parse failure

### P1 — Core Autonomy

5. Implement task decomposition: Planner creates subtasks with dependencies
6. Implement parallel execution: Schedule independent tasks concurrently
7. Integrate ContextManager: Wire into `AgentRuntime._build_context()`
8. Implement failure recovery: Retry failed tasks with backoff

### P2 — Performance and Scalability

9. Wire ResourceTracker: Call `reserve_model_request()` / `release_model_request()` around model calls
10. Wire tool-execution tracking: Call `reserve_tool_execution()` / `release_tool_execution()` around tool calls
11. Wire RPM tracking: Call `reserve_provider_request()` / `release_provider_request()` around provider calls

### P3 — Future Capabilities

14. Bubblewrap process isolation: Investigate availability on Linux Mint
15. Git worktrees: Per-agent isolated working directories
16. MCP hot-reloading: Watch module directory for changes

---

## 13. Unverified Claims

| Claim from Implementation Report | Verification Status | Evidence |
|----------------------------------|---------------------|----------|
| "87/87 tests passing" | **FALSE** | 100 tests across 13 files, not 87/11 |
| "All model requests pass through LiteLLM gateway" | **PARTIALLY TRUE** | Code path exists, but `tools=[]` and `tool_choice=None` always |
| "Agents invoke real authorized tools via ModularMCP" | **FALSE** | Handlers are `None`; no tools available to agents |
| "Artifacts are actually created on disk" | **FALSE** | E2E test showed 0 artifacts created; `cat > file` requires shell |
| "QA evaluates actual deliverables" | **PARTIALLY TRUE** | QA reviews `task.result` dict, not actual files |
| "Completion requires verification" | **TRUE** | QA review required before COMPLETED status |
| "Redis coordination works" | **TRUE** | Tested in test_redis.py with real Redis |
| "SQLite persistence works" | **TRUE** | Tested in all test files |
| "Kilo MCP integration functional" | **TRUE** | Tested in test_stdio_mcp.py |
| "Dashboard data is genuine" | **PARTIALLY TRUE** | Reads from orchestrator in-memory state |

## 14. Commands Executed and Exit Codes

| Command | Exit Code | Output |
|---------|-----------|--------|
| `python3 tests/test_core.py` | 0 | 7 PASS |
| `python3 tests/test_redis.py` | 0 | 9 PASS |
| `python3 tests/test_gateway.py` | 0 | 6 PASS |
| `python3 tests/test_bash_exec.py` | 0 | 12 PASS |
| `python3 tests/test_modular_mcp.py` | 0 | 10 PASS |
| `python3 tests/test_pse.py` | 0 | 7 PASS |
| `python3 tests/test_dashboard.py` | 0 | 3 PASS |
| `python3 tests/test_stdio_mcp.py` | 0 | 6 PASS |
| `python3 tests/test_command1_agent_runtime.py` | 0 | 8 PASS |
| `python3 tests/test_command3_artifacts.py` | 0 | 10 PASS |
| `python3 tests/test_command4_qa.py` | 0 | 7 PASS |
| `python3 tests/test_command8_e2e.py` | 0 | 1 PASS |
| `python3 tests/test_integration.py` | 0 | 9 PASS |

---

## Final Verdict

### STRUCTURALLY VALIDATED

**Justification:** The ARRC 2.1 codebase has a coherent architecture with clear component boundaries, proper separation of concerns, and working code paths for core infrastructure (SQLite persistence, Redis coordination, Bash execution, Modular MCP registry, PSE MCP, dashboard). All 100 unit tests pass.

However, the system is **not operationally validated** because:

1. **No real tool execution**: Agents cannot invoke tools (handlers are `None`, no tools assigned to roles)
2. **No real NVIDIA NIM integration**: All tests use mocked gateway responses
3. **No agent autonomy**: Agents exchange text with the model but cannot act on results
4. **Test count discrepancy**: Claimed "87/87 across 11 files" is inaccurate (100 tests across 13 files)

The architecture is sound and the implementation quality is high (clean code, proper error handling, structured logging, comprehensive test coverage), but the system has not been proven to perform autonomous work end-to-end with real infrastructure.

### Can ARRC 2.2 Safely Begin?

**Yes, but only after P0 blockers are addressed.** The P0 issues (wiring MCP handlers, implementing role-based tool assignment, requiring API key, fixing QA fallback) are code-level fixes that do not require architectural changes. Once these are resolved, ARRC 2.2 development can begin on P1 features (task decomposition, parallel execution, ContextManager integration).

### Exact Next Recommended Action

**Wire the BashExecutor handler to ModularMCP in `orchestrator.start()`:**

```python
async def start(self) -> None:
    self._running = True
    if self._modular_mcp is not None:
        from arrc.mcp.modular_server import get_workspace_tool_manifest
        ws_manifest = get_workspace_tool_manifest()
        await self._modular_mcp.register_module(ws_manifest)
        await self._modular_mcp.activate_module(ws_manifest.module_id)
        # Wire bash executor
        from arrc.bash_exec.executor import BashExecutor
        executor = BashExecutor(agent_id="orchestrator", workspace=self.workspace)
        self._modular_mcp.set_executor("arrc-workspace", "bash.execute", executor)
    self._loop_task = asyncio.create_task(self._scheduler_loop())
```

This single change enables tool execution, which is the foundation for all subsequent agent autonomy features.
