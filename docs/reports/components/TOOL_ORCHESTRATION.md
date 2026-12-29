# ARRC 2.1 — Tool Orchestration Documentation

## Overview

ARRC 2.1 uses ModularMCP as the tool execution layer. All tool invocations go
through server-side authorization and schema validation.

## Capability Registry

Modules are registered with `CapabilityManifest` containing:
- module_id, version, description
- capabilities, tool_definitions (with JSON schemas)
- permissions, dependencies, resource_requirements
- compatibility, health_status

## Core Workspace Tools (R3)

Six built-in tools are available:

| Tool | Description | Input Schema |
|------|-------------|--------------|
| workspace.read_file | Read file within workspace | {path: string} |
| workspace.write_file | Write file within workspace | {path: string, content: string} |
| workspace.list_files | List directory contents | {path?: string} |
| workspace.search | Search files by glob pattern | {pattern: string, path?: string} |
| workspace.inspect_file | Get file metadata | {path: string} |
| bash.execute | Execute bash command | {command: string, args?: string[], cwd?: string, timeout?: number} |

## Tool Invocation Flow

```
Agent → Model → ActionParser → ModularMCP.invoke_tool()
                                          │
                            PermissionService (server-side)
                                          │
                            Schema validation
                                          │
                            BashExecutor (hardened)
                                          │
                            Result → Model (tool role message)
```

## Security (R1)

Permissions are resolved server-side:
1. Agent identity/role come from trusted runtime state
2. PermissionService resolves role-based allowlist
3. Authorization enforced inside `invoke_tool()` before execution
4. Agents cannot escalate their own permissions
5. Caller-supplied permissions are ignored

## OpenAI-Compatible Tool-Call Protocol (R2)

- Assistant tool-call messages preserved with IDs
- Tool-role responses returned with matching tool_call_id
- Multiple tool calls per model response supported
- Tool arguments validated against JSON schema
- Provider incompatibilities handled gracefully
- Not all NIM models support tool calling

## Test Coverage

All tests in `tests/test_modular_mcp.py`:
- Tool discovery
- Schema retrieval
- Valid tool invocation
- Invalid arguments rejected
- Unknown tool rejected
- Unauthorized tool rejected
- Module failure recovery
- Health monitoring
- SQLite persistence
