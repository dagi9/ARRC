# ARRC 2.3.2 — Autonomous Multi-Agent Execution Framework

ARRC 2.3.2 is a functional, persistent, dependency-aware multi-agent execution
system with a redesigned Desktop Engineering Command Center. It receives a
user objective, decomposes it into actionable subtasks, assigns suitable
agents, executes tasks through authorized tools, manages dependencies,
persists artifacts, independently verifies outputs through QA, recovers from
failures, and delivers a consolidated result.

**License:** Apache License 2.0 (see `LICENSE`)

---

## 1. What ARRC is

ARRC (Autonomous Resource & Reasoning Coordinator) is a Python-based
multi-agent orchestration framework. It is designed to run on modest,
resource-constrained hardware (e.g., 8 GB RAM) without Docker, Kubernetes,
or local inference servers. All inference routes through a local LiteLLM
proxy to a cloud provider (NVIDIA NIM); agents never call providers directly.

The system follows a strict **$0 inference policy**: no paid inference, no
required top-ups, no automatic paid fallback, and no auto-recharge. Free
quota exhaustion fails safely.

---

## 2. Purpose and capabilities

- Receive and understand a user objective
- Decompose the objective into executable subtasks (deterministic, validated)
- Build and validate a dependency DAG (cycle detection, malformed-plan rejection)
- Assign subtasks to qualified, available agents (capability-aware)
- Execute independent subtasks concurrently within resource limits
- Execute tasks through authorized tools (ModularMCP workspace tools + BashExecutor)
- Persist outputs and artifacts (SQLite + disk, integrity-hashed)
- Handle failures, retries, and blocked dependencies
- Independently evaluate deliverables through QA (approve / reject / retry)
- Request bounded revisions when necessary
- Recover from worker crashes, heartbeat expiry, and process restarts
- Consolidate approved outputs into a final result

---

## 3. Architecture

```
User Objective
     ↓
Task Decomposer (deterministic, validated DAG)
     ↓
Capability-Aware Agent Assigner (registry + model qualification)
     ↓
Dependency-Aware Scheduler (wave-based concurrent execution)
     ↓
Agent Runtime (tool invocation via ModularMCP)
     ↓
Artifact Manager (SQLite + disk persistence)
     ↓
QA Reviewer (independent approval / rejection / retry)
     ↓
Consolidated Final Result
```

### Components

| Component | Responsibility |
|-----------|---------------|
| **ARRC Core** (`arrc/core/`) | Orchestrator, task decomposition, agent registry, assignment, scheduling, QA, recovery, gateway client, model router |
| **LiteLLM** | Central model gateway, unified API, routing, retries, fallbacks (`GatewayClient` → LiteLLM → provider) |
| **Provider** (e.g., NVIDIA NIM) | Cloud inference provider; ARRC never calls it directly |
| **Redis** | Fast shared state, heartbeats, distributed locks, event messaging, rate-limit counters |
| **SQLite** | Durable source of truth (agents, tasks, artifacts, audit, routing decisions) |
| **Modular MCP** | Capability registry, module lifecycle, tool invocation with permission enforcement |
| **PSE MCP** | Reactive + proactive problem discovery, solution generation, proposal lifecycle |
| **Dashboard** | Lightweight browser-based management and monitoring (stdlib `http.server`) |
| **BashExecutor** | Sandboxed, workspace-bounded bash execution |

### Key design constraints (preserved)

- **Maximum 7 agents**, including the orchestrator (hard limit)
- **Strict $0 inference policy** — no paid inference or automatic paid fallback
- **All inference through `GatewayClient` → LiteLLM → provider**; no direct provider calls
- **No bypass of model qualification or free-inference eligibility**
- **SQLite is the durable source of truth**; Redis is a fast coordination cache
- **No Docker or Kubernetes** by design

---

## 4. Agent orchestration design

The orchestrator drives the full execution lifecycle:

1. **Objective reception** — accepts a user objective and optional context
2. **Decomposition** — deterministic task decomposer produces validated subtasks with capabilities, acceptance criteria, dependencies, priority, and retry policy
3. **Plan validation** — dependency references validated, cycles detected, malformed plans rejected
4. **Assignment** — capability-aware assigner selects agent role, model, and tools; respects permissions, model qualification, free-inference eligibility, and the 7-agent cap
5. **Scheduling** — wave-based concurrent execution; independent subtasks run concurrently via `asyncio.gather()`, dependent subtasks wait for prerequisite waves
6. **Execution** — AgentRuntime invokes tools through ModularMCP; tool calls are permission-checked server-side; results are returned to agent context
7. **Artifacts** — successful tool outputs are persisted as integrity-hashed artifacts
8. **QA review** — independent QA reviewer approves, rejects, or requests revision; bounded retry loop
9. **Failure recovery** — worker health monitoring, task leases with bounded validity, stale-lease recovery, safe agent reassignment
10. **Consolidation** — approved outputs assembled into a final result

