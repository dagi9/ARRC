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
import sys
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
KILO_CONFIG_DIR = Path.home() / ".config" / "kilo"
KILO_LEGACY_CONFIG_DIR = Path.home() / ".kilo"
KILO_LEGACY_AGENT_MANAGER_CONFIG = KILO_LEGACY_CONFIG_DIR / "agent-manager.json"


def resolve_kilo_config_path() -> Path:
    """Resolve the active Kilo configuration file."""
    env_path = os.environ.get("KILO_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    config_dir = Path(
        os.environ.get("KILO_CONFIG_DIR", str(KILO_CONFIG_DIR))
    ).expanduser()
    for candidate in (
        "kilo.jsonc",
        "kilo.json",
        "opencode.jsonc",
        "opencode.json",
        "config.json",
    ):
        path = config_dir / candidate
        if path.exists():
            return path
    return config_dir / "kilo.jsonc"


def _strip_jsonc(text: str) -> str:
    """Strip JSONC comments and trailing commas."""
    out: list[str] = []
    i = 0
    in_string = False
    escape = False
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            i += 2
            while i < len(text) and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < len(text) and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    # Remove trailing commas before closing braces/brackets
    result: list[str] = []
    in_string = False
    escape = False
    for idx, ch in enumerate(cleaned):
        if in_string:
            result.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            result.append(ch)
            continue
        if ch == ",":
            j = idx + 1
            while j < len(cleaned) and cleaned[j] in " \t\r\n":
                j += 1
            if j < len(cleaned) and cleaned[j] in "}]":
                continue
        result.append(ch)
    return "".join(result)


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

    The key is stored under both ``NVIDIA_API_KEY`` and ``NVIDIA_NIM_API_KEY``
    so that all components (LiteLLM, nvidia_nim provider, ARRC) can find it.
    """
    write_secret_env("NVIDIA_API_KEY", api_key, path)
    write_secret_env("NVIDIA_NIM_API_KEY", api_key, path)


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
    """Check whether LiteLLM proxy is reachable.

    Sends the configured LiteLLM master key when available and treats
    HTTP 401/403 as reachable (the proxy is up but requires auth).
    """
    import socket
    import urllib.error
    import urllib.request

    secrets = read_secret_env()
    token = secrets.get("LITELLM_MASTER_KEY", "") or os.getenv(
        "LITELLM_MASTER_KEY", ""
    )
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    try:
        req = urllib.request.Request(
            base_url.rstrip("/") + "/health",
            method="GET",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if resp.status == 200:
                return EnvironmentCheck(
                    name="LiteLLM",
                    available=True,
                    detail=f"LiteLLM at {base_url}",
                )
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return EnvironmentCheck(
                name="LiteLLM",
                available=True,
                detail=f"LiteLLM at {base_url} (authentication required)",
            )
    except (OSError, urllib.error.URLError, TimeoutError):
        pass
    else:
        pass
    # Fall back to a TCP reachability check
    try:
        from urllib.parse import urlparse

        parsed = urlparse(base_url)
        host = parsed.hostname or "localhost"
        port = parsed.port or 4000
        with socket.create_connection((host, port), timeout=2.0):
            return EnvironmentCheck(
                name="LiteLLM",
                available=True,
                detail=f"LiteLLM at {base_url}",
            )
    except (OSError, socket.timeout):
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
    """Check whether the Kilo configuration exists."""
    config_path = resolve_kilo_config_path()
    if config_path.parent.exists():
        return EnvironmentCheck(
            name="Kilo config directory",
            available=True,
            detail=str(config_path.parent),
        )
    return EnvironmentCheck(
        name="Kilo config directory",
        available=False,
        detail=f"Kilo config directory not found: {config_path.parent}",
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


def load_secrets_env() -> dict[str, str]:
    """Load the ARRC secrets environment as a dictionary."""
    return read_secret_env()


def read_kilo_config() -> dict[str, Any]:
    """Read the active Kilo configuration file (JSONC-aware)."""
    config_path = resolve_kilo_config_path()
    if not config_path.exists():
        return {}
    try:
        with config_path.open("r", encoding="utf-8") as f:
            return json.loads(_strip_jsonc(f.read()))
    except (json.JSONDecodeError, OSError):
        return {}


def write_kilo_config(
    config: dict[str, Any], config_path: Path | None = None
) -> None:
    """Write the Kilo configuration atomically with a backup."""
    path = config_path or resolve_kilo_config_path()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.exists():
        backup = path.with_suffix(path.suffix + ".arrc.bak")
        if not backup.exists():
            try:
                shutil.copy2(path, backup)
                os.chmod(backup, 0o600)
            except OSError:
                pass
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=".kilo_config_tmp_",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _get_kilo_mcp_map(config: dict[str, Any]) -> dict[str, Any]:
    """Return the MCP server mapping from current or legacy config."""
    for key in ("mcp", "mcpServers"):
        mcp_servers = config.get(key)
        if isinstance(mcp_servers, dict):
            return mcp_servers
    return {}


def _normalize_mcp_entry(entry: dict[str, Any]) -> tuple[str, list[str], dict[str, str]]:
    """Return (command, args, environment) from a Kilo MCP entry."""
    command = entry.get("command", "")
    args: list[str] = []
    env: dict[str, str] = {}
    if isinstance(command, list):
        if command:
            args = [str(item) for item in command[1:]]
            command = str(command[0])
        else:
            command = ""
    elif not isinstance(command, str):
        command = ""
    raw_args = entry.get("args")
    if isinstance(raw_args, list) and raw_args:
        args = [str(item) for item in raw_args]
    elif isinstance(raw_args, str) and raw_args:
        args = [raw_args]
    raw_env = entry.get("environment", entry.get("env", {}))
    if isinstance(raw_env, dict):
        env = {str(k): str(v) for k, v in raw_env.items()}
    return command, args, env


def configure_mcp_server(
    mcp_name: str = "arrc",
    mcp_command: str = "python3",
    mcp_args: list[str] | None = None,
    mcp_env: dict[str, str] | None = None,
    config_dir: str | Path | None = None,
    overwrite: bool = False,
) -> None:
    """Configure the ARRC MCP server in Kilo's configuration.

    Writes the modern Kilo schema under ``mcp``:
    ``{"type": "local", "command": [cmd, ...], "environment": {...}}``.
    Existing valid entries are not overwritten unless ``overwrite`` is True.
    """
    if config_dir is not None:
        config_path = Path(config_dir) / "kilo.jsonc"
    else:
        config_path = resolve_kilo_config_path()

    if config_path.exists():
        try:
            with config_path.open("r", encoding="utf-8") as f:
                config = json.loads(_strip_jsonc(f.read()))
            if not isinstance(config, dict):
                config = {}
        except (json.JSONDecodeError, OSError):
            config = {}
    else:
        config = {}

    mcp_servers = config.get("mcp")
    if not isinstance(mcp_servers, dict):
        mcp_servers = {}

    existing = mcp_servers.get(mcp_name)
    if isinstance(existing, dict) and not overwrite:
        command, args, _ = _normalize_mcp_entry(existing)
        if existing.get("type", "local") == "local" and command and args:
            return

    server_entry: dict[str, Any] = {
        "type": "local",
        "command": [str(mcp_command), *list(mcp_args or [])],
        "environment": dict(mcp_env or {}),
        "enabled": True,
    }
    mcp_servers[mcp_name] = server_entry
    config["mcp"] = mcp_servers
    write_kilo_config(config, config_path)


def is_mcp_configured(mcp_name: str = "arrc") -> bool:
    """Check whether an MCP server entry exists for the given name."""
    config = read_kilo_config()
    mcp_servers = _get_kilo_mcp_map(config)
    entry = mcp_servers.get(mcp_name)
    if not isinstance(entry, dict):
        return False
    command, args, _ = _normalize_mcp_entry(entry)
    return bool(command and args)


KILO_ARR_MODEL_ID = "nim/nemotron-3.5-super-vl-120b-a12b"
KILO_ARR_PROVIDER_ID = "arrc"
KILO_ARR_AGENT_MODEL = f"{KILO_ARR_PROVIDER_ID}/{KILO_ARR_MODEL_ID}"


def ensure_kilo_provider_configured() -> tuple[bool, bool, str]:
    """Ensure Kilo has a LiteLLM-backed ARRC provider/model configured."""
    config = read_kilo_config()
    provider = config.get("provider")
    if not isinstance(provider, dict):
        provider = {}

    arrc_provider = provider.get(KILO_ARR_PROVIDER_ID)
    if not isinstance(arrc_provider, dict):
        arrc_provider = {}
    options = arrc_provider.get("options")
    if not isinstance(options, dict):
        options = {}
    options["baseURL"] = "http://localhost:4000/v1"
    token = load_secrets_env().get("LITELLM_MASTER_KEY", "")
    if token:
        options["apiKey"] = token
    elif not options.get("apiKey"):
        options["apiKey"] = "local"
    arrc_provider["options"] = options

    models = arrc_provider.get("models")
    if not isinstance(models, dict):
        models = {}
    models.setdefault(KILO_ARR_MODEL_ID, {"name": "ARRC Orchestrator"})
    arrc_provider["models"] = models
    provider[KILO_ARR_PROVIDER_ID] = arrc_provider
    config["provider"] = provider

    changed = True
    existing = read_kilo_config()
    if existing.get("provider", {}).get(KILO_ARR_PROVIDER_ID) == arrc_provider:
        changed = False
    if changed:
        try:
            write_kilo_config(config)
        except Exception as exc:  # noqa: BLE001
            return False, False, f"Failed to configure Kilo ARRC provider: {exc}"
    return True, changed, f"ARRC provider configured ({KILO_ARR_PROVIDER_ID}/{KILO_ARR_MODEL_ID})"


def ensure_kilo_agent_config() -> tuple[bool, bool, str]:
    """Create the global Kilo primary agent that drives ARRC orchestration."""
    agent_path = resolve_kilo_config_path().parent / "agent" / "arrc.md"

    content = f"""---
