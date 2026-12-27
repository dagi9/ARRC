# ARRC 2.0 — Architecture Documentation

## Overview

ARRC 2.0 is a complete autonomous multi-agent system built on Linux Mint 27.
It provides orchestrated agent execution with a centralized LiteLLM model
gateway, Redis coordination layer, SQLite durable store, Modular MCP
infrastructure, Proactive Solution Engineering (PSE), and a lightweight
local dashboard.

## Design Constraints

- **OS:** Linux Mint 27 (kernel 7.0.0-48-generic x86_64)
- **Hardware:** Intel Celeron N4120, 8 GB RAM, eMMC storage
- **Inference:** Cloud-based NVIDIA NIM (no local LLM inference)
- **Max concurrent agents:** 7 (including orchestrator)
- **No Docker/Kubernetes** as default deployment
- **No PostgreSQL/MongoDB/Kafka** — SQLite + Redis only

## Component Architecture

```
+------------------------------------------------------------------+
|                      ARRC 2.0 System                            |
+------------------------------------------------------------------+
|                                                                  |
|  +------------------+      HTTP/JSON      +------------------+  |
|  |   Dashboard      |<------------------->|   ARRC Core      |  |
|  |  (stdlib:8080)   |                     |  (Orchestrator)  |  |
|  +------------------+                     +--------+---------+  |
|                                                                  |                  |
|                           +------------------+                   |
|                           |   LiteLLM Proxy  |                   |
|                           |   (FastAPI:4000) |                   |
|                           +--------+---------+                   |
|                                    |                             |
|                                    | HTTP/JSON                   |
|                                    v                             |
|                           +------------------+                   |
|                           |  NVIDIA NIM      |                   |
|                           |  (Cloud API)     |                   |
|                           +------------------+                   |
|                                                                  |
|  +------------------+      Redis        +------------------+    |
|  |   Modular MCP    |<----------------->|   Redis          |    |
|  |  (JSON-RPC 2.0)  |      (6379)       |   PSE MCP        |    |
|  +------------------+                   +------------------+    |
|                                                                  |
|  +------------------+                                            |
|  |   Bash Exec      |                                            |
|  |  (asyncio subprocess)                                         |
|  +------------------+                                            |
|                                                                  |
|  +------------------+                                            |
|  |   SQLite DB      |                                            |
|  |  (arrc.db, WAL)  |                                            |
|  +------------------+                                            |
|                                                                  |
+------------------------------------------------------------------+
```

## Data Flow

1. User submits a task via Dashboard or CLI.
2. Orchestrator receives task, decomposes it into subtasks.
3. Orchestrator selects roles, models, allocates resources.
4. Orchestrator spawns agents (max 7 total).
5. Agents execute subtasks; all LLM calls go through LiteLLM → NVIDIA NIM.
6. Agent state, heartbeats, locks stored in Redis; durable records in SQLite.
7. Independent QA reviews builder output.
8. PSE monitors for problems and generates proposals.
9. Dashboard reflects actual backend state via HTTP polling.

## Responsibility Boundaries

| Component | Owns |
|-----------|------|
| ARRC Core | Agent lifecycle, scheduling, delegation, resource allocation |
| LiteLLM   | Model gateway, provider integration, request routing |
| Redis     | Fast shared state, heartbeats, locks, event messaging |
| SQLite    | Durable source of truth (agents, tasks, config, audit) |
| Modular MCP | Capability registry, module lifecycle, tool invocation |
| PSE MCP   | Problem discovery, solution generation, proposal lifecycle |
| Dashboard | Read-only view of backend state + agent/task management (stdlib http.server, polling-based updates) |

## Concurrency Limits

- Max 7 concurrent agents (including orchestrator) — hard limit enforced in AgentRegistry.
- Agent concurrency ≠ model-request concurrency — separate controls.
- Each agent instance: unique ID, role, model, isolated task context, permissions, lifecycle state, execution history.

## Configuration

- `config/env.example` — environment variable template
- `config/models.yaml` — model routing and role assignments
- `config/resources.yaml` — resource allocation and limits
- Secrets (NVIDIA_API_KEY) via environment only — never committed

## Milestones

M0 Environment & Architecture
M1 ARRC Core
M2 Redis Infrastructure
M3 LiteLLM + NVIDIA NIM
M4 Dynamic Agent Orchestration
M5 Bash Execution
M6 Modular MCP
M7 PSE MCP
M8 Dashboard
M9 Full Integration & Hardening
