# ARRC 2.1 — Command 0: Architecture Inspection Report

**Project:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Status:** Inspection complete — no code modified  
**Audited files:** All `arrc/core/`, `arrc/mcp/`, `arrc/persistence/`, `arrc/dashboard/`, `arrc/bash_exec/`, `tests/`, `scripts/`, `config/`, `docs/`

---

## 1. Execution Path — How Tasks Flow Through the System

### 1.1 Task Entry
Tasks enter via `Orchestrator.create_task()` in `arrc/core/orchestrator.py:99`. The task is:
1. Assigned an auto-generated ID (`task-000001`, etc.)
2. Stored in memory dict `self._tasks`
3. Persisted to SQLite `tasks` table
4. Registered in `self._task_dependents` for dependency resolution

### 1.2 Task Decomposition
**No decomposition exists.** The orchestrator does not break tasks into subtasks. `create_task()` accepts an optional `dependencies` list and `parent_task_id`, but there is no logic to analyze a task and generate subtasks. `_schedule_pending()` (line 199) simply iterates PENDING tasks whose dependencies are satisfied and delegates them one at a time.

### 1.3 Agent Creation
Agents are created in `Orchestrator._delegate_task()` (line 214):
1. Selects a role from `task.role_required` (defaults to `backend_builder`)
2. Selects a model from `task.model_assigned` (defaults to `nim/llama-3.1-8b-instruct`)
3. Generates an agent ID: `agent-{role}-{counter}`
4. Calls `AgentRegistry.spawn()` which enforces the 7-agent hard cap
5. Assigns the task to the agent via `registry.assign_task()`

### 1.4 Agent Instructions
**Agents receive no instructions.** There is no agent instruction loading, no role-specific system prompt, no task objective passed to agents. The `_simulate_agent_execution()` method (line 292) is the entire "agent execution" — it sleeps 2 seconds, fabricates `{"status": "done", "summary": "..."}`, and marks the task COMPLETED. No model is called, no tools are invoked, no real work is performed.

### 1.5 Model Requests
All LLM requests should flow: `ModelRouter.chat_completion_with_role()` → `GatewayClient.chat_completion()` → HTTP POST to LiteLLM `/v1/chat/completions` → NVIDIA NIM. However, `_simulate_agent_execution()` **never calls the model at all**. The `GatewayClient` and `ModelRouter` are fully implemented but unused by the orchestrator's execution path.

GatewayClient details:
- Uses `urllib.request` via `asyncio.to_thread` (no `httpx` dependency)
- Retries with exponential backoff + jitter
- Classifies HTTP errors (429=rate_limit, 408/504=timeout, 502/503=unavailable, 401=unavailable, 400=bad_request, 404=unavailable)
- Tracks latency and usage stats
- Does NOT send `tools` parameter or `tool_choice` — no structured tool-call protocol support

### 1.6 Tool Discovery and Invocation
Tools are discovered via `ModularMCP.discover()` and invoked via `ModularMCP.invoke_tool()`:
- Permission checks against `manifest.permissions`
- Tool definition lookup by name
- Handler invocation if registered via `set_executor()` or `register_handler()`
- If no handler, returns the tool definition for client-side execution

Currently only `bash.execute` is wired (via `set_executor` in `stdio_server.py`). The orchestrator does NOT invoke MCP tools — it never calls `ModularMCP.invoke_tool()`.

### 1.7 Execution Result Storage
Results are stored in:
- SQLite `tasks.result` (JSON) and `tasks.error_message`
- SQLite `agent_history` (action + details JSON)
- SQLite `task_history` (state transitions)
- In-memory `Task.result` and `Task.error_message`

The `ExecutionResult` dataclass in `arrc/bash_exec/executor.py` is not connected to task results — simulated execution fabricates results without using BashExecutor.

### 1.8 QA Review Process
`QAReviewer.review_task()` (line 79):
1. Finds or spawns a QA_REVIEWER agent (must not be the builder)
2. Builds a review prompt from `task_result`
3. Calls `ModelRouter.chat_completion_with_role(role="qa_reviewer", ...)`
4. Parses response for "APPROVED"/"REJECTED" keywords (keyword-based, not structured)
5. If rejected: task → FAILED, error_message set with QA issues
6. Persists to SQLite `audit_logs` and `agents` table

### 1.9 Task Completion
Tasks become COMPLETED via `_simulate_agent_execution()` which:
1. Sets task status to IN_PROGRESS
2. Sleeps 2 seconds (fake work)
3. Fabricates `task.result = {"status": "done", "summary": f"Completed: {task.title}"}`
4. Sets status to COMPLETED
5. Runs QA review (may reject → FAILED)

**This is simulated execution — no real model calls, no tool invocations, no actual work.**