description: ARRC orchestrator — plans and delegates work to ARRC agents through the ARRC MCP bridge
mode: primary
model: {KILO_ARR_AGENT_MODEL}
---

You are the ARRC Orchestrator agent inside Kilo. You are the user's single
prompt interface for ARRC. Your job is to understand the user's objective and
delegate it to ARRC agents — not to implement the work yourself.

Rules:
1. Do not edit files or implement code directly unless the user explicitly asks
   for a quick answer rather than delegation.
2. Turn the user's request into a concise task description and submit it with
   the ARRC `arrc.submit_task` tool. Always include the current project folder
   as the `workspace` argument when you know it.
3. Include project/workspace context when available. If the user has a project
   selected in ARRC, rely on their workspace; otherwise ask for the missing
   context before submitting.
4. After submitting, report the returned task ID and check progress with
   `arrc.task_status` when appropriate.
5. Never claim work completed unless ARRC reports success.
"""
    try:
        if agent_path.exists() and agent_path.read_text(encoding="utf-8") == content:
            return True, False, f"Kilo ARRC agent already exists at {agent_path}"
        agent_path.parent.mkdir(parents=True, exist_ok=True)
        agent_path.write_text(content, encoding="utf-8")
        os.chmod(agent_path, 0o600)
        return True, True, f"Kilo ARRC agent updated at {agent_path}"
    except OSError as exc:
        return False, False, f"Failed to create Kilo ARRC agent: {exc}"


def ensure_kilo_mcp_configured(mcp_name: str = "arrc") -> tuple[bool, bool, str]:
    """Ensure the ARRC MCP entry exists in the active Kilo configuration.

    Returns ``(configured, changed, message)``.
    """
    config = read_kilo_config()
    mcp_servers = _get_kilo_mcp_map(config)
    existing = mcp_servers.get(mcp_name)
    if isinstance(existing, dict):
        command, args, _ = _normalize_mcp_entry(existing)
        if existing.get("type", "local") == "local" and command and args:
            return True, False, f"ARRC MCP server already configured ({command})"

    backend = "local"
    env = {
        "ARRC_WORKSPACE_ROOT": str(PROJECT_ROOT),
        "PYTHONPATH": str(PROJECT_ROOT),
    }
    try:
        configure_mcp_server(
            mcp_name=mcp_name,
            mcp_command=sys.executable or "python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
            mcp_env=env,
            overwrite=isinstance(existing, dict),
        )
    except Exception as exc:  # noqa: BLE001
        return False, False, f"Failed to configure ARRC MCP server: {exc}"
    return (
        True,
        True,
        f"ARRC MCP server configured in {resolve_kilo_config_path()}",
    )


# ------------------------------------------------------------------
# Setup state
# ------------------------------------------------------------------


def build_setup_state() -> SetupState:
    """Build a :class:`SetupState` from the current environment.

    Reads existing configuration from disk without modifying anything.
    """
    secrets = read_secret_env()
    kilo_config = read_kilo_config()
    mcp_servers = _get_kilo_mcp_map(kilo_config)

    arrc_mcp = mcp_servers.get("arrc", {})
    mcp_endpoint = ""
    if isinstance(arrc_mcp, dict):
        cmd, args, _ = _normalize_mcp_entry(arrc_mcp)
        mcp_endpoint = " ".join([cmd, *args]).strip()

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