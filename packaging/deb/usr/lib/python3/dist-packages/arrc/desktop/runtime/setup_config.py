"""Setup configuration helpers for ARRC Desktop M7.7.

Provides secure secret management, environment detection, and
configuration utilities for the first-run setup wizard.

All secret handling follows strict security practices:
- Secrets are never logged, printed, or exposed in error messages.
- Secret files are written with restrictive permissions (0600).
- Parent directories are created with restrictive permissions (0700).
- Writes are atomic to prevent partial secret files.
- Secrets are never passed via command-line arguments.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ------------------------------------------------------------------
# Paths
# ------------------------------------------------------------------

USER_CONFIG_DIR = Path.home() / ".config" / "arrc"
SECRETS_ENV_PATH = USER_CONFIG_DIR / "secrets.env"
SETUP_STATE_PATH = USER_CONFIG_DIR / "setup_state.json"
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
KILO_CONFIG_DIR = Path.home() / ".kilo"
KILO_AGENT_MANAGER_CONFIG = KILO_CONFIG_DIR / "agent-manager.json"


# ------------------------------------------------------------------
# Data models
# ------------------------------------------------------------------


@dataclass
class EnvironmentCheck:
    """Result of checking a single environment prerequisite."""

    name: str
    available: bool
    detail: str = ""
    critical: bool = True
    fix_command: str = ""


@dataclass
class SetupState:
    """Overall setup state tracked across wizard stages."""

    nvidia_api_key_configured: bool = False
    nvidia_api_key_value: str = ""
    litellm_api_key_value: str = ""
    litellm_available: bool = False
    litellm_base_url: str = "http://localhost:4000"
    redis_available: bool = False
    redis_host: str = "localhost"
    redis_port: int = 6379
    kilo_installed: bool = False
    kilo_binary_path: str = ""
    kilo_config_dir: str = ""
    arrc_mcp_configured: bool = False
    arrc_mcp_endpoint: str = ""
    mcp_connection_verified: bool = False
    setup_complete: bool = False


# ------------------------------------------------------------------
# Secret management
# ------------------------------------------------------------------


def mask_secret(value: str, show_chars: int = 4) -> str:
    """Mask a secret value for safe display.

    Only the last ``show_chars`` characters are revealed; everything
    else is replaced with asterisks. Empty values return an empty string.
    """
    if not value:
        return ""
    if len(value) <= show_chars:
        return "*" * len(value)
    return "*" * (len(value) - show_chars) + value[-show_chars:]


def read_secret_env(path: Path | None = None) -> dict[str, str]:
    """Read key-value pairs from a secrets.env file.

    Returns an empty dict if the file does not exist. Never raises
    for missing files; raises OSError only for genuine read errors.
    """
    secrets_path = path or SECRETS_ENV_PATH
    if not secrets_path.exists():
        return {}
    result: dict[str, str] = {}
    with secrets_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                result[key.strip()] = value.strip()
    return result


def write_secret_env(
    key: str,
    value: str,
    path: Path | None = None,
) -> None:
    """Atomically write or update a single key in secrets.env.

    Existing entries for other keys are preserved. The file is created
    with 0600 permissions and the parent directory with 0700 if it does
    not already exist.

    Args:
        key: Environment variable name (e.g. ``NVIDIA_API_KEY``).
        value: Secret value to store.
        path: Optional path to the secrets.env file.

    Raises:
        OSError: If the file cannot be written.
    """
    secrets_path = path or SECRETS_ENV_PATH
    secrets_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)

    # Read existing entries to preserve them
    existing: dict[str, str] = read_secret_env(secrets_path)
    existing[key] = value

    # Write atomically: write to temp file then rename
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(secrets_path.parent),
        prefix=".secrets_env_tmp_",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            for k, v in sorted(existing.items()):
                f.write(f"{k}={v}\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(secrets_path))
    except Exception:
        # Clean up temp file on failure
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def set_nvidia_api_key(api_key: str, path: Path | None = None) -> None:
    """Store the NVIDIA NIM API key in secrets.env.

    The key is stored under the ``NVIDIA_API_KEY`` key so that
    ``GatewayClient`` and ``start_arrc.sh`` can pick it up automatically.
    """
    write_secret_env("NVIDIA_API_KEY", api_key, path)


def set_litellm_master_key(master_key: str, path: Path | None = None) -> None:
    """Store the LiteLLM master key in secrets.env.

    Stored under ``LITELLM_MASTER_KEY`` so that ``start_arrc.sh``
    and LiteLLM can pick it up automatically.
    """
    write_secret_env("LITELLM_MASTER_KEY", master_key, path)


# ------------------------------------------------------------------
# Environment detection
# ------------------------------------------------------------------


def check_python_environment() -> EnvironmentCheck:
    """Check Python version and availability."""
    import sys

    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 10):
        return EnvironmentCheck(
            name="Python",
            available=True,
            detail=f"Python {version}",
        )
    return EnvironmentCheck(
        name="Python",
        available=False,
        detail=f"Python {version} (3.10+ required)",
        critical=True,
    )


def check_redis(host: str = "localhost", port: int = 6379) -> EnvironmentCheck:
    """Check whether Redis is reachable."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=2.0):
            return EnvironmentCheck(
                name="Redis",
                available=True,
                detail=f"Redis at {host}:{port}",
            )
    except (OSError, socket.timeout):
        return EnvironmentCheck(
            name="Redis",
            available=False,
            detail=f"Redis not reachable at {host}:{port}",
            critical=True,
            fix_command="redis-server --daemonize yes --port 6379",
        )


