#!/usr/bin/env bash
# ARRC 2.0 — Startup script
# Starts Redis, ARRC Core, LiteLLM proxy (if available), Modular MCP, PSE MCP, and Dashboard.
#
# Usage: ./scripts/start_arrc.sh [--no-dashboard]
#
# Environment variables are loaded from .env if present.
# This script is idempotent: running it twice will not create duplicate
# infrastructure processes or overwrite PID files for already-running services.

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$BASE_DIR"

PID_FILE_DIR="/tmp/arrc_pids"
mkdir -p "$PID_FILE_DIR"

log() { echo "[arrc-start] $*"; }

# Load .env if present
if [[ -f .env ]]; then
    log "Loading .env"
    set -a
    . ./.env
    set +a
fi

# Defaults
export ARRC_ENVIRONMENT="${ARRC_ENVIRONMENT:-development}"
export ARRC_LOG_LEVEL="${ARRC_LOG_LEVEL:-INFO}"
export ARRC_MAX_AGENTS="${ARRC_MAX_AGENTS:-7}"
export ARRC_REDIS_HOST="${ARRC_REDIS_HOST:-localhost}"
export ARRC_REDIS_PORT="${ARRC_REDIS_PORT:-6379}"
export ARRC_LITELLM_BASE_URL="${ARRC_LITELLM_BASE_URL:-http://localhost:4000}"
export ARRC_DASHBOARD_HOST="${ARRC_DASHBOARD_HOST:-localhost}"
export ARRC_DASHBOARD_PORT="${ARRC_DASHBOARD_PORT:-8080}"

NO_DASHBOARD=0
for arg in "$@"; do
    case "$arg" in
        --no-dashboard) NO_DASHBOARD=1 ;;
    esac
done

# Helper: check if a process is alive by PID file
is_running() {
    local pid_file="$1"
    if [[ -f "$pid_file" ]]; then
        local pid
        pid=$(cat "$pid_file" 2>/dev/null || true)
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
    fi
    return 1
}

# Helper: wait for a TCP port to accept connections
wait_for_port() {
    local host="$1"
    local port="$2"
    local timeout="${3:-15}"
    local elapsed=0
    while [[ $elapsed -lt $timeout ]]; do
        if (echo > /dev/tcp/"$host"/"$port") 2>/dev/null; then
            return 0
        fi
        sleep 0.5
        elapsed=$((elapsed + 1))
    done
    return 1
}

# Helper: wait for Redis to respond to PING
wait_for_redis() {
    local host="$1"
    local port="$2"
    local timeout="${3:-15}"
    local elapsed=0
    while [[ $elapsed -lt $timeout ]]; do
        if redis-cli -h "$host" -p "$port" ping >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.5
        elapsed=$((elapsed + 1))
    done
    return 1
}

# Track which services we started (for stop script coordination)
STARTED_SERVICES=""

# --- Start Redis ---
log "Checking Redis..."
if redis-cli -h "$ARRC_REDIS_HOST" -p "$ARRC_REDIS_PORT" ping >/dev/null 2>&1; then
    local_redis_pid=$(redis-cli -h "$ARRC_REDIS_HOST" -p "$ARRC_REDIS_PORT" info server 2>/dev/null | grep process_id | cut -d: -f2 | tr -d '\r' || true)
    log "Redis already running (PID ${local_redis_pid:-unknown}) — not starting a new instance"
else
    log "Starting Redis on port $ARRC_REDIS_PORT..."
    redis-server --daemonize yes --port "$ARRC_REDIS_PORT" --save "" --appendonly no
    if wait_for_redis "$ARRC_REDIS_HOST" "$ARRC_REDIS_PORT" 15; then
        log "Redis is running"
        STARTED_SERVICES="$STARTED_SERVICES redis"
    else
        log "WARNING: Redis failed to start within timeout"
    fi
fi

