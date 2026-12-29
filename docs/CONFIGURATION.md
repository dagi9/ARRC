# ARRC 2.2 — Configuration Guide

**Project:** ARRC 2.2 — Autonomous Resource & Reasoning Coordinator  
**License:** Apache License 2.0

This document explains ARRC's environment variables, configuration files, secrets,
and runtime settings.

---

## 1. Configuration precedence

Configuration is resolved in this order (later sources override earlier ones):

1. **Defaults** — Built-in defaults in `arrc/core/config.py`
2. **YAML files** — `arrc/config/models.yaml` and `arrc/config/resources.yaml`
3. **Environment variables** — `ARRC_*` prefixed variables
4. **User secrets** — `${HOME}/.config/arrc/secrets.env` (loaded by `start_arrc.sh`)

---

## 2. Environment variables (`.env`)

Copy `config/env.example` to `.env` and edit. The installer creates `.env` only
if it does not already exist.

| Variable | Default | Description |
|----------|---------|-------------|
| `ARRC_ENVIRONMENT` | `development` | Deployment environment |
| `ARRC_LOG_LEVEL` | `INFO` | Log level |
| `ARRC_DEBUG` | `false` | Debug mode |
| `ARRC_SQLITE_PATH` | `arrc.db` | SQLite database path |
| `ARRC_MAX_AGENTS` | `7` | Maximum concurrent agents (hard limit) |
| `ARRC_REDIS_HOST` | `localhost` | Redis host |
| `ARRC_REDIS_PORT` | `6379` | Redis port |
| `ARRC_REDIS_DB` | `0` | Redis database number |
| `ARRC_REDIS_PASSWORD`` | *(empty)* | Redis password |
| `ARRC_LITELLM_BASE_URL` | `http://localhost:4000` | LiteLLM proxy URL |
| `ARRC_LITELLM_API_KEY` | *(empty)* | LiteLLM proxy API key |
| `ARRC_LITELLM_TIMEOUT` | `60.0` | LiteLLM request timeout (seconds) |
| `NVIDIA_API_KEY` | *(placeholder)* | NVIDIA NIM API key |
| `ARRC_NIM_BASE_URL` | `https://integrate.api.nvidia.com/v1` | NVIDIA NIM base URL |
| `ARRC_DASHBOARD_HOST` | `localhost` | Dashboard host |
| `ARRC_DASHBOARD_PORT` | `8080` | Dashboard port |
| `ARRC_WORKSPACE_ROOT` | project root | Workspace root for file tool sandboxing |

### NVIDIA_API_KEY

Obtain your API key from https://build.nvidia.com/. This is required for real
inference through LiteLLM → NVIDIA NIM. ARRC does not guarantee provider access
or quota.

**Never commit `.env`.** It is gitignored and contains your credentials.

---

## 3. Configuration files

### `arrc/config/models.yaml`

Model routing configuration (M4). Defines:
- Model capability catalog (context window, output tokens, tool support, etc.)
- Availability state per model (`AVAILABLE`, `UNAVAILABLE`, `DEGRADED`)
- Role-based model preferences
- Task category to model mapping
- Complexity to model mapping
- Fallback chains per role
- Context budgets per model
- Provider rate limit hints

**Do not edit unless you understand the routing implications.** Model
qualification and free-inference eligibility are enforced before routing.

### `arrc/config/litellm_models.yaml`

LiteLLM proxy model configuration (M6.6). Maps ARRC-facing model aliases to
NVIDIA NIM hosted models via LiteLLM. Each entry specifies:
- `model_name` — ARRC-facing alias
- `litellm_params.model` — LiteLLM model string
- `litellm_params.api_key` — Environment variable reference
- `litellm_params.api_base` — NVIDIA NIM base URL
- `timeout`, `max_retries`

Start LiteLLM with:

```bash
litellm --config arrc/config/litellm_models.yaml --host 127.0.0.1 --port 4000
```

### `arrc/config/resources.yaml`

Resource governance configuration (M6). Defines agent caps, model request
limits, tool execution limits, and RPM limits.

---

## 4. Secrets

### `~/.config/arrc/secrets.env`

Optional LiteLLM proxy credentials, outside the repository:

```
LITELLM_MASTER_KEY=your-master-key-here
```

- Directory: `~/.config/arrc/` (mode 700)
- File: `secrets.env` (mode 600)
- Loaded by `scripts/start_arrc.sh` for LiteLLM proxy authentication
- **Not part of the ARRC repository** — never commit it

### `.env`

Local environment file in the project root (mode 600 recommended). Gitignored.
Contains `NVIDIA_API_KEY` and other runtime variables.

---

## 5. Strict $0 inference policy

ARRC operates with free inference quotas only:

- No paid inference
- No required top-ups
- No automatic paid fallback
- No auto-recharge

Free quota exhaustion fails safely. All inference routes through
`GatewayClient` → LiteLLM → provider. Agents never call providers directly.
Model qualification and free-inference eligibility are enforced before routing.

NVIDIA NIM model availability and quotas are not guaranteed — verify against the
current NVIDIA NIM catalog.

---

## 6. Runtime settings

| Setting | Source | Description |
|---------|--------|-------------|
| Max agents | `ARRC_MAX_AGENTS` (default 7) | Hard cap including orchestrator |
| SQLite path | `ARRC_SQLITE_PATH` (default `arrc.db`) | Durable store location |
| Redis | `ARRC_REDIS_*` | Coordination cache (host, port, db, password) |
| LiteLLM | `ARRC_LITELLM_*` | Inference gateway URL, key, timeout |
| Workspace | `ARRC_WORKSPACE_ROOT` | File tool sandbox boundary |
| Log level | `ARRC_LOG_LEVEL` | Application log verbosity |

---

## 7. What is NOT configured here

- Kilo MCP client configuration (see `docs/KILO_INTEGRATION.md`)
- Systemd services (not supported)
- Docker/Kubernetes (not supported by design)
- Cloud provider accounts beyond NVIDIA NIM API key