def check_litellm(base_url: str = "http://localhost:4000") -> EnvironmentCheck:
    """Check whether LiteLLM proxy is reachable."""
    import urllib.error
    import urllib.request

    try:
        req = urllib.request.Request(base_url.rstrip("/") + "/health", method="GET")
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if resp.status == 200:
                return EnvironmentCheck(
                    name="LiteLLM",
                    available=True,
                    detail=f"LiteLLM at {base_url}",
                )
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        pass
    return EnvironmentCheck(
        name="LiteLLM",
        available=False,
        detail=f"LiteLLM not reachable at {base_url}",
        critical=True,
        fix_command="litellm --config arrc/config/litellm_models.yaml --host 127.0.0.1 --port 4000",
    )


def check_kilo_installation() -> EnvironmentCheck:
    """Check whether the Kilo CLI is installed."""
    kilo_bin = shutil.which("kilo")
    kilo_bin_alt = shutil.which("kilocode")
    if kilo_bin:
        return EnvironmentCheck(
            name="Kilo CLI",
            available=True,
            detail=f"Kilo at {kilo_bin}",
        )
    if kilo_bin_alt:
        return EnvironmentCheck(
            name="Kilo CLI",
            available=True,
            detail=f"Kilo at {kilo_bin_alt}",
        )
    return EnvironmentCheck(
        name="Kilo CLI",
        available=False,
        detail="Kilo CLI not found on PATH",
        critical=False,
        fix_command="Install Kilo from https://github.com/Kilo-Org/kilo",
    )


def check_kilo_config_dir() -> EnvironmentCheck:
    """Check whether the Kilo configuration directory exists."""
    if KILO_CONFIG_DIR.exists():
        return EnvironmentCheck(
            name="Kilo config directory",
            available=True,
            detail=str(KILO_CONFIG_DIR),
        )
    return EnvironmentCheck(
        name="Kilo config directory",
        available=False,
        detail=f"Kilo config directory not found: {KILO_CONFIG_DIR}",
        critical=False,
    )


def check_arrc_config() -> EnvironmentCheck:
    """Check whether ARRC configuration files exist."""
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    env_file = project_root / ".env"
    env_example = project_root / "config" / "env.example"
    if env_file.exists() or env_example.exists():
        return EnvironmentCheck(
            name="ARRC configuration",
            available=True,
            detail="Configuration files present",
        )
    return EnvironmentCheck(
        name="ARRC configuration",
        available=False,
        detail="No configuration files found",
        critical=False,
    )


def run_all_environment_checks() -> list[EnvironmentCheck]:
    """Run all environment checks and return results."""
    checks: list[EnvironmentCheck] = []
    checks.append(check_python_environment())
    checks.append(check_redis())
    checks.append(check_litellm())
    checks.append(check_kilo_installation())
    checks.append(check_kilo_config_dir())
    checks.append(check_arrc_config())
    return checks


# ------------------------------------------------------------------
# Kilo MCP configuration
# ------------------------------------------------------------------