# --- Start LiteLLM proxy (if installed) ---
if command -v litellm >/dev/null 2>&1; then
    LITELLM_PORT=4000
    LITELLM_HOST="127.0.0.1"
    # Load secure credentials (never printed)
    if [[ -f "${HOME}/.config/arrc/secrets.env" ]]; then
        set -a
        . "${HOME}/.config/arrc/secrets.env"
        set +a
    fi
    log "Checking LiteLLM proxy on port $LITELLM_PORT..."
    if wait_for_port "$LITELLM_HOST" "$LITELLM_PORT" 2; then
        log "LiteLLM proxy already running on $LITELLM_HOST:$LITELLM_PORT — not starting a new instance"
    else
        log "Starting LiteLLM proxy on $LITELLM_HOST:$LITELLM_PORT..."
        litellm --config "$BASE_DIR/arrc/config/litellm_models.yaml" --host "$LITELLM_HOST" --port "$LITELLM_PORT" >/tmp/arrc_litellm.log 2>&1 &
        LITELLM_PID=$!
        echo "$LITELLM_PID" > "$PID_FILE_DIR/litellm.pid"
        # Detect immediate process failure
        sleep 2
        if ! kill -0 "$LITELLM_PID" 2>/dev/null; then
            log "ERROR: LiteLLM process exited immediately — check /tmp/arrc_litellm.log"
        elif wait_for_port "$LITELLM_HOST" "$LITELLM_PORT" 15; then
            log "LiteLLM proxy is running (PID $LITELLM_PID)"
            STARTED_SERVICES="$STARTED_SERVICES litellm"
            # Model health check: non-blocking, separate from proxy readiness
            log "Checking LiteLLM model health (non-blocking)..."
            if command -v python3 >/dev/null 2>&1; then
                ARRC_WORKSPACE_ROOT="$BASE_DIR" python3 - <<'PY' 2>/dev/null || true
import asyncio, sys, os
sys.path.insert(0, os.environ.get("ARRC_WORKSPACE_ROOT", ""))
from arrc.core.gateway_client import GatewayClient

async def check():
    # Load credentials without printing
    secrets_path = os.path.expanduser("~/.config/arrc/secrets.env")
    api_key = ""
    if os.path.exists(secrets_path):
        for line in open(secrets_path):
            if line.startswith("LITELLM_MASTER_KEY="):
                api_key = line.split("=", 1)[1].strip()
                break
    gw = GatewayClient(base_url="http://127.0.0.1:4000", api_key=api_key, timeout=10)
    for alias in ["nim/nemotron-3.5-super-vl-120b-a12b", "nim/nemotron-mini-4b-instruct", "nim/llama-3.1-70b-instruct"]:
        try:
            healthy = await gw.health_check(alias)
            print(f"MODEL_HEALTH {alias}: {'healthy' if healthy else 'unhealthy'}")
        except Exception as e:
            print(f"MODEL_HEALTH {alias}: check_failed ({type(e).__name__})")

asyncio.run(check())
PY
            fi
        else
            log "WARNING: LiteLLM proxy failed to become ready within timeout"
        fi
    fi
else
    log "LiteLLM not installed. GatewayClient will fail without a running proxy."
fi

# --- Start ARRC Core ---
log "Checking ARRC Core..."
if is_running "$PID_FILE_DIR/core.pid"; then
    log "ARRC Core already running — not starting a new instance"
else
    log "Starting ARRC Core..."
    python3 -m arrc.core.orchestrator_entry >/tmp/arrc_core.log 2>&1 &
    CORE_PID=$!
    echo "$CORE_PID" > "$PID_FILE_DIR/core.pid"
    sleep 2
    if kill -0 "$CORE_PID" 2>/dev/null; then
        log "ARRC Core is running (PID $CORE_PID)"
        STARTED_SERVICES="$STARTED_SERVICES core"
    else
        log "WARNING: ARRC Core failed to start — check /tmp/arrc_core.log"
    fi
fi

# --- Start Modular MCP ---
log "Checking Modular MCP..."
if is_running "$PID_FILE_DIR/mcp.pid"; then
    log "Modular MCP already running — not starting a new instance"
else
    log "Starting Modular MCP..."
    python3 -c "
import asyncio
from arrc.persistence.database import Database
from arrc.core.resource_governor import ResourceGovernor
from arrc.mcp.modular_server import ModularMCP, CapabilityManifest

