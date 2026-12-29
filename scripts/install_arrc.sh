#!/usr/bin/env bash
# ARRC 2.2 — Installation script
#
# Installs ARRC into an isolated Python virtual environment using one of
# three installation profiles:
#
#   core    — Core orchestration, agent system, persistence, CLI (no PySide6)
#   mcp     — Core + ModularMCP stdio server for Kilo/other MCP clients
#   desktop — Core + PySide6 graphical command center
#
# Usage:
#   ./scripts/install_arrc.sh [--profile core|mcp|desktop] [--venv PATH]
#
# Defaults: profile=core, venv=.venv (project root)
#
# Git policy: does not stage, commit, push, tag, or publish.
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$BASE_DIR"

log()  { echo "[arrc-install] $*"; }
warn() { echo "[arrc-install] WARNING: $*" >&2; }
err()  { echo "[arrc-install] ERROR: $*" >&2; exit 1; }

PROFILE="core"
VENV_DIR=".venv"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile)
            shift
            PROFILE="${1:-core}"
            ;;
        --venv)
            shift
            VENV_DIR="${1:-.venv}"
            ;;
        --help|-h)
            echo "Usage: $0 [--profile core|mcp|desktop] [--venv PATH]"
            echo ""
            echo "Profiles:"
            echo "  core    — Core orchestration only (no PySide6)"
            echo "  mcp     — Core + ModularMCP stdio server"
            echo "  desktop — Core + PySide6 graphical command center"
            exit 0
            ;;
        *)
            err "Unknown argument: $1"
            ;;
    esac
    shift
done

# ----------------------------------------------------------------------
# Validate profile
# ----------------------------------------------------------------------
case "$PROFILE" in
    core|mcp|desktop) ;;
    *) err "Invalid profile '$PROFILE'. Choose: core, mcp, or desktop." ;;
esac

# ----------------------------------------------------------------------
# 1. Check Python version (>= 3.10)
# ----------------------------------------------------------------------
if ! command -v python3 >/dev/null 2>&1; then
    err "python3 not found. Install Python 3.10+ first."
fi

PY_VERSION_FULL="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
PY_MAJOR="${PY_VERSION_FULL%.*}"
PY_MINOR="${PY_VERSION_FULL#*.}"

if [[ "$PY_MAJOR" -lt 3 ]] || { [[ "$PY_MAJOR" -eq 3 ]] && [[ "$PY_MINOR" -lt 10 ]]; }; then
    err "Python $PY_VERSION_FULL detected. ARRC requires Python 3.10+."
fi
log "Python $PY_VERSION_FULL detected (requires 3.10+)"

# ----------------------------------------------------------------------
# 2. Check system dependencies
# ----------------------------------------------------------------------
MISSING_SYS=0

if ! command -v python3-venv >/dev/null 2>&1 && ! python3 -c "import venv" >/dev/null 2>&1; then
    warn "python3-venv module not available. Virtual environment creation may fail."
    MISSING_SYS=1
fi

if [[ "$PROFILE" != "desktop" ]]; then
    # Core and MCP profiles don't require PySide6 system packages.
    :
fi

if command -v apt-get >/dev/null 2>&1; then
    # Debian/Ubuntu/Mint: check redis-server presence but don't install silently.
    if ! command -v redis-server >/dev/null 2>&1; then
        warn "redis-server not found in PATH. Redis is required for coordination services."
        warn "Install it manually: sudo apt-get install -y redis-server"
        MISSING_SYS=1
    fi
fi

if [[ "$MISSING_SYS" -ne 0 ]]; then
    warn "Some system dependencies are missing. Continue anyway? Dependencies may fail at runtime."
    log "Proceeding with installation..."
fi

# ----------------------------------------------------------------------
# 3. Respect externally managed Python environments (PEP 668)
# ----------------------------------------------------------------------
if python3 -c "import sysconfig; print(sysconfig.get_config_var('BASE_PREFIX'))" 2>/dev/null | grep -q "externally-managed"; then
    :
fi
if [[ -f /usr/lib/python*/EXTERNALLY-MANAGED ]] || python3 -m pip --version >/dev/null 2>&1 && python3 -m pip config get global.break-system-packages 2>/dev/null | grep -q "false"; then
    :
fi

# ----------------------------------------------------------------------
# 4. Create virtual environment
# ----------------------------------------------------------------------
if [[ -d "$VENV_DIR" ]]; then
    log "Virtual environment already exists at $VENV_DIR — reusing."
else
    log "Creating virtual environment at $VENV_DIR..."
    python3 -m venv "$VENV_DIR"
fi

# ----------------------------------------------------------------------
# 5. Upgrade pip in the venv
# ----------------------------------------------------------------------
log "Upgrading pip in virtual environment..."
"$VENV_DIR/bin/python" -m pip install --upgrade pip --quiet 2>/dev/null || \
    warn "pip upgrade failed (non-fatal). Continuing with existing pip."