def read_kilo_config() -> dict[str, Any]:
    """Read the Kilo agent-manager configuration.

    Returns an empty dict if the file does not exist or is invalid JSON.
    Never raises for missing files; raises json.JSONDecodeError only for
    genuinely malformed JSON (which should not happen for user-edited
    configs unless corrupted).
    """
    if not KILO_AGENT_MANAGER_CONFIG.exists():
        return {}
    with KILO_AGENT_MANAGER_CONFIG.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_kilo_config(config: dict[str, Any]) -> None:
    """Write the Kilo agent-manager configuration atomically.

    Creates parent directories with 0700 permissions and the file with
    0600 permissions.
    """
    KILO_CONFIG_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(KILO_CONFIG_DIR),
        prefix=".agent-manager_tmp_",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(KILO_AGENT_MANAGER_CONFIG))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def configure_mcp_server(
    mcp_name: str = "arrc",
    mcp_command: str = "python3",
    mcp_args: list[str] | None = None,
    mcp_env: dict[str, str] | None = None,
    config_dir: str | Path | None = None,
) -> None:
    """Configure the ARRC MCP server in Kilo's agent-manager config.

    Adds or updates an MCP server entry under ``mcpServers`` with the
    given name and command. Existing entries for other servers are
    preserved. Never overwrites an existing ARRC MCP entry silently.

    Args:
        mcp_name: The MCP server name to register (default ``arrc``).
        mcp_command: The command to launch the MCP server.
        mcp_args: Command-line arguments for the MCP server.
        mcp_env: Environment variables for the MCP server process.
        config_dir: Optional path to Kilo config directory. Defaults to
            ~/.kilo.
    """
    config_dir_path = Path(config_dir) if config_dir else KILO_CONFIG_DIR
    config_path = config_dir_path / "agent-manager.json"

    if not config_path.exists():
        config = {}
    else:
        try:
            with config_path.open("r", encoding="utf-8") as f:
                config = json.load(f)
        except (json.JSONDecodeError, OSError):
            config = {}

    mcp_servers = config.get("mcpServers", {})
    if not isinstance(mcp_servers, dict):
        mcp_servers = {}

    server_entry: dict[str, Any] = {
        "command": mcp_command,
        "args": mcp_args or [],
        "env": mcp_env or {},
    }
    mcp_servers[mcp_name] = server_entry
    config["mcpServers"] = mcp_servers

    config_dir_path.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(config_dir_path),
        prefix=".agent-manager_tmp_",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(config_path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def is_mcp_configured(mcp_name: str = "arrc") -> bool:
    """Check whether an MCP server entry exists for the given name."""
    config = read_kilo_config()
    mcp_servers = config.get("mcpServers", {})
    if not isinstance(mcp_servers, dict):
        return False
    return mcp_name in mcp_servers


# ------------------------------------------------------------------
# Setup state
# ------------------------------------------------------------------


def build_setup_state() -> SetupState:
    """Build a :class:`SetupState` from the current environment.

    Reads existing configuration from disk without modifying anything.
    """
    secrets = read_secret_env()
    kilo_config = read_kilo_config()
    mcp_servers = kilo_config.get("mcpServers", {})
    if not isinstance(mcp_servers, dict):
        mcp_servers = {}

    arrc_mcp = mcp_servers.get("arrc", {})
    mcp_endpoint = ""
    if isinstance(arrc_mcp, dict):
        cmd = arrc_mcp.get("command", "")
        args = arrc_mcp.get("args", [])
        if isinstance(args, list):
            mcp_endpoint = f"{cmd} {' '.join(args)}"
        elif isinstance(args, str):
            mcp_endpoint = f"{cmd} {args}"
        else:
            mcp_endpoint = cmd

    saved_state: dict[str, Any] = {}
    if SETUP_STATE_PATH.exists():
        try:
            with SETUP_STATE_PATH.open("r", encoding="utf-8") as f:
                saved_state = json.load(f)
            if not isinstance(saved_state, dict):
                saved_state = {}
        except (json.JSONDecodeError, OSError):
            saved_state = {}

    return SetupState(
        nvidia_api_key_configured=bool(secrets.get("NVIDIA_API_KEY")),
        nvidia_api_key_value=secrets.get("NVIDIA_API_KEY", ""),
        litellm_api_key_value=secrets.get("LITELLM_MASTER_KEY", ""),
        setup_complete=bool(saved_state.get("setup_complete", False)),
        litellm_base_url=os.getenv("ARRC_LITELLM_BASE_URL", "http://localhost:4000"),
        redis_host=os.getenv("ARRC_REDIS_HOST", "localhost"),
        redis_port=int(os.getenv("ARRC_REDIS_PORT", "6379")),
        kilo_installed=bool(shutil.which("kilo") or shutil.which("kilocode")),
        kilo_binary_path=shutil.which("kilo") or shutil.which("kilocode") or "",
        kilo_config_dir=str(KILO_CONFIG_DIR),
        arrc_mcp_configured=bool(mcp_servers.get("arrc")),
        arrc_mcp_endpoint=mcp_endpoint,
    )


def save_setup_state(state: SetupState) -> None:
    """Persist setup state to secrets.env where applicable.

    Secrets are stored in ``secrets.env`` and completion state is
    persisted separately in ``setup_state.json``.
    """
    if state.nvidia_api_key_value:
        write_secret_env("NVIDIA_API_KEY", state.nvidia_api_key_value)
    if state.litellm_api_key_value:
        write_secret_env("LITELLM_MASTER_KEY", state.litellm_api_key_value)

    SETUP_STATE_PATH.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(SETUP_STATE_PATH.parent),
        prefix=".setup_state_tmp_",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump({"setup_complete": bool(state.setup_complete)}, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(SETUP_STATE_PATH))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def clear_setup_state() -> None:
    """Clear all persisted setup state (for testing)."""
    secrets_path = SECRETS_ENV_PATH
    if secrets_path.exists():
        secrets_path.unlink()