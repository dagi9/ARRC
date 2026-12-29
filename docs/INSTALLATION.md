# ARRC 2.2 — Installation Guide

**Project:** ARRC 2.2 — Autonomous Resource & Reasoning Coordinator  
**License:** Apache License 2.0  
**Supported OS:** Linux Mint 27 / Ubuntu 26.04-based (primary), other Linux (best effort)  
**Python:** 3.10+

This guide explains how to install, configure, launch, and verify ARRC 2.2.

---

## 1. What ARRC is

ARRC (Autonomous Resource & Reasoning Coordinator) is a Python-based multi-agent
orchestration framework. It receives a user objective, decomposes it into
actionable subtasks, assigns qualified agents, executes tasks through authorized
tools, manages dependencies, persists artifacts, independently verifies outputs
through QA, recovers from failures, and delivers a consolidated result.

**Key constraints (preserved):**

- Maximum 7 agents, including the orchestrator (hard limit)
- Strict **$0 inference policy**: no paid inference, no automatic paid fallback,
  no auto-recharge. Free quota exhaustion fails safely.
- All inference routes through `GatewayClient` → LiteLLM → provider (e.g.,
  NVIDIA NIM). Agents never call providers directly.
- SQLite is the durable source of truth; Redis is a fast coordination cache.
- No Docker or Kubernetes by design.

---

## 2. Installation profiles

ARRC supports three installation profiles. Choose the one that matches your use
case.

| Profile | Includes | Requires PySide6 | Best for |
|---------|----------|------------------|----------|
| **core** | Core orchestration, agent system, persistence, resource coordination, CLI | No | Backend development, CLI usage, MCP server hosting |
| **mcp** | Core + existing ModularMCP stdio server (`arrc.mcp.stdio_server`) | No | Connecting ARRC to Kilo or another MCP client |
| **desktop** | Core + PySide6 graphical command center (`arrc.desktop`) | Yes | Graphical management and monitoring |

### Dependency summary

| Dependency | Classification | Required for |
|------------|---------------|--------------|
| Python 3.10+ | Hard | All profiles |
| PyYAML >= 6.0, < 7.0 | Hard | Core config loading (model catalog, resource limits) |
| PySide6 >= 6.0, < 7.0 | Optional (`[desktop]` extra) | Desktop GUI only |
| `redis-server` (system) | External service | Coordination services (started by `start_arrc.sh`) |
| `litellm` (external proxy) | External service | Model inference gateway |

**Hard runtime Python dependencies:** PyYAML (for model catalog and resource
limits). PySide6 is required only for the Desktop GUI (`[desktop]` extra).

---

## 3. System requirements

### Required system packages

- `python3` (3.10+)
- `python3-venv` (for isolated virtual environments)
- `redis-server` (for coordination services — Redis)

### Recommended

- `litellm` (external proxy, installed separately via pip)
- `redis-cli` (for verifying Redis connectivity)

### Hardware (reference environment)

- Intel Celeron N4120, 8 GB RAM, eMMC storage (Linux Mint 27)
- ARRC is designed to run on modest, resource-constrained hardware

---

## 4. Installation

Use the provided installation script. It creates an isolated virtual environment,
installs the selected profile, and sets up configuration directories without
overwriting existing files.

### 4.1 Clone the repository

```bash
git clone https://github.com/dagi9/ARRC.git
cd ARRC
```

### 4.2 Run the installer

```bash
# Core profile (default)
./scripts/install_arrc.sh --profile core

# MCP profile (for Kilo integration)
./scripts/install_arrc.sh --profile mcp

# Desktop profile (graphical command center)
./scripts/install_arrc.sh --profile desktop
```

Specify a custom venv location if desired:

```bash
./scripts/install_arrc.sh --profile desktop --venv /opt/arrc/venv
```

The script is idempotent: rerunning it is safe and will not overwrite existing
configuration or secrets.

### 4.3 What the installer does

1. Checks Python version (>= 3.10)
2. Checks for `python3-venv` and `redis-server`
3. Creates an isolated virtual environment (default: `.venv`)
4. Installs ARRC from local source with the selected profile extras
5. Creates `~/.config/arrc/` (mode 700) if absent
6. Copies `config/env.example` to `.env` only if `.env` does not exist
7. Creates `~/.config/arrc/secrets.env` placeholder (mode 600) if absent
8. Verifies ARRC imports correctly

**The installer never:**
- Installs packages globally (uses venv only)
- Overwrites existing `.env`, `secrets.env`, or user configuration
- Prints secrets or API keys
- Requires `sudo` (you may need it to install `redis-server` separately)

---

## 5. Configuration

After installation, configure your environment before launching.

### 5.1 Edit `.env`

```bash
cp config/env.example .env   # already done by installer if .env was absent
# Edit .env and set your values:
```

Key variables:

