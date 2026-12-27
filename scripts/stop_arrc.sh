#!/usr/bin/env bash
# ARRC 2.0 — Shutdown script
# Stops all ARRC services started by start_arrc.sh.
#
# Only terminates processes owned by ARRC (identified by PID files or
# process command-line patterns). Does NOT kill unrelated Redis, Python
# or LiteLLM processes.

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$BASE_DIR"

PID_FILE_DIR="/tmp/arrc_pids"

log() { echo "[arrc-stop] $*"; }

# Known ARRC service process patterns (for fallback detection)
ARRC_PATTERNS=(
    "arrc.core.orchestrator_entry"
    "arrc.mcp.modular_server"
    "arrc.mcp.pse_server"
    "arrc.dashboard.server"
    "litellm --port 4000"
)

# Helper: stop a process by PID file
stop_pid() {
    local name="$1"
    local pid_file="$PID_FILE_DIR/${name}.pid"
    if [[ -f "$pid_file" ]]; then
        local pid
        pid=$(cat "$pid_file" 2>/dev/null || true)
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            log "Stopping $name (PID $pid)..."
            kill "$pid" 2>/dev/null || true
            sleep 1
            if kill -0 "$pid" 2>/dev/null; then
                log "Force killing $name (PID $pid)..."
                kill -9 "$pid" 2>/dev/null || true
            fi
        fi
        rm -f "$pid_file"
    fi
}

# Helper: find and stop ARRC processes by command-line pattern (fallback)
stop_by_pattern() {
    local pattern="$1"
    local pids
    pids=$(pgrep -f "$pattern" 2>/dev/null || true)
    if [[ -n "$pids" ]]; then
        for pid in $pids; do
            # Skip ourselves
            if [[ "$pid" == "$$" ]]; then
                continue
            fi
            log "Stopping ARRC process matching '$pattern' (PID $pid)..."
            kill "$pid" 2>/dev/null || true
            sleep 1
            if kill -0 "$pid" 2>/dev/null 2>&1; then
                kill -9 "$pid" 2>/dev/null || true
            fi
        done
    fi
}

# Read which services were started by this installation
STARTED_SERVICES=""
if [[ -f "$PID_FILE_DIR/started_services" ]]; then
    STARTED_SERVICES=$(cat "$PID_FILE_DIR/started_services" 2>/dev/null || true)
fi

# Stop services in reverse order of startup
for svc in dashboard pse mcp core litellm; do
    # Only stop if this service was started by us, OR if we have no record (fallback)
    if [[ -z "$STARTED_SERVICES" ]] || echo "$STARTED_SERVICES" | grep -qw "$svc"; then
        stop_pid "$svc"
    fi
done

# Fallback: if PID files are missing, try pattern-based detection for ARRC processes
if [[ ! -f "$PID_FILE_DIR/core.pid" && ! -f "$PID_FILE_DIR/mcp.pid" && \
      ! -f "$PID_FILE_DIR/pse.pid" && ! -f "$PID_FILE_DIR/dashboard.pid" ]]; then
    log "No PID files found — attempting pattern-based detection for ARRC processes..."
    for pattern in "${ARRC_PATTERNS[@]}"; do
        stop_by_pattern "$pattern"
    done
fi

# Clean up PID file directory
rm -f "$PID_FILE_DIR"/*.pid "$PID_FILE_DIR/started_services"
rmdir "$PID_FILE_DIR" 2>/dev/null || true

log "ARRC 2.0 shutdown complete."
