# M-Ma'ed — Collective Engineering System

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**Milestone:** NG4 — Collective Engineering
**Prompt:** 1 of 2
**Version:** 1.0.0-ng4-p1

## Overview

M-Ma'ed is ARRC's collaboration layer that gives independently configured
agents a shared understanding of the engineering objective and their
responsibilities within it. The name represents a communal table: agents
gather around a shared objective, share relevant knowledge, coordinate
responsibilities, contribute work, and remain accountable for the
collective result.

M-Ma'ed is **not** simply an agent messaging system. It is the
collaboration layer that gives ARRC's agents a common understanding of the
work and their responsibilities within it.

## Core Principle

**The goal is not to make agents talk more. It is to make their collective
engineering work more effective, coherent, and verifiable.**

## Architecture Boundaries

| Component | Responsibility |
|---|---|
| IES | Defines the engineering objective |
| PIS | Supplies project intelligence |
| AWE | Defines the execution workflow (dependencies authoritative) |
| ACTIS | Supplies capabilities and tool contracts |
| ACS | Generates and configures agents |
| **M-Ma'ed** | **Coordinates collective engineering** |
| EWIS | Will own workspace and change integration (NG4 Prompt 2) |
| Orchestrator | Retains execution authority |
| AgentRuntime | Executes individual agents |
| ResourceGovernor | Enforces resource limits |

## Non-Negotiable Rules

- M-Ma'ed is an internal subsystem, not a separate MCP server
- No second Orchestrator, no second task scheduler
- No moving AgentRuntime execution ownership into M-Ma'ed
- No unrestricted agent-to-agent communication
- Agents cannot modify shared state without validation
- Agents cannot change one another's assignments or permissions
- Shared context does not mean every agent receives every piece of information
- Resource usage bounded; 7-agent limit preserved
- M-Ma'ed recommends or reports — the Orchestrator authorizes changes

## Components

| Component | File | Responsibility |
|---|---|---|
| CollectiveEngineeringSession | `session.py` | Session container: objective, team, status, boundaries |
| SharedEngineeringContext | `context.py` | Controlled, relevance-based context access |
| TaskOwnership | `ownership.py` | Explicit responsibility tracking on AWE nodes |
| CommunicationProtocol | `communication.py` | Typed agent communication |
| DecisionRecord | `decision.py` | Collective technical decision management |
| TeamProgressSummary | `progress.py` | Progress from actual execution evidence |
| CoordinationIntelligence | `coordination.py` | Problem detection and signals |
| FailureRecovery | `recovery.py` | Agent failure handoff with context preservation |
| MMStore | `store.py` | SQLite persistence (migrations v42–51) |
| MMEventEmitter | `events.py` | Observability event emission |
| MMOrchestratorAdapter | `integration.py` | Orchestrator-facing integration |

## Data Flow

```
IES (objective) → AWE (workflow) → ACS (agent configs) → M-Ma'ed (session)
                                                      ↓
                                          Shared context → Task ownership → Communication
                                                      ↓
                                          Decisions → Progress → Coordination signals
                                                      ↓
                                          Orchestrator (authorizes changes)
```

## Integration Points

- **IES:** Session objective_id references EngineeringSpecification
- **AWE:** Task assignments reference workflow nodes; AWE dependencies authoritative
- **ACS:** Session members use ACS AgentConfiguration role profiles
- **ACTIS:** Communication tools respect ACTIS capability contracts
- **PIS:** Context entries reference PIS evidence; PIS remains authoritative
- **Orchestrator:** MMOrchestratorAdapter exposes controlled APIs
- **ResourceGovernor:** 7-agent cap enforced on agent onboarding
- **MCP:** `register_ng4_modules()` exposes 7 collective tools additively

## No Second X

- No second Orchestrator
- No second MCP server
- No second task scheduler
- No second inference gateway

---