async def main():
    db = Database('$BASE_DIR/arrc.db')
    db.connect()
    db.migrate()
    gov = ResourceGovernor(db=db, max_agents=7, max_model_requests=7, max_tool_executions=5, max_rpm=100)
    await gov.start()
    mcp = ModularMCP(db=db, resource_governor=gov)
    manifest = CapabilityManifest(
        module_id='arrc-bash',
        version='1.0.0',
        description='ARRC built-in bash execution module',
        capabilities=['bash.execute'],
        tool_definitions=[
            {
                'name': 'bash.execute',
                'description': 'Execute a bash command',
                'input_schema': {
                    'type': 'object',
                    'properties': {
                        'command': {'type': 'string'},
                        'args': {'type': 'array', 'items': {'type': 'string'}},
                        'cwd': {'type': 'string'},
                        'timeout': {'type': 'number'},
                    },
                    'required': ['command'],
                },
            }
        ],
        permissions=['bash:run'],
    )
    await mcp.register_module(manifest)
    await mcp.activate_module('arrc-bash')
    print('Modular MCP ready with arrc-bash module')

asyncio.run(main())
" >/tmp/arrc_mcp.log 2>&1 &
    MCP_PID=$!
    echo "$MCP_PID" > "$PID_FILE_DIR/mcp.pid"
    sleep 2
    if kill -0 "$MCP_PID" 2>/dev/null; then
        log "Modular MCP is running (PID $MCP_PID)"
        STARTED_SERVICES="$STARTED_SERVICES mcp"
    else
        log "WARNING: Modular MCP failed to start — check /tmp/arrc_mcp.log"
    fi
fi

# --- Start PSE MCP ---
log "Checking PSE MCP..."
if is_running "$PID_FILE_DIR/pse.pid"; then
    log "PSE MCP already running — not starting a new instance"
else
    log "Starting PSE MCP..."
    python3 -c "
import asyncio
from arrc.mcp.pse_server import PSEServer

async def main():
    pse = PSEServer()
    await pse.start_proactive_scan(interval=300)
    print('PSE MCP ready with proactive scanning')

asyncio.run(main())
" >/tmp/arrc_pse.log 2>&1 &
    PSE_PID=$!
    echo "$PSE_PID" > "$PID_FILE_DIR/pse.pid"
    sleep 2
    if kill -0 "$PSE_PID" 2>/dev/null; then
        log "PSE MCP is running (PID $PSE_PID)"
        STARTED_SERVICES="$STARTED_SERVICES pse"
    else
        log "WARNING: PSE MCP failed to start — check /tmp/arrc_pse.log"
    fi
fi

# --- Start Dashboard ---
if [[ "$NO_DASHBOARD" -eq 0 ]]; then
    log "Checking Dashboard on port $ARRC_DASHBOARD_PORT..."
    if is_running "$PID_FILE_DIR/dashboard.pid"; then
        log "Dashboard already running — not starting a new instance"
    elif wait_for_port "$ARRC_DASHBOARD_HOST" "$ARRC_DASHBOARD_PORT" 2; then
        log "Dashboard already responding on port $ARRC_DASHBOARD_PORT — not starting a new instance"
    else
        log "Starting Dashboard on port $ARRC_DASHBOARD_PORT..."
        ARRC_DASHBOARD_PORT="$ARRC_DASHBOARD_PORT" python3 -m arrc.dashboard.server >/tmp/arrc_dashboard.log 2>&1 &
        DASH_PID=$!
        echo "$DASH_PID" > "$PID_FILE_DIR/dashboard.pid"
        sleep 2
        if kill -0 "$DASH_PID" 2>/dev/null; then
            log "Dashboard is running (PID $DASH_PID)"
            STARTED_SERVICES="$STARTED_SERVICES dashboard"
        else
            log "WARNING: Dashboard failed to start — check /tmp/arrc_dashboard.log"
        fi
    fi
fi

# Record which services we started (for stop script)
echo "$STARTED_SERVICES" > "$PID_FILE_DIR/started_services"

log "ARRC 2.0 startup complete."
log "Services started by this run: $STARTED_SERVICES"
log "Dashboard: http://${ARRC_DASHBOARD_HOST}:${ARRC_DASHBOARD_PORT}"
log "To stop: ./scripts/stop_arrc.sh"