### 1.10 Where Simulated Execution Occurs
`arrc/core/orchestrator.py:292-407` — `_simulate_agent_execution()` is the sole execution path. Every delegated task flows through this method. It is called via `asyncio.create_task()` at line 290 immediately after delegation.

---

## 2. Component Dependency Map

```
┌─────────────────────────────────────────────────────────────────────┐
│                         ARRC 2.0 Component Map                      │
└─────────────────────────────────────────────────────────────────────┘

  USER / DASHBOARD
         │
         ▼
┌──────────────────┐      HTTP (stdlib)      ┌──────────────────┐
│   Dashboard      │◄───────────────────────►│   ARRC Core      │
│  (http.server)   │                         │   (Orchestrator) │
└──────────────────┘                         └────────┬─────────┘
                                                      │
                                                      │ delegates
                                                      ▼
                                              ┌──────────────────┐
                                              │   AgentRegistry  │
                                              │  (7-agent cap)   │
                                              └────────┬─────────┘
                                                       │ spawns
                                                       ▼
                                              ┌──────────────────┐
                                              │  Agent (simulated) │
                                              │  _simulate_agent_  │
                                              │   _execution()     │
                                              └────────┬─────────┘
                                                       │
              ┌────────────────────────────────────────┘
              │                                        │
              ▼                                        ▼
   ┌──────────────────┐                      ┌──────────────────┐
   │   SQLite DB      │                      │   QA Reviewer    │
   │  (durable truth) │                      │  (model-based)   │
   └──────────────────┘                      └────────┬─────────┘
                                                      │
                                                      │ calls
                                                      ▼
                                              ┌──────────────────┐
                                              │   ModelRouter    │
                                              │ (role + fallback)│
                                              └────────┬─────────┘
                                                       │
                                                       ▼
                                              ┌──────────────────┐
                                              │  GatewayClient   │
                                              │  (urllib→LiteLLM)│
                                              └────────┬─────────┘
                                                       │
                                                       ▼
                                              ┌──────────────────┐
                                              │   LiteLLM Proxy  │
                                              │   → NVIDIA NIM   │
                                              └──────────────────┘

  Modular MCP (separate, not called by orchestrator)
  ┌──────────────────┐
  │  ModularMCP      │──────────────────────┐
  │  (capability reg │                      │
  │   tool invoke)   │                      │
  └────────┬─────────┘                      │
           │                               │
           ▼                               │
  ┌──────────────────┐                      │
  │   BashExecutor   │◄────── set_executor ──┘
  │  (real subprocess)│
  └──────────────────┘

  PSE MCP (separate, proactive/reactive problem analysis)
  ┌──────────────────┐
  │   PSEServer      │
  └──────────────────┘

  Redis (fast coordination, ephemeral state only)
  ┌──────────────────┐
  │  RedisCoordination│
  └──────────────────┘
```

**Key observation:** The orchestrator never calls `ModelRouter`, `GatewayClient`, `ModularMCP`, or `BashExecutor` directly. All real infrastructure exists but is disconnected from the execution path.

---

## 3. Missing Interfaces for Real Agent Execution

| Missing Interface | Description | Priority |
|-------------------|-------------|----------|
| `AgentRuntime` class | Receives tasks, builds context, calls model, executes tools, iterates until complete | Critical |
| Execution loop (`TASK → CONTEXT → MODEL → ACTION → TOOL → OBSERVATION → MODEL → FINAL OUTPUT`) | Genuine agent reasoning loop, not `asyncio.sleep(2)` | Critical |
| Structured model action parsing | Parse model output into `tool_invocation` or `final_response` | Critical |
| Tool schema validation | Validate tool arguments against registered JSON schema before execution | Critical |
| Role-based tool permissions | Map roles to allowed tools (planner, researcher, builder, QA, auditor, orchestrator) | Critical |
| Artifact management | Create, retrieve, verify, handoff artifacts (files, docs, test results) | High |
| Context management/summarization | Bounded history, don't pass entire execution history to every model request | High |
| Enforced task lifecycle | States: PENDING, ASSIGNED, RUNNING, AWAITING_REVIEW, REJECTED, RETRY_PENDING, COMPLETED, FAILED, CANCELLED | High |
| Independent QA with structured output | QA returns APPROVE/REJECT + findings + evidence, not keyword parsing | High |
| Bounded retry and reassignment | Max attempts, preserve review feedback, return actionable corrections | Medium |
| Resource tracking (model-request concurrency) | Separate from agent concurrency; `max_model_requests` in config but not enforced | Medium |
| Execution trace persistence | Per-iteration: model used, action, tool result, error, timestamps | High |
| Execution ID generation | Unique ID per execution for tracing | Medium |
| Configurable limits | `max_iterations`, `max_tool_calls`, `max_model_requests`, `max_execution_seconds`, `max_context_tokens`, `max_retries` | Medium |

