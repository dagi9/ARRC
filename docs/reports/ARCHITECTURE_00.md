# ARRC 2.1 — Architecture Documentation

## Overview

ARRC 2.1 is an autonomous multi-agent system built on Linux Mint 27 with:
- Intel Celeron N4120, 4 GB RAM, eMMC storage
- Cloud-based NVIDIA NIM inference via LiteLLM gateway
- Redis coordination layer, SQLite durable store
- Modular MCP and PSE MCP infrastructure
- Lightweight local dashboard (stdlib http.server)
- Kilo-compatible stdio MCP server

## Component Architecture

```
User/Dashboard/Kilo → ARRC Core (Orchestrator)
                            │
                            ├─ AgentRegistry (7-agent hard cap)
                            ├─ Task lifecycle (pending→assigned→running→
                            │   awaiting_review→rejected/retry_pending→
                            │   completed/failed/cancelled)
                            ├─ DelegationTracker
                            ├─ QAReviewer (structured, independent)
                            ├─ ResourceTracker (agent, model, RPM,
                            │   tool concurrency via Redis)
                            └─ AgentRuntime (per-agent execution loop)
                                 │
                                 ▼
                          ModelRouter → GatewayClient → LiteLLM → NVIDIA NIM
                                 │
                                 ▼
                          ModularMCP → BashExecutor (hardened)
                          ├── workspace.read_file
                          ├── workspace.write_file
                          ├── workspace.list_files
                          ├── workspace.search
                          ├── workspace.inspect_file
                          └── bash.execute
```

## Key Design Decisions

1. **No simulated execution**: All work goes through LiteLLM gateway → NVIDIA NIM
2. **AgentRuntime per agent**: Each agent runs its own execution loop
3. **Server-side authorization**: Permissions resolved from trusted role, not caller
4. **SQLite durable truth**: Redis is fast coordination only; state recovers from SQLite
5. **Stdlib-only**: No heavyweight dependencies (no FastAPI, no external packages)
6. **7-agent hard cap**: Including orchestrator, enforced via AgentRegistry + Redis

## Responsibility Boundaries

| Component | Owns |
|-----------|------|
| ARRC Core | Orchestration, scheduling, delegation, 7-agent cap |
| LiteLLM | Model gateway, provider integration, request routing |
| Redis | Fast shared state, heartbeats, locks, rate-limit counters |
| SQLite | Durable source of truth (agents, tasks, config, audit) |
| Modular MCP | Capability registry, module lifecycle, tool invocation |
| PSE MCP | Problem discovery, solution generation, proposal lifecycle |
| Dashboard | Read-only view of backend state + management |

## File Layout

```
swarm_gateway/
├── arrc/
│   ├── core/
│   │   ├── orchestrator.py      # Core orchestrator + task decomposition
│   │   ├── agent_registry.py    # Agent lifecycle, 7-agent cap
│   │   ├── agent_runtime.py     # Real agent execution loop
│   │   ├── task.py              # Task lifecycle model + validation
│   │   ├── task.py              # Task lifecycle model + validation
│   │   ├── delegation.py        # Delegation metrics
│   │   ├── qa_reviewer.py       # Independent QA with structured output
│   │   ├── gateway_client.py    # LiteLLM client + tool-call support
│   │   ├── model_router.py      # Role-based routing + fallback
│   │   ├── resource_tracker.py  # Concurrency + RPM tracking
│   │   ├── config.py            # Configuration loader
│   │   ├── logging.py           # Structured JSON logging
│   │   └── orchestrator_entry.py # Entry point
│   ├── persistence/
│   │   ├── database.py          # SQLite WAL + migrations
│   │   ├── schema.sql           # 14-table schema (v2)
│   │   ├── redis_client.py      # Custom RESP client
│   │   └── redis_coordination.py # Locks, heartbeats, events
│   ├── mcp/
│   │   ├── modular_server.py    # Modular MCP + auth gate
│   │   ├── pse_server.py        # PSE (proactive problem analysis)
│   │   └── stdio_server.py      # Kilo-compatible stdio MCP
│   ├── dashboard/
│   │   └── server.py            # stdlib http.server dashboard
│   ├── bash_exec/
│   │   └── executor.py          # Hardened bash execution
│   ├── core/
│   │   ├── action_parser.py     # Model action parsing
│   │   ├── execution_trace.py   # Per-iteration trace persistence
│   │   ├── artifact_manager.py  # Artifact CRUD + integrity
│   │   ├── context_manager.py   # Bounded context + summarization
│   │   └── permissions.py       # Role-based permission service
│   └── __init__.py
├── config/
│   ├── env.example
│   ├── models.yaml
│   └── resources.yaml
├── scripts/
│   ├── start_arrc.sh            # Idempotent startup
│   └── stop_arrc.sh             # Safe shutdown
├── docs/
│   ├── ARCHITECTURE.md
│   ├── AGENT_RUNTIME.md
│   ├── TOOL_ORCHESTRATION.md
│   ├── EXECUTION_SECURITY.md
│   ├── END_TO_END_DEMO.md
│   ├── VERIFICATION.md
│   ├── ARRC_2_1_BUILD_REPORT.md
│   └── ARRC_2_1_OPERATIONAL_VALIDATION_REPORT.md
├── tests/
│   ├── test_core.py
│   ├── test_redis.py
│   ├── test_gateway.py
│   ├── test_bash_exec.py
│   ├── test_modular_mcp.py
│   ├── test_pse.py
│   ├── test_dashboard.py
│   ├── test_stdio_mcp.py
│   ├── test_command1_agent_runtime.py
│   ├── test_command3_artifacts.py
│   ├── test_command4_qa.py
│   ├── test_command8_e2e.py
│   └── test_integration.py
├── .env                         # Secrets (never commit)
├── README.md
└── VERIFICATION_REPORT.md
```

## Security Model

- **Authentication**: Agent identity from trusted runtime state only
- **Authorization**: Server-side permission checks in ModularMCP
- **Workspace containment**: Canonical path resolution + symlink prevention
- **Secret redaction**: NVIDIA_API_KEY, etc. redacted from logs/output
- **Output limits**: 1 MB max stdout/stderr per command
- **Process isolation**: start_new_session + killpg for termination
- **No OS-level sandboxing**: Bubblewrap availability on Mint untested

## Concurrency Model

- **Agent concurrency**: Max 7 (including orchestrator)
- **Model request concurrency**: Max 7 (separate from agent concurrency)
- **Tool execution concurrency**: Max 5
- **Provider RPM**: Configurable (default 100 with 0.9 safety margin)
- **All controls via Redis atomic operations**