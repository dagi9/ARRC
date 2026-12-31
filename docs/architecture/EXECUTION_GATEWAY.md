# Execution Gateway (ACTIS)

**Project:** swarm_gateway (ARRC)
**Subsystem:** ACTIS — execution gateway
**Status:** Implemented (NG2 Prompt 2)

## 1. Purpose

The execution gateway is the central security boundary for all ACTIS-managed
tool execution. No agent-accessible tool execution may bypass it.

## 2. Execution Sequence

```
identify agent → resolve tool → validate input → validate capability
→ check permissions → check resources → validate workspace scope
→ execute approved handler → validate output → record evidence
```

No step is skipped. The gateway returns a structured `ExecutionResult` with
a `GatewayDecision` (allowed/denied/blocked/conditional); it never raises
for expected failure modes.

## 3. Enforcement Steps

| Step | Mechanism | Authoritative source |
|---|---|---|
| Tool resolution | Capability/Tool registry | ACTIS registry |
| Input validation | JSON Schema subset | Tool `input_schema` |
| Capability validation | Capability lifecycle + tool mapping | ACTIS registry |
| Permission check | `PermissionService.is_tool_allowed()` | PermissionService (live) |
| Resource check | `ResourceGovernor.admit()` / `reserve_tool_execution()` | ResourceGovernor (live) |
| Workspace scope | Path containment check | ACTIS gateway |
| Handler execution | Trusted handler registry or ModularMCP | ACTIS / ModularMCP |
| Output validation | JSON Schema subset + size bound | Tool `output_schema` |
| Evidence recording | `ExecutionResult.evidence` + observability | ACTIS + EventRecorder |

## 4. Security Properties (verified at runtime)

- Permission checks are server-side; caller-supplied permissions never trusted.
- ResourceGovernor remains authoritative; agents cannot bypass it.
- Non-idempotent operations carry `retryable=false`; no blind retry.
- Tool inputs/outputs validated against schemas; oversized payloads rejected.
- Secrets never logged (SENSITIVE_ENV_VARS redaction via existing BashExecutor/ModularMCP).

## 5. Integration

- `ExecutionGateway.execute(request)` is the single entry point.
- `ACTISRuntimeAdapter` wires it to the existing `AgentRuntime`.
- ModularMCP is used as a fallback execution handler (not replaced).