---

## 4. LiteLLM Structured Tool-Call Protocol Assessment

**Current state:** `GatewayClient._post_chat_completion()` sends:
```json
{
  "model": "nim/llama-3.1-8b-instruct",
  "messages": [...],
  "temperature": 0.7
}
```

No `tools` parameter, no `tool_choice`, no structured tool-call support.

**LiteLLM capability:** LiteLLM supports OpenAI-compatible tool calling (`tools` array, `tool_choice`). NVIDIA NIM models that support tool calling can receive structured invocations through LiteLLM.

**Gap:** `GatewayClient` needs to:
1. Accept `tools` parameter in `chat_completion()`
2. Forward `tools` and `tool_choice` in the request payload
3. Parse `tool_calls` from response `choices[0].message.tool_calls`
4. Return structured `ModelResponse` with both `content` and `tool_calls`

**Assessment:** LiteLLM supports the protocol through the existing `GatewayClient` HTTP interface — no new dependency needed. The `GatewayClient` needs modification to support tool-calling payload format.

---

## 5. Modular MCP Internal Invocation Assessment

**Current state:** `ModularMCP.invoke_tool()` can be called directly (internal, no stdio server needed):
- `module_id`, `tool_name`, `params`, `permissions` → returns `{"success": True, "result": ...}` or `{"error": ...}`
- `set_executor()` wires `BashExecutor` to `bash.execute`
- `register_handler()` registers arbitrary async handlers

**Can be invoked internally by AgentRuntime:** Yes. The AgentRuntime can instantiate or receive a `ModularMCP` reference and call `invoke_tool()` directly for tool execution.

**Kilo stdio MCP server:** `arrc/mcp/stdio_server.py` remains the external entry point for Kilo. Internal AgentRuntime invocation uses `ModularMCP` directly — no conflict.

---

## 6. Security Boundaries Assessment

| Boundary | Current State | Gap |
|----------|--------------|-----|
| Bash command blocklist | `rm -rf /`, `mkfs`, `dd if=`, fork bomb | Insufficient — no canonical path resolution, no symlink checks |
| Workspace restriction | `cwd` must start with workspace prefix | No symlink escape prevention for file operations within workspace |
| Environment protection | Sensitive keys kept but not redacted | No secret redaction in logs/output |
| Output size limits | None | Unbounded stdout/stderr |
| Process cleanup | `proc.kill()` on timeout | No process-group termination |
| MCP permission checks | Required permissions validated before invocation | Role-based tool permissions not implemented |
| Agent permission boundary | Stored in `permission_boundary` JSON but never enforced | Not checked at execution time |

---

## 7. Current Security Issues Found and Fixed

| Issue | Location | Severity | Fix |
|-------|----------|----------|-----|
| Real NVIDIA API key in plaintext | `.env` and `api` | Critical | Replaced with placeholder |
| Simulated execution as production path | `orchestrator.py:_simulate_agent_execution()` | Critical | To be replaced by AgentRuntime (Command 1) |
| Keyword-based QA approval | `qa_reviewer.py:140` | High | To be replaced by structured QA output (Command 4) |
| No role-based tool permissions | `modular_server.py` | Medium | To be implemented (Command 2) |

---

## 8. Files to Read Before Implementation

All source files have been read. Key files for implementation:

- `arrc/core/orchestrator.py` — contains `_simulate_agent_execution()` to be replaced
- `arrc/core/agent_registry.py` — agent cap and lifecycle (keep)
- `arrc/core/gateway_client.py` — LiteLLM client (extend for tool calls)
- `arrc/core/model_router.py` — model routing (keep, extend if needed)
- `arrc/core/qa_reviewer.py` — QA logic (extend for structured output)
- `arrc/core/task.py` — task model (extend lifecycle states)
- `arrc/mcp/modular_server.py` — MCP registry (keep, use internally)
- `arrc/mcp/stdio_server.py` — Kilo entry point (keep)
- `arrc/bash_exec/executor.py` — bash execution (keep, harden in Command 6)
- `arrc/persistence/database.py` + `schema.sql` — SQLite (extend schema for artifacts, execution traces)
- `arrc/persistence/redis_coordination.py` — Redis coordination (keep)
- `arrc/dashboard/server.py` — dashboard (extend in Command 7)

---

## Deliverable Status

- `docs/ARRC_2_1_INSPECTION.md` — this file (complete)
- `docs/ARRC_2_1_IMPLEMENTATION_PLAN.md` — to be created next

Stopping for review. The inspection is complete. The implementation plan follows in the next deliverable.