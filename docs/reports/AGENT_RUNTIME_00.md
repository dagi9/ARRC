# ARRC 2.1 — Agent Runtime Documentation

## Overview

The AgentRuntime is the core execution engine for ARRC agents. It implements a
genuine model-driven execution loop:

```
TASK → CONTEXT → MODEL → ACTION → TOOL → OBSERVATION → MODEL → FINAL OUTPUT
```

## Architecture

### AgentRuntime Class

Located in `arrc/core/agent_runtime.py`.

Each agent gets its own AgentRuntime instance. The runtime:

1. Receives a task from the orchestrator
2. Builds context from task title, description, acceptance criteria
3. Requests model completion via LiteLLM gateway
4. Parses model response into structured action (tool_invocation or final_response)
5. If tool_invocation: validates, executes via ModularMCP, feeds result back
6. If final_response: returns the result
7. Repeats until termination condition met

## Execution Loop

```
async def execute_task(task, tools=None) -> ExecutionResult:
    while iterations < max_iterations:
        # Check cancellation, deadline, budget
        # Build messages from context
        # Request model response via ModelRouter
        # Parse response via ActionParser
        # If tool_invocation: execute via ModularMCP, feed result back
        # If final_response: return result
        # Track everything in ExecutionTrace
```

## Execution Limits

| Limit | Default | Description |
|-------|---------|-------------|
| max_iterations | 10 | Max reasoning iterations |
| max_tool_calls | 20 | Max tool invocations |
| max_model_requests | 30 | Max LLM requests |
| max_execution_seconds | 300 | Max wall-clock time |
| max_context_tokens | 8000 | Max context size |
| max_retries | 3 | Max model request retries |

## Execution Trace

Every iteration is recorded in `execution_traces` SQLite table:
- trace_id, execution_id, iteration
- agent_id, task_id, model_used
- request_metadata, action_requested
- tool_result, error_info
- start_timestamp, finish_timestamp
- final_status (running, success, failed, timed_out, cancelled, budget_exhausted)

## Test Coverage

All tests in `tests/test_command1_agent_runtime.py`:
- Real execution loop with mocked gateway
- Multiple reasoning iterations
- Final answer handling
- Iteration exhaustion
- Request exhaustion
- Timeout
- Cancellation
- Provider failure
- Invalid model response
- Repeated tool call prevention
- Execution trace persistence

## Status Values

- `success`: Task completed successfully
- `failed`: Execution failed permanently
- `timed_out`: Execution deadline exceeded
- `cancelled`: Task cancelled externally
- `budget_exhausted`: Iteration/request/tool budget exceeded