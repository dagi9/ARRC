# ARRC 2.0 — Autonomous Multi-Agent System

ARRC 2.0 is a complete autonomous multi-agent system with a modular MCP
infrastructure, proactive solution engineering, centralized LLM gateway
(LiteLLM → NVIDIA NIM), Redis coordination layer, SQLite durable store,
and a lightweight local dashboard.

## Target Environment

- **OS:** Linux Mint 27 (Ubuntu 26.04-based, kernel 7.0.0-48-generic x86_64)
- **Hardware:** Intel Celeron N4120, 8 GB RAM, eMMC storage
- **Inference:** Cloud-based NVIDIA NIM (no local LLM inference)
- **Max concurrent agents:** 7 (including orchestrator) — hard limit

## Architecture

```
Agents → ARRC Scheduler → LiteLLM Proxy → NVIDIA NIM
                    ↑
           Redis (fast coordination)
           SQLite (durable source of truth)
```

### Components

| Component | Responsibility |
|-----------|---------------|
| **ARRC Core** | Orchestration, task decomposition, agent spawning, delegation, scheduling, failure recovery |
| **LiteLLM** | Central model gateway, unified API, routing, retries, fallbacks |
| **NVIDIA NIM** | Cloud inference provider (accessible models only) |
| **Redis** | Fast shared state, heartbeats, distributed locks, event messaging, rate-limit counters |
| **SQLite** | Durable source of truth (agents, tasks, config, audit, PSE proposals) |
| **Modular MCP** | Capability registry, module lifecycle, tool invocation |
| **PSE MCP** | Reactive + proactive problem discovery, solution generation, proposal lifecycle |
| **Dashboard** | Lightweight browser-based management and monitoring |

## Quick Start

### 1. Install system dependencies (Linux Mint 27)

```bash
sudo apt update
sudo apt install -y redis-server python3 python3-venv
```

### 2. Configure environment

```bash
cp config/env.example .env
# Edit .env and set your NVIDIA_API_KEY
```

Get your NVIDIA API key from https://build.nvidia.com/

### 3. Install Python dependencies

```bash
python3 -m pip install fastapi uvicorn httpx redis pyyaml python-dotenv litellm
# Note: If pip is not available, install via: sudo apt install python3-pip
```

### 4. Start the system

```bash
./scripts/start_arrc.sh
```

### 5. Access the dashboard

Open http://localhost:8080 in your browser.

### 6. Stop the system

```bash
./scripts/stop_arrc.sh
```

## Configuration

### `config/env.example` — Environment variables

Copy to `.env` and fill in your values. Never commit `.env` with real secrets.