# ----------------------------------------------------------------------
# 6. Install ARRC package + profile extras
# ----------------------------------------------------------------------
log "Installing ARRC ($PROFILE profile) from local source..."

EXTRA_DEPS=""
case "$PROFILE" in
    core)    EXTRA_DEPS="" ;;
    mcp)     EXTRA_DEPS="" ;;   # MCP server uses only stdlib + core
    desktop) EXTRA_DEPS="[desktop]" ;;
esac

if [[ -n "$EXTRA_DEPS" ]]; then
    "$VENV_DIR/bin/python" -m pip install ".$EXTRA_DEPS" --quiet
else
    "$VENV_DIR/bin/python" -m pip install . --quiet
fi

log "ARRC $PROFILE profile installed."

# ----------------------------------------------------------------------
# 7. Create local configuration directories
# ----------------------------------------------------------------------
SECRETS_DIR="${HOME}/.config/arrc"
if [[ ! -d "$SECRETS_DIR" ]]; then
    log "Creating secrets directory $SECRETS_DIR (mode 700)..."
    mkdir -p "$SECRETS_DIR"
    chmod 700 "$SECRETS_DIR"
else
    log "Secrets directory $SECRETS_DIR already exists — preserving."
fi

# ----------------------------------------------------------------------
# 8. Copy example configuration safely (never overwrite existing)
# ----------------------------------------------------------------------
ENV_FILE=".env"
if [[ -f "$ENV_FILE" ]]; then
    log "$ENV_FILE already exists — preserving existing configuration."
else
    if [[ -f "config/env.example" ]]; then
        log "Copying config/env.example to .env (review and fill in your values)..."
        cp "config/env.example" "$ENV_FILE"
        chmod 600 "$ENV_FILE"
    else
        warn "config/env.example not found. Skipping .env creation."
    fi
fi

# ----------------------------------------------------------------------
# 9. Create a minimal secrets.env placeholder if absent (no real secrets)
# ----------------------------------------------------------------------
SECRETS_FILE="$SECRETS_DIR/secrets.env"
if [[ ! -f "$SECRETS_FILE" ]]; then
    cat > "$SECRETS_FILE" <<'EOF'
# ARRC LiteLLM proxy credentials (optional)
# Loaded by scripts/start_arrc.sh for LiteLLM proxy authentication.
# Fill in your own values. Never commit this file.
# LITELLM_MASTER_KEY=your-master-key-here
EOF
    chmod 600 "$SECRETS_FILE"
    log "Created $SECRETS_FILE (mode 600). Fill in your LiteLLM master key if needed."
else
    log "$SECRETS_FILE already exists — preserving existing secrets."
fi

# ----------------------------------------------------------------------
# 10. Verify installation
# ----------------------------------------------------------------------
log "Verifying ARRC installation..."
"$VENV_DIR/bin/python" -c "import arrc; print('arrc', arrc.__version__, 'imported successfully')" || \
    err "ARRC import verification failed."

"$VENV_DIR/bin/python" -c "
from arrc.core.orchestrator import Orchestrator
from arrc.core.task import Task, TaskStatus
from arrc.persistence.database import Database
print('Core modules import OK')
" || err "Core module import verification failed."

"$VENV_DIR/bin/python" -c "
from arrc.mcp.stdio_server import main as mcp_main
print('MCP stdio server import OK')
" || err "MCP module import verification failed."

# ----------------------------------------------------------------------
# 11. Next steps
# ----------------------------------------------------------------------
echo ""
echo "========================================================================"
echo "ARRC $PROFILE profile installation complete."
echo "========================================================================"
echo ""
echo "Virtual environment: $VENV_DIR"
echo "To activate:         source $VENV_DIR/bin/activate"
echo ""
echo "Configuration:"
echo "  - Review and edit .env (copied from config/env.example)"
echo "  - Set NVIDIA_API_KEY in .env or ~/.config/arrc/secrets.env"
echo "  - Secrets file: $SECRETS_DIR/secrets.env (mode 600)"
echo ""
echo "Launch commands (after activating the venv):"
echo "  Core:      python -m arrc.core.orchestrator_entry"
echo "  MCP:       python -m arrc.mcp.stdio_server"
echo "  Desktop:   python -m arrc.desktop.main   (requires [desktop] profile)"
echo "  System:    ./scripts/start_arrc.sh       (starts Redis, LiteLLM, Core, MCP, Dashboard)"
echo ""
echo "Tests:"
echo "  python3 tests/test_core.py"
echo ""
echo "Documentation:"
echo "  docs/INSTALLATION.md"
echo "  docs/KILO_INTEGRATION.md"
echo "  docs/CONFIGURATION.md"
echo "  docs/TROUBLESHOOTING.md"
echo ""
echo "Important:"
echo "  - All inference routes through GatewayClient -> LiteLLM -> NVIDIA NIM."
echo "  - Strict \$0 inference policy: no paid inference, no automatic fallback."
echo "  - Maximum 7 agents (including orchestrator)."
echo "  - Never commit .env or any file containing real secrets."
echo ""
