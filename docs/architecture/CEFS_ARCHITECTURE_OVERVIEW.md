# CEFS Architecture Overview

**Project:** swarm_gateway (ARRC)
**Milestone:** NG5 — Continuous Engineering Feedback System
**Prompt:** 1 of 2
**Subsystem:** CEFS — Continuous Engineering Feedback System

## Purpose

CEFS (Continuous Engineering Feedback System) provides ARRC agents with an
automated quality feedback loop. Agents specify verification plans, execute
quality gates against their own artifacts, classify failures, receive targeted
feedback, attempt remediation, and re-verify — without human intervention or
external validation services.

## Core Design Principles

1. **Deterministic, rule-based processing** — All verification, quality gate,
   evidence, failure classification, remediation, and feedback logic is
   deterministic. No ML, no external validation services, no heavyweight
   virtualization.

2. **Orchestrator retains authority** — CEFS is advisory. The `Orchestrator`
   retains delegation, QA, and recovery authority. CEFS results inform QA
   decisions but do not override the Orchestrator.

3. **Secure by default** — `PermissionService` authorizes all tool access.
   `ResourceGovernor` enforces the 7-agent cap. No agent can execute beyond
   its permissions.

4. **$0 inference policy** — All inference goes through `GatewayClient` →
   LiteLLM. CEFS never calls external inference directly.

5. **Single MCP server** — CEFS exposes read-only tools through `ModularMCP`.
   No Docker, no Kubernetes.

6. **Durable SQLite persistence** — All CEFS state persists through
   `arrc/persistence/database.py` (schema version 59, migrations v59–67).

## Data Flow

```
Agent creates VerificationPlan
        ↓
QualityGateManager selects applicable gates for plan scope
        ↓
VerificationExecutor runs gates via VerificationTool adapters
        ↓
Evidence saved to CEFStore
        ↓
FailureClassifier classifies any failures
        ↓
EngineeringFeedbackLoop generates targeted feedback messages
        ↓
RemediationManager tracks remediation attempts
        ↓
Agent re-verifies (loop closes)
```

## Components

| Component | Module | Responsibility |
|-----------|--------|----------------|
| VerificationPlan | `verification_plan.py` | Intent-to-verification mapping |
| QualityGate | `quality_gates.py` | Deterministic quality gates |
| VerificationEvidence | `evidence.py` | Structured proof of execution |
| FailureClassifier | `failure_classification.py` | Deterministic failure classification |
| EngineeringFeedbackLoop | `feedback_loop.py` | Targeted agent feedback |
| RemediationManager | `remediation.py` | Remediation attempt tracking |
| VerificationExecutor | `verification_execution.py` | Tool execution via ACTIS gateway |
| CEFStore | `store.py` | SQLite persistence |
| CEFEventEmitter | `events.py` | Lifecycle event emission |
| CEFOrchestratorAdapter | `integration_adapter.py` | Orchestrator integration bridge |

## Identifiers

Added to `arrc/engineering/identifiers.py`:
- `VerificationPlanID` — `verifyplan-*`
- `VerificationRunID` — `verifrun-*`
- `QualityGateID` — `qgate-*`
- `VerificationEvidenceID` — `qevidence-*`

## Integration Points

- `arrc/mcp/modular_server.py` — CEFS read-only MCP tools
- `arrc/persistence/database.py` — SQLite persistence backend
- `arrc/actis/` — ACTIS execution gateway for tool execution
- `arrc/orchestrator/` — Orchestrator integration via adapter