| Variable | Description | Required |
|----------|-------------|----------|
| `NVIDIA_API_KEY` | Your NVIDIA NIM API key (from https://build.nvidia.com/) | Required for real inference |
| `ARRC_LITELLM_BASE_URL` | LiteLLM proxy URL | Optional (default: `http://localhost:4000`) |
| `ARRC_LITELLM_API_KEY` | LiteLLM proxy API key | Optional |
| `ARRC_MAX_AGENTS` | Maximum concurrent agents | Optional (default: 7, hard limit) |
| `ARRC_ENVIRONMENT` | Deployment environment | Optional (default: `development`) |
| `ARRC_LOG_LEVEL` | Log level | Optional (default: `INFO`) |
| `ARRC_SQLITE_PATH` | SQLite database path | Optional (default: `arrc.db`) |
| `ARRC_REDIS_HOST` / `ARRC_REDIS_PORT` | Redis connection | Optional (default: localhost:6379) |
| `ARRC_WORKSPACE_ROOT` | Workspace root for file tool sandboxing | Optional (default: project root) |

### 5.2 Secrets

Optional LiteLLM proxy credentials are stored in `~/.config/arrc/secrets.env`
(mode 600), outside the repository:

```bash
# Example placeholder — replace with your actual key
LITELLM_MASTER_KEY=your-master-key-here
```

The `start_arrc.sh` script loads this file for LiteLLM proxy authentication.

**Never commit `.env` or `secrets.env`.** Both are gitignored.

### 5.3 Strict $0 inference policy

ARRC operates with free inference quotas only:
- No paid inference
- No required top-ups
- No automatic paid fallback
- No auto-recharge

Free quota exhaustion fails safely. NVIDIA NIM model availability and quotas
are not guaranteed — verify against the current NVIDIA NIM catalog.

---

## 6. Runtime services

### 6.1 Redis

Redis provides fast shared state, heartbeats, distributed locks, and event
messaging. It is **not** the durable source of truth (that is SQLite).

Start Redis:

```bash
redis-server --daemonize yes --port 6379
redis-cli ping
```

### 6.2 LiteLLM proxy

The LiteLLM proxy is an external service that fronts NVIDIA NIM. Install it
separately:

```bash
pip install litellm
```

Start it (loopback only):

```bash
litellm --config arrc/config/litellm_models.yaml --host 127.0.0.1 --port 4000
```

### 6.3 Combined startup

The `start_arrc.sh` script starts Redis, LiteLLM (if installed), ARRC Core,
Modular MCP, PSE MCP, and Dashboard:

```bash
./scripts/start_arrc.sh
# or without dashboard:
./scripts/start_arrc.sh --no-dashboard
```

Stop:

```bash
./scripts/stop_arrc.sh
```

### 6.4 Service state distinctions

| State | Meaning | How to verify |
|-------|---------|---------------|
| Installed | Software present on system | `python3 -c "import arrc"` |
| Configured | `.env` and secrets file exist with values | Review `.env` |
| Running | Processes are active | `./scripts/start_arrc.sh` status messages |
| Healthy | Services respond to health checks | `redis-cli ping`, LiteLLM health endpoint |

Installation does **not** mean the system is operational. You must start
Redis and LiteLLM separately, then launch ARRC.

---

## 7. Launch commands

After activating the virtual environment:

```bash
source .venv/bin/activate
```

| Component | Command |
|-----------|---------|
| Core (Orchestrator) | `python -m arrc.core.orchestrator_entry` |
| MCP stdio server | `python -m arrc.mcp.stdio_server` |
| Desktop (GUI) | `python -m arrc.desktop.main` (requires `[desktop]` profile) |
| Full system | `./scripts/start_arrc.sh` |
| Stop system | `./scripts/stop_arrc.sh` |

---

## 8. Running tests

Tests use isolated temporary databases and workspaces; no live provider
inference and no API credits are consumed.

```bash
# Core / Milestone 1
python3 tests/test_core.py

# Agent execution / M6.7
python3 tests/test_m67.py

# Swarm reliability / M6.8
python3 tests/test_m68.py

# Integration / Milestone 9
python3 tests/test_integration.py

# Modular MCP / Milestone 6
python3 tests/test_modular_mcp.py

# Full safe suite (no external services required)
for t in test_core test_m2 test_m3 test_m4 test_m5 test_m6 test_m65 test_m66_r2 test_m67 test_m68 test_modular_mcp test_bash_exec test_command1_agent_runtime test_command3_artifacts test_command4_qa test_integration test_dashboard test_pse test_m78; do
    python3 tests/$t.py
done
```

Tests requiring external services (not run by default):

- `test_redis.py` — requires Redis server
- `test_gateway.py` — requires LiteLLM + model config
- `test_command8_e2e.py` — requires NVIDIA API key
- `test_stdio_mcp.py` — requires a running MCP server

---

## 9. Uninstallation

ARRC is installed into a virtual environment. To remove it:

```bash
deactivate  # if activated
rm -rf .venv
rm -f .env   # only if you want to remove local configuration
```

The `~/.config/arrc/secrets.env` file is outside the repository and is **not**
removed by this step. Remove it manually if desired.

---

## 10. Related documentation

- `docs/KILO_INTEGRATION.md` — Connecting ARRC to Kilo via MCP
- `docs/CONFIGURATION.md` — Environment variables, config files, secrets
- `docs/TROUBLESHOOTING.md` — Common problems and fixes
- `docs/DEVELOPMENT.md` — Development setup and contribution
- `CONTRIBUTING.md` — Contribution guidelines
