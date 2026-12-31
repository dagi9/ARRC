# Next-Generation Architecture — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2
**Version:** 2.3.0

## Overview

ARRC 2.3.0 is the complete next-generation architecture: an autonomous
collective software engineering system with nine integrated subsystems,
durable execution history, safe replay, and a desktop Engineering Command
Center.

## Nine Subsystems

| Subsystem | Responsibility | Key Capabilities |
|-----------|---------------|------------------|
| IES | Intent Engineering | User intent → structured specification |
| AWE | Adaptive Workflow | Workflow design, adaptation, node execution |
| PIS | Project Intelligence | Repository model, architecture, knowledge |
| ACTIS | Capability & Tool | Capability registry, tool contracts, execution |
| ACS | Agent Configuration | Agent generation, selection, lifecycle |
| M-Ma'ed | Collective Engineering | Shared context, collaboration, coordination |
| EWIS | Workspace & Integration | Workspace isolation, change sets, conflict resolution |
| CEFS | Continuous Feedback | Quality gates, evidence, failure classification, remediation |
| ELRS | Execution Ledger & Replay | Durable history, checkpoints, reconstruction, safe replay |

## Architectural Ownership Rules

| Rule | Enforcement |
|------|-------------|
| One Orchestrator | Central execution authority; no second orchestrator |
| AWE ≠ Orchestrator | AWE designs workflows; Orchestrator executes them |
| M-Ma'ed ≠ Scheduler | M-Ma'ed coordinates agents; ResourceGovernor enforces caps |
| ACS ≠ AgentRuntime | ACS configures agents; AgentRuntime executes them |
| ACTIS controls tools | All tool access passes through ACTIS permission boundaries |
| EWIS owns workspaces | All workspace writes respect EWIS ownership |
| CEFS owns verification | CEFS determines quality outcomes; does not schedule |
| ELRS records execution | ELRS records history; does not modify execution flow |
| PIS supplies intelligence | PIS provides project context; does not make decisions |
| IES owns intent | IES structures user requirements; does not execute |

## Runtime Ownership

| Service | Owner | Desktop Role |
|---------|-------|-------------|
| Redis | Runtime Supervisor | Detects, starts, monitors |
| LiteLLM | Runtime Supervisor | Detects, starts, monitors |
| ARRC Backend | Runtime Supervisor | Detects, starts, monitors |
| MCP Server | Kilo (external) | Configures only; no process ownership |
| LiteLLM inference | Sole gateway | $0 policy; no paid fallback |

## Integration Flow

```
User Objective
    ↓
IES (structure intent → specification)
    ↓
PIS (project intelligence → context)
    ↓
AWE (workflow design → nodes + dependencies)
    ↓
ACS (agent configuration → roles, models, capabilities)
    ↓
ACTIS (tool access → permission-bounded execution)
    ↓
M-Ma'ed (collaboration → shared context, handoffs)
    ↓
EWIS (workspaces + change sets → isolation, integration)
    ↓
CEFS (quality gates → evidence, failures, remediation)
    ↓
ELRS (durable history → checkpoints, reconstruction, replay)
    ↓
Desktop Command Center (operational visibility + authorized control)
```

## Data Flow

All execution events flow through ELRS:
1. Orchestrator records task lifecycle events via ELRS ledger
2. CEFS records verification events via CEFEventEmitter
3. ELRS persists to SQLite (elrs_execution_events table)
4. Desktop reads via BackendClient → subsystem adapters

## Version

- ARRC: 2.3.0
- CEFS: 1.0.0-ng5-p1
- ELRS: 1.0.0-ng5-p2
- Desktop: 0.1.0-ng6-p1
