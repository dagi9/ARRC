# ARRC 2.2 — Development Guide

**Project:** ARRC 2.2 — Autonomous Resource & Reasoning Coordinator  
**License:** Apache License 2.0

This document explains how to set up the development environment, run tests,
understand the source tree, and contribute. It complements `CONTRIBUTING.md`
(contribution guidelines) and `CODE_OF_CONDUCT.md` (community standards).

---

## 1. Source tree overview

```
ARRC/
├── arrc/                     # Main Python package
│   ├── __init__.py           # Package metadata (__version__ = 2.2.0)
│   ├── core/                 # ARRC Core: orchestrator, agents, QA, recovery, etc.
│   │   ├── orchestrator.py   # Task orchestration, decomposition, scheduling
│   │   ├── orchestrator_entry.py  # Core entry point (python -m arrc.core.orchestrator_entry)
│   │   ├── task.py           # Task model and lifecycle state machine
│   │   ├── task_decomposer.py# Deterministic task decomposition + DAG validation
│   │   ├── assignment.py     # Capability-aware agent assignment
│   │   ├── agent_registry.py # Agent spawn/assign/status (7-agent cap)
│   │   ├── agent_runtime.py  # Agent execution loop + tool invocation
│   │   ├── artifact_manager.py# Artifact CRUD + persistence
│   │   ├── qa_reviewer.py    # Independent QA review (approve/reject/retry)
│   │   ├── recovery.py       # Failure recovery decisions
│   │   ├── task_lease.py     # Task lease lifecycle management
│   │   ├── agent_reassignment.py# Safe agent reassignment
│   │   ├── model_registry.py # Model registration + lookup
│   │   ├── model_router.py   # Model access routing
│   │   ├── model_qualification.py# Model qualification
│   │   ├── config.py         # Configuration loader
│   │   ├── logging.py        # Logging setup
│   │   ├── permissions.py    # Server-side tool authorization
│   │   ├── resource_governor.py# Resource admission + concurrency limits
│   │   ├── resource_tracker.py# Resource usage tracking
│   │   ├── communication_service.py# Redis-backed communication
│   │   ├── delegation.py     # Delegation metrics
│   │   ├── execution_trace.py# Execution trace recording
│   │   ├── gateway_client.py # LiteLLM gateway client (stdlib urllib)
│   │   ├── context_manager.py# Context budget management
│   │   ├── plan.py           # Plan model
│   │   └── worker_health.py  # Worker health monitoring
│   ├── mcp/                  # MCP infrastructure
│   │   ├── modular_server.py # ModularMCP + workspace tool handlers
│   │   ├── stdio_server.py   # Stdio MCP server for Kilo integration
│   │   └── pse_server.py     # PSE MCP (problem discovery + proposals)
│   ├── persistence/          # SQLite persistence
│   │   ├── database.py       # Database connection + migration
│   │   ├── redis_client.py   # Pure-stdlib Redis client (raw TCP RESP)
│   │   └── redis_coordination.py# Redis coordination layer
│   ├── dashboard/            # Lightweight HTTP dashboard (stdlib http.server)
│   │   └── server.py
│   ├── bash_exec/            # Sandboxed bash execution
│   │   └── executor.py
│   ├── desktop/              # PySide6 GUI command center (optional extra)
│   │   ├── main.py           # Desktop entry point
│   │   ├── application.py
│   │   ├── core/, runtime/, views/, widgets/, windows/, styles/
│   │   └── tests/
│   ├── models/               # Model package
│   └── scripts/              # Package scripts
├── tests/                    # Test suite (test_*.py)
├── scripts/                  # Shell scripts (start_arrc.sh, stop_arrc.sh, install_arrc.sh)
├── config/                   # Configuration templates (env.example, models.yaml, etc.)
├── docs/                     # Documentation
├── pyproject.toml            # Package definition
├── MANIFEST.in               # sdist file manifest
├── LICENSE                   # Apache License 2.0
├── NOTICE                    # Third-party attributions
├── README.md                 # Project overview
└── .env                      # Local environment (gitignored)
```

---

## 2. Development setup

### 2.1 Clone and create venv

```bash
git clone https://github.com/dagi9/ARRC.git
cd ARRC
python3 -m venv .venv
source .venv/bin/activate
```

### 2.2 Install in development mode

```bash
pip install -e .[dev]
```

This installs ARRC in editable mode plus `pytest` for testing.

### 2.3 Install system dependencies

```bash
# Debian/Ubuntu/Mint
sudo apt-get install -y redis-server
```

### 2.4 Configure

```bash
cp config/env.example .env
# Edit .env and set NVIDIA_API_KEY if doing real inference
```

---

## 3. Running tests

Tests use isolated temporary databases and workspaces; no live provider
inference and no API credits are consumed.

```bash
# Individual suite
python3 tests/test_core.py

# All safe suites (no external services required)
for t in test_core test_m2 test_m3 test_m4 test_m5 test_m6 test_m65 test_m66_r2 test_m67 test_m68 test_modular_mcp test_bash_exec test_command1_agent_runtime test_command3_artifacts test_command4_qa test_integration test_dashboard test_pse test_m78; do
    python3 tests/$t.py
done
```

Tests requiring external services (not run by default):

| Suite | Required |
|-------|----------|
| `test_redis.py` | Redis server |
| `test_gateway.py` | LiteLLM + model config |
| `test_command8_e2e.py` | NVIDIA API key |
| `test_stdio_mcp.py` | Running MCP server |

---

## 4. Code conventions

- Follow the existing code style in `arrc/core/`
- Do not create duplicate task managers, artifact stores, orchestrators,
  schedulers, or QA systems — extend existing components
- Preserve the strict $0 inference policy (no paid inference, no paid fallback)
- Preserve the seven-agent maximum (including the orchestrator)
- Do not modify production model routing
- Do not introduce Docker, Kubernetes, local inference, or unnecessary dependencies
- All new functionality must include tests using isolated temporary databases
- Do not weaken existing tests

---

## 5. Key architectural facts

| Component | Responsibility |
|-----------|---------------|
| ARRC Core | Orchestration, task decomposition, agent registry, assignment, scheduling, QA, recovery |
| LiteLLM | Model gateway (external proxy) |
| NVIDIA NIM | Cloud inference provider (ARRC never calls directly) |
| Redis | Fast shared state, heartbeats, locks |
| SQLite | Durable source of truth |
| ModularMCP | Capability registry, tool invocation with permission enforcement |
| PSE MCP | Problem discovery, solution generation, proposal lifecycle |
| Dashboard | stdlib `http.server` management UI |
| BashExecutor | Sandboxed, workspace-bounded bash execution |

---

## 6. Contributing

See `CONTRIBUTING.md` for the full contribution process:

1. Fork the repository
2. Create a feature branch from `main`
3. Make changes with tests
4. Run relevant test suites
5. Submit a pull request against `main`

All contributions are licensed under Apache License 2.0.

---

## 7. Related documents

- `CONTRIBUTING.md` — Contribution guidelines and code of conduct
- `docs/INSTALLATION.md` — Installation guide
- `docs/CONFIGURATION.md` — Configuration reference
- `docs/TROUBLESHOOTING.md` — Common problems and fixes
- `docs/KILO_INTEGRATION.md` — Kilo MCP onboarding
- `docs/ARCHITECTURE.md` — Architecture documentation
- `SECURITY.md` — Security policy
