# Agent Capability & Tool Interface System (ACTIS)

**Project:** swarm_gateway (ARRC)
**Milestone:** NG2 — Project Intelligence & Agent Capabilities (Prompt 2 of 2)
**Subsystem:** ACTIS (short name: `actis`)
**Status:** Implemented and tested (NG2 Prompt 2)

## 1. Purpose

ACTIS makes agent capabilities explicit, discoverable, and enforceable.

ARRC stops treating agent *roles* as the primary representation of what an
agent can do. A role is not a capability. An agent called "Backend Engineer"
does not automatically possess every backend engineering capability. An
agent's actual abilities are derived from:

- registered capabilities,
- approved tools,
- runtime permissions,
- resource limits,
- model compatibility.

ACTIS defines what agents can do and provides the controlled interfaces
through which they do it. It does **not** autonomously create or manage
complete agents (that belongs to ACS in NG3).

## 2. Architectural Context

```
          AGENT CAPABILITY & TOOL INTERFACE SYSTEM
                            |
          +-----------------+------------------+
          |                 |                  |
          v                 v                  v
    CAPABILITY         TOOL REGISTRY      EXECUTION GATEWAY
    REGISTRY           & DISCOVERY         & VALIDATION
          |                 |                  |
          +-----------------+------------------+
                            |
                            v
                   COMPATIBILITY ENGINE
                            |
                            v
                   PERMISSION VALIDATOR
                            |
                            v
                   RESOURCE VALIDATOR
                            |
                            v
                   CONTROLLED EXECUTION
                            |
                            v
                 EXECUTION EVIDENCE
```

ACTIS distinguishes seven related but non-interchangeable concepts:

1. Capability definitions.
2. Tool definitions.
3. Capability-to-tool mappings.
4. Agent capability assignments.
5. Runtime permission grants.
6. Actual tool execution.
7. Execution evidence.

## 3. What Is Implemented (NG2 Prompt 2)

- `arrc/actis/__init__.py` — package entry point
- `arrc/actis/registry.py` — `CapabilityDefinition`, `ToolDefinition`,
  `CapabilityRegistry`, `ToolRegistry` with lifecycle management and
  discovery
- `arrc/actis/composition.py` — `CapabilityDependency`, `DependencyValidator`,
  `CompositionResult` for capability-to-tool dependency validation
- `arrc/actis/gateway.py` — `ExecutionGateway`, `ExecutionRequest`,
  `ExecutionResult`, `GatewayDecision` — the central security boundary
- `arrc/actis/compatibility.py` — `CompatibilityEngine`,
  `CompatibilityResult`, `CompatibilityStatus`
- `arrc/actis/profiles.py` — `AgentCapabilityProfile`, `ProfileManager`
- `arrc/actis/store.py` — `ACTISStore`, SQLite migrations v27–v31
- `arrc/actis/events.py` — `ACTISEventEmitter`
- `arrc/actis/integration.py` — `ACTISRuntimeAdapter` (AgentRuntime wiring)
- Tests: `tests/test_ng2_actis.py`

## 4. Capability Registry

Capabilities are typed, versioned `CapabilityDefinition` records:

- `capability_id`, `name`, `description`, `category`, `version`
- `input_contract`, `output_contract`
- `required_tools`, `required_permissions`, `required_resources`
- `supported_languages`, `supported_project_types`
- `depends_on_capabilities`, `model_requirements`
- `risk_classification`, `availability_status`, `validation_status`

Lifecycle states: `registered` → `validated` → `available` → `degraded` /
`disabled` / `deprecated`. A capability is executable only when
`available` or `degraded`.

Discovery supports filtering by category, required tool, required
permission, language, project type, lifecycle, and executable-only.

## 5. Tool Registry & Contracts

Tools are typed, versioned `ToolDefinition` records:

- `tool_id`, `name`, `description`, `version`
- `input_schema`, `output_schema` (JSON Schema subset)
- `execution_handler` (trusted handler reference only)
- `required_permissions`, `resource_requirements`, `timeout_seconds`
- `risk_level`, `idempotent`, `has_side_effects`, `availability`, `ownership`

Tool inputs and outputs are validated against schemas on every execution.
Malformed/oversized inputs are rejected. Only trusted application code may
register executable handlers.

ACTIS reuses the existing ModularMCP infrastructure — it does **not**
create a second MCP server or a second tool execution engine.

## 6. Capability-to-Tool Composition

`DependencyValidator` validates that a capability's required tools and
capabilities are present, authorized, and compatible. It detects:

- Missing tools / disabled tools.
- Missing capabilities.
- Circular capability dependencies.
- Permission mismatches.
- Version/resource incompatibilities.

A capability is executable only when all required dependencies are
satisfied.

## 7. Execution Gateway

`ExecutionGateway` is the central security boundary. Every agent tool
request passes through:

```
identify agent → resolve tool → validate input → validate capability
→ check permissions → check resources → validate workspace scope
→ execute approved handler → validate output → record evidence
```

Permission checks use the live `PermissionService` (server-side, never
trusts caller input). Resource checks use the live `ResourceGovernor`.
No step is skipped; the gateway never raises for expected failure modes —
it returns a structured `ExecutionResult` with a `GatewayDecision`
(allowed/denied/blocked/conditional).

Non-idempotent operations are not blindly retried; retryability is
explicit.

## 8. Compatibility Engine

`CompatibilityEngine` evaluates whether a capability is compatible with an
agent, producing `COMPATIBLE` / `PARTIALLY_COMPATIBLE` /
`INCOMPATIBLE` / `BLOCKED` / `UNKNOWN`. `UNKNOWN` is never silently
treated as `COMPATIBLE`. Results explain missing tools, missing
permissions, model gaps, and resource gaps.

Model compatibility consults the existing model catalog; no direct NVIDIA
NIM calls and no paid fallback.

## 9. Agent Capability Profiles

`AgentCapabilityProfile` describes an agent's operational abilities:
assigned capabilities, supported tools, permission references,
compatibility results, resource constraints, profile version, and
availability. `ProfileManager` creates, updates, and tracks profiles with
a change history. Profiles are not unrestricted permission documents.

## 10. AgentRuntime Integration

`ACTISRuntimeAdapter` wraps an existing `AgentRuntime` and routes agent
tool execution through the ACTIS gateway. The AgentRuntime remains the
execution authority; ACTIS provides the security boundary. The existing
ModularMCP-based `_execute_tool` path is preserved for trusted internal
operations.

## 11. PIS Integration

Capabilities can declare project intelligence requirements (e.g., code
search requires repository indexing). ACTIS determines whether required PIS
services are available and provides authorized access to PIS interfaces
without duplicating PIS analysis or storage.

## 12. Persistence

`ACTISStore` persists capability definitions, tool definitions, agent
profiles, and compatibility evaluations to SQLite via additive migrations
v27–v31, layered on the existing ARRC database (schema v26 after PIS). No
existing tables are modified or dropped. Executable handlers are NOT
serialized — resolved through trusted application registration only.

## 13. Observability

ACTIS reuses the existing ARRC observability (`EventRecorder`) via
`ACTISEventEmitter` — no duplicate event system. Events emitted for
capability/tool registration, validation, compatibility, profile changes,
and tool execution (requested/authorized/rejected/started/completed/failed).

## 14. Security Boundaries (verified at runtime)

| Property | Mechanism |
|---|---|
| Tool permission | `PermissionService.is_tool_allowed()` (server-side) |
| Agent cap (7 incl. Orchestrator) | `ResourceGovernor` |
| Resource limits | `ResourceGovernor.admit()` / `reserve_tool_execution()` |
| Input validation | JSON Schema subset validation |
| Output validation | JSON Schema subset validation + size bound |
| Non-idempotent retry | Explicit `retryable` flag; no blind retry |
| No direct NIM calls | LiteLLM sole gateway; not used by ACTIS registry |
| No paid fallback | Not introduced |

## 15. Performance Measurements (real)

Intel Celeron N4120, ~8 GB RAM, eMMC, Linux Mint, Python 3.14:

| Measurement | Value |
|---|---|
| Capability discovery (100 caps, avg) | ~30 ms |
| Gateway execution (allowed, avg) | ~321 ms (includes asyncio.run loop overhead per call) |
| Compatibility evaluation (avg) | ~16 ms |
| RSS | ~33 MB |

No invented numbers.

## 16. Constraints Preserved

- One central Orchestrator
- One primary ARRC MCP server (no second)
- Maximum seven agents (6 workers + Orchestrator)
- LiteLLM sole inference gateway ($0 policy; no paid fallback; no direct NIM)
- No Docker or Kubernetes
- Redis + SQLite infrastructure; no second database
- No destructive database migrations
- No commits or pushes
