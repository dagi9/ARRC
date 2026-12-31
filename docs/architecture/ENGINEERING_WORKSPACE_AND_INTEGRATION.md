# Engineering Workspace & Integration System

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**Milestone:** NG4 — Collective Engineering
**Prompt:** 2 of 2
**Version:** 1.0.0-ng4-p2

## Overview

EWIS provides the controlled engineering environment in which ARRC agents
perform software development work. M-Ma'ed coordinates the engineering
collective; EWIS manages the actual workspaces, file ownership, modifications,
change sets, conflicts, integration, and rollback.

The central objective:

**Allow multiple agents to work independently and collaboratively on one
software project while protecting project integrity and ensuring that their
contributions can be safely integrated.**

EWIS is not simply a collection of temporary directories. It is ARRC's
engineering workspace and change-integration infrastructure.

## Architecture Boundaries

| Component | Responsibility |
|---|---|
| PIS | Understands project structure and dependencies |
| ACTIS | Controls available execution capabilities |
| ACS | Configures agents |
| M-Ma'ed | Coordinates team collaboration and ownership |
| **EWIS** | **Controls workspaces and integrates changes** |
| CEFS | Will provide continuous engineering verification |
| ELRS | Will provide durable execution records and replay |
| Orchestrator | Retains execution authority |
| AgentRuntime | Executes agent work |

## Non-Negotiable Rules

- No second Orchestrator, MCP server, or task scheduler
- M-Ma'ed remains authoritative for collective assignment coordination
- EWIS remains authoritative for workspace and change-set integrity
- Agents must not write directly into protected shared project files outside
  authorized workspace mechanisms
- Preserve original user data and repository history
- Never automatically overwrite conflicting work
- Never silently discard agent changes
- All integration operations must be traceable
- No automatic Git commit or push
- No Docker or Kubernetes
- Preserve the seven-agent limit

## Components

| Component | File | Responsibility |
|---|---|---|
| Workspace | `workspace.py` | Isolated engineering environment per agent/task |
| WorkspaceManager | `workspace.py` | Workspace provisioning, lifecycle, isolation |
| WorkspaceIsolation | `isolation.py` | Controlled directory isolation with path validation |
| ResourceOwnership | `ownership.py` | File/resource ownership with locking and leases |
| ChangeSet | `change_set.py` | Captured modifications with diff validation |
| ConflictDetector | `conflict.py` | Pre-integration conflict detection |
| IntegrationEngine | `integration.py` | Controlled change integration |
| RollbackManager | `rollback.py` | Safe rollback of integration operations |
| EWStore | `store.py` | SQLite persistence (migrations v52–58) |
| EWEventEmitter | `events.py` | Observability event emission |
| EWOrchestratorAdapter | `integration_adapter.py` | Orchestrator/M-Ma'ed integration |

## Data Flow

```
Agent requests workspace → EWIS provisions isolated directory
                              ↓
Agent works in workspace → Changes captured as ChangeSet
                              ↓
ChangeSet validated → Conflict detection
                              ↓
No conflicts → Integration plan → Orchestrator authorizes
                              ↓
Controlled integration → Post-integration verification
                              ↓
Rollback available if integration fails
```

## No Second X

- No second Orchestrator
- No second MCP server
- No second task scheduler
- No second inference gateway

---