Key variables:
- `NVIDIA_API_KEY` — Your NVIDIA NIM API key (required for real inference)
- `ARRC_LITELLM_BASE_URL` — LiteLLM proxy URL (default: http://localhost:4000)
- `ARRC_MAX_AGENTS` — Maximum concurrent agents (default: 7, hard limit)
- `ARRC_REDIS_HOST/PORT` — Redis connection settings
- `ARRC_DASHBOARD_PORT` — Dashboard port (default: 8080)

### `config/models.yaml` — Model routing

Role-based model assignments with fallback chains. All agents route through
LiteLLM → NVIDIA NIM. Agents never call NIM directly.

### `config/resources.yaml` — Resource allocation

Concurrency limits, priority classes, adaptive concurrency, RPM tracking,
and safety margins.

## Milestones

| Milestone | Description | Status |
|-----------|-------------|--------|
| M0 | Environment & Architecture | ✅ Complete |
| M1 | ARRC Core (orchestrator, registry, tasks, delegation) | ✅ Complete |
| M2 | Redis Infrastructure (coordination, locks, heartbeats, recovery) | ✅ Complete |
| M3 | LiteLLM + NVIDIA NIM (gateway client, model router, fallbacks) | ✅ Complete |
| M4 | Dynamic Agent Orchestration (spawning, QA, failure recovery) | ✅ Complete |
| M5 | Bash Execution Subsystem (sandboxed, async, timeout, capture) | ✅ Complete |
| M6 | Modular MCP (registry, discovery, permissions, health) | ✅ Complete |
| M7 | PSE MCP (problem discovery, solutions, proposal lifecycle) | ✅ Complete |
| M8 | Dashboard (web UI, live updates, agent/task/model management) | ✅ Complete |
| M9 | Full Integration & Hardening | ✅ Complete |

## Test Suite

Run all tests:

```bash
python3 tests/test_core.py          # Milestone 1
python3 tests/test_redis.py         # Milestone 2
python3 tests/test_gateway.py       # Milestone 3
python3 tests/test_bash_exec.py     # Milestone 5
python3 tests/test_modular_mcp.py   # Milestone 6
python3 tests/test_pse.py           # Milestone 7
python3 tests/test_dashboard.py     # Milestone 8
python3 tests/test_integration.py   # Milestone 9 (full integration)
```

## NVIDIA NIM Setup

1. Get an API key from https://build.nvidia.com/
2. Add it to `.env`: `NVIDIA_API_KEY=your-key-here`
3. Start LiteLLM: `litellm --port 4000 --model_list config/models.yaml`
4. Verify model availability in the NVIDIA NIM catalog before configuring

**Important:** Do not hardcode inaccessible models (Kimi K3.1, MiniMax are
currently inaccessible). Use only NVIDIA NIM models that are accessible
to your account. All model names and assignments are configurable in
`config/models.yaml`.

## Redis Setup & Recovery

Redis is installed as a system service on Linux Mint:

```bash
# Start Redis
redis-server --daemonize yes --port 6379

# Verify
redis-cli ping

# Stop Redis
redis-cli shutdown
```

**Recovery:** Redis is the fast coordination layer — not the durable source
of truth. All critical state is stored in SQLite (`arrc.db`). After a Redis
restart, ARRC automatically reconstructs agent heartbeats, task states, and
rate-limit counters from SQLite.

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Redis connection refused | Run `redis-server --daemonize yes --port 6379` |
| LiteLLM not found | Install: `pip install litellm` (or `sudo apt install python3-pip` first) |
| Dashboard not loading | Check http://localhost:8080, verify `ARRC_DASHBOARD_PORT` |
| Agent cap reached | Max 7 agents. Stop unused agents via Dashboard or `stop_arrc.sh` |
| Model requests failing | Verify `NVIDIA_API_KEY` is set and LiteLLM proxy is running |
| QA rejecting all work | QA uses a different model; check model routing in `config/models.yaml` |

## Known Limitations

- Mock LiteLLM server used in tests; real integration requires `litellm` package and `NVIDIA_API_KEY`
- NVIDIA NIM model availability and quotas are not known — verify against current NIM catalog
- Dashboard uses long-polling (no WebSocket dependency)
- No Docker/Kubernetes by design (lightweight for 8GB RAM hardware)
- PSE heuristic alternatives used when model router is unavailable

## File Layout

```
swarm_gateway/
├── arrc/
│   ├── core/              # Orchestrator, registry, tasks, delegation, QA, gateway, model router
│   ├── persistence/       # SQLite database, Redis coordination client
│   ├── mcp/               # Modular MCP, PSE MCP
│   ├── dashboard/         # Web dashboard (stdlib http.server)
│   ├── bash_exec/         # Sandboxed bash execution
│   ├── config/            # Configuration loader
│   ├── models/            # (empty, for future use)
│   └── scripts/           # (empty, for future use)
├── config/
│   ├── env.example        # Environment variable template
│   ├── models.yaml        # Model routing configuration
│   └── resources.yaml     # Resource allocation configuration
├── scripts/
│   ├── start_arrc.sh      # System startup script
│   └── stop_arrc.sh       # System shutdown script
├── tests/                 # Test suite (all milestones)
├── ARCHITECTURE.md        # Detailed architecture documentation
└── README.md              # This file
```

## License

Internal project — ARRC 2.0.
