# CEFS Integration & MCP

**Project:** swarm_gateway (ARRC)
**Modules:** `arrc/cefs/events.py`, `arrc/cefs/integration_adapter.py`
**Modified:** `arrc/mcp/modular_server.py`

## Purpose

`CEFEventEmitter` emits CEFS lifecycle events through the existing observability
pipeline. `CEFOrchestratorAdapter` bridges CEFS to the Orchestrator without
usurping its execution authority. MCP exposes read-only CEFS tools.

## CEFEventEmitter

Emits lifecycle events through `EventRecorder`:
- `cefs.plan_created` — new verification plan created
- `cefs.gate_executed` — quality gate executed
- `cefs.evidence_saved` — evidence persisted
- `cefs.failure_classified` — failure classified
- `cefs.feedback_sent` — feedback message sent to agent
- `cefs.remediation_attempted` — remediation attempt started
- `cefs.verification_completed` — verification plan completed

Events flow through `EventEnvelope` → `EventRecorder` → SQLite observability.

## CEFOrchestratorAdapter

Bridges CEFS to `Orchestrator`:
- `submit_verification_plan(plan, orchestrator)` — register plan with Orchestrator
- `get_verification_results(plan_id)` — retrieve CEFS results for QA decisions
- `notify_qa_of_failure(failure, agent_id)` — alert QA of classified failure
- `request_re_verification(plan_id)` — trigger re-verification after remediation

The Orchestrator retains delegation authority. CEFS results are advisory input
to QA/recovery decisions — the Orchestrator makes the final call.

## MCP Integration (`arrc/mcp/modular_server.py`)

`register_ewis_modules()` registers 6 read-only CEFS MCP tools:
- `cefs.list_plans` — list verification plans
- `cefs.get_plan` — get plan details
- `cefs.get_evidence` — get evidence for a plan/run
- `cefs.get_failures` — get classified failures
- `cefs.get_feedback` — get feedback messages for an agent
- `cefs.get_remediation` — get remediation attempts

All MCP tools are read-only. No write operations exposed via MCP.

## Integration Points

| Target | Mechanism | Direction |
|--------|-----------|-----------|
| `EventRecorder` | `CEFEventEmitter` | CEFS → observability |
| `Orchestrator` | `CEFOrchestratorAdapter` | Bidirectional (advisory) |
| `CommunicationService` | `EngineeringFeedbackLoop` | CEFS → agent |
| `ACTIS execution gateway` | `VerificationExecutor` | CEFS → tool execution |
| `ModularMCP` | `register_ewis_modules()` | MCP → CEFS (read-only) |
| `PermissionService` | Tool authorization | CEFS → authorization check |
| `ResourceGovernor` | 7-agent cap | CEFS → admission control |

## Security

- All tool access authorized by `PermissionService`
- 7-agent cap enforced by `ResourceGovernor`
- MCP tools are read-only only
- No external network access for validation
- $0 inference policy — no direct LLM calls from CEFS