Task states: PENDING, READY, ASSIGNED, RUNNING, AWAITING_REVIEW, REJECTED, RETRY_PENDING, COMPLETED, FAILED, BLOCKED, CANCELLED.

---

## 5. Supported inference gateway architecture

All model inference routes through:

```
Agent → GatewayClient → LiteLLM Proxy → Provider (e.g., NVIDIA NIM)
```

- `GatewayClient` implements async HTTP (urllib), retries with exponential backoff + jitter, timeouts, error classification (429/502/503 retryable; 400/401/404 non-retryable), and rate-limit handling
- LiteLLM proxy binds to loopback only (not exposed to public network)
- Model configuration is in `arrc/config/litellm_models.yaml` and `arrc/config/models.yaml`
- Agents never call providers directly
- Model qualification and free-inference eligibility are enforced before routing

### Provider configuration

Edit `.env` (copy from `config/env.example`) and set:

- `NVIDIA_API_KEY` — your NVIDIA NIM API key (required for real inference; obtain from https://build.nvidia.com/)
- `ARRC_LITELLM_BASE_URL` — LiteLLM proxy URL (default: `http://localhost:4000`)
- `ARRC_MAX_AGENTS` — maximum concurrent agents (default: 7, hard limit)
- `ARRC_WORKSPACE_ROOT` — workspace root directory (default: project root; used for file tool sandboxing)

Free inference availability depends on provider terms and quotas; ARRC does not guarantee provider access.

### Configuration precedence

Configuration is resolved in this order (later sources override earlier ones):

1. **Defaults** — built-in defaults in `arrc/core/config.py`
2. **YAML files** — `arrc/config/models.yaml` and `arrc/config/resources.yaml`
3. **Environment variables** — `ARRC_*` prefixed variables (e.g., `ARRC_LITELLM_BASE_URL`, `NVIDIA_API_KEY`)
4. **User secrets** — `${HOME}/.config/arrc/secrets.env` loaded by `scripts/start_arrc.sh` for LiteLLM proxy authentication

Never commit `.env` or any file containing real secrets.

---

## 6. Installation requirements

### System dependencies

- Linux (Linux Mint 27 / Ubuntu 26.04-based or similar)
- Python 3.10+
- `redis-server`
- `python3-pip` (or `python3-venv`)

### Python dependencies

ARRC uses only the Python standard library at runtime. Optional extras are
declared in `pyproject.toml`:

| Dependency | Required for |
|------------|-------------|
| PyYAML >= 6.0, < 7.0 | Core config loading (model catalog, resource limits) |
| PySide6 >= 6.0, < 7.0 (`[desktop]` extra) | Desktop GUI command center |
| pytest >= 8.0 (`[dev]` extra) | Running the test suite |

Install ARRC from local source:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install .              # core profile
pip install .[desktop]     # core + desktop GUI
pip install .[dev]         # core + test dependencies
```

Or use the installation script with profiles:

```bash
./scripts/install_arrc.sh --profile core      # core only
./scripts/install_arrc.sh --profile mcp       # core + MCP server (no extra deps)
./scripts/install_arrc.sh --profile desktop   # core + PySide6 GUI
```

`fastapi`, `uvicorn`, `httpx`, `redis` (Python package), `python-dotenv`, and
`litellm` are **not** ARRC library dependencies. `litellm` is an external
proxy service; the Dashboard uses stdlib `http.server`; GatewayClient uses
stdlib `urllib`.

### Redis

```bash
# Start Redis
redis-server --daemonize yes --port 6379

# Verify
redis-cli ping
```

### Configuration

```bash
# Copy the safe template (never commit .env with real secrets)
cp config/env.example .env

# Edit .env and set your NVIDIA_API_KEY (required for real inference)
```

Optional user secrets for LiteLLM proxy authentication (loaded by
`scripts/start_arrc.sh`):

```bash
mkdir -p ~/.config/arrc
chmod 700 ~/.config/arrc
# Create secrets.env with your LiteLLM master key (placeholder shown)
chmod 600 ~/.config/arrc/secrets.env
```

---

## 7. How to run it

### Option A: Installation script (recommended)

```bash
# 1. Clone / extract the repository
cd swarm_gateway

# 2. Install (core profile by default)
./scripts/install_arrc.sh --profile core

# 3. The installer creates .env from config/env.example if absent
# Edit .env and set your NVIDIA_API_KEY (required for real inference)

# 4. Activate the virtual environment
source .venv/bin/activate

# 5. Start Redis (if not already running)
redis-server --daemonize yes --port 6379

# 6. Start the system
./scripts/start_arrc.sh

# 7. Access the dashboard
# Open http://localhost:8080 in your browser

# 8. Stop the system
./scripts/stop_arrc.sh
```

### Option B: Manual launch

After activating the virtual environment (`source .venv/bin/activate`):

| Component | Command |
|-----------|---------|
| Core (Orchestrator) | `python -m arrc.core.orchestrator_entry` |
| MCP stdio server | `python -m arrc.mcp.stdio_server` |
| Desktop (GUI) | `python -m arrc.desktop.main` (requires `[desktop]` profile) |
| Full system | `./scripts/start_arrc.sh` |
| Stop system | `./scripts/stop_arrc.sh` |

The startup script loads `.env` if present, starts Redis, LiteLLM proxy (if
installed), ARRC Core, Modular MCP, PSE MCP, and Dashboard.

### Connecting to Kilo (MCP)

ARRC provides a stdio MCP server at `arrc.mcp.stdio_server`. See
`docs/KILO_INTEGRATION.md` for the complete onboarding journey:

1. Install ARRC (core or mcp profile)
2. Configure Kilo's MCP client to launch `python -m arrc.mcp.stdio_server`
3. Verify tool discovery (`bash.execute`) and invocation

Do not claim MCP is connected merely because configuration exists — verify
through Kilo's MCP server status.

---

## 8. How to run tests

The project includes 22 test files covering all milestones. Tests use isolated temporary databases and workspaces; no live provider inference and no API credits are consumed.

```bash
# Core / Milestone 1
python3 tests/test_core.py

# Redis / Milestone 2
python3 tests/test_redis.py

# Gateway / Milestone 3
python3 tests/test_gateway.py

# Bash execution / Milestone 5
python3 tests/test_bash_exec.py

# Modular MCP / Milestone 6
python3 tests/test_modular_mcp.py

# PSE MCP / Milestone 7
python3 tests/test_pse.py

# Dashboard / Milestone 8
python3 tests/test_dashboard.py

# Agent execution / M6.7
python3 tests/test_m67.py

# Swarm reliability / M6.8
python3 tests/test_m68.py

# M7.8 (task lease, recovery, agent reassignment)
python3 tests/test_m78.py

# Full integration / Milestone 9
python3 tests/test_integration.py
```

Some tests require external services (Redis, LiteLLM) or provider keys and may be skipped or fail in an offline environment:

- `test_redis.py` — requires Redis server
- `test_gateway.py` — requires model configuration
- `test_command8_e2e.py` — requires NVIDIA API key
- `test_stdio_mcp.py` — requires a running MCP server

---

## 9. Current limitations and development status

- **Implemented:** M1 through M8.3 (agent execution intelligence + swarm reliability + release engineering)
- **Not implemented:** M9+ (future milestones not begun)
- Mock LiteLLM server used in tests; real integration requires `litellm` package and `NVIDIA_API_KEY`
- NVIDIA NIM model availability and quotas are not known — verify against current NIM catalog
- Dashboard uses long-polling (no WebSocket dependency)
- No Docker/Kubernetes by design (lightweight for constrained hardware)
- PSE heuristic alternatives used when model router is unavailable

---

## 10. How to contribute

See `CONTRIBUTING.md` for contribution guidelines, and `CODE_OF_CONDUCT.md` for community standards.

### Contribution process

1. Fork the repository
2. Create a feature branch from `main`
3. Make your changes (add tests for new functionality)
4. Run the relevant test suite to verify no regressions
5. Submit a pull request

All contributions are licensed under the Apache License 2.0.

---

## 11. License

ARRC 2.3.0 is licensed under the **Apache License 2.0**. See `LICENSE` for the full license text and `NOTICE` for third-party attributions.

**Strict $0 inference policy:** ARRC is designed to operate with free inference quotas only. No paid inference, no required top-ups, no automatic paid fallback, and no auto-recharge. Free quota exhaustion fails safely.

Free hosted inference availability depends on provider terms and quotas; ARRC does not guarantee provider access.
