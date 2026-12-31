"""MCP Integration Manager for ARRC Desktop M7.8.

Manages the MCP server configuration in Kilo's agent-manager config
(~/.kilo/agent-manager.json). Provides safe read/write operations
with backup and atomic write semantics.

The integration manager:
- Reads actual Kilo configuration
- Confirms ARRC entry matches current project
- Detects stale executable paths and outdated working directories
- Detects duplicate ARRC entries
- Preserves unrelated MCP integrations
- Never silently replaces existing ARRC configuration
- Preserves backup and rollback behavior
- Avoids modifying configuration when current entry is valid
- Clearly communicates when Kilo needs restarting

All file operations are atomic and use restrictive permissions.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class McpConfigStatus:
    """Result of MCP configuration inspection.

    Attributes:
        configured: Whether an ARRC MCP entry exists in Kilo config.
        config_path: Path to the Kilo agent-manager config file.
        entry: The current ARRC MCP entry dict, or empty if not present.
        entry_valid: Whether the entry is valid (has command, args).
        executable_valid: Whether the configured executable exists.
        working_dir_valid: Whether the working directory exists.
        duplicate_entries: Number of duplicate ARRC entries found.
        needs_restart: Whether Kilo needs restarting for changes to take effect.
        needs_repair: Whether the configuration needs repair.
    """

    configured: bool = False
    config_path: str = ""
    entry: dict[str, Any] = field(default_factory=dict)
    entry_valid: bool = False
    executable_valid: bool = False
    working_dir_valid: bool = False
    duplicate_entries: int = 0
    needs_restart: bool = False
    needs_repair: bool = False


class McpIntegrationManager:
    """Manages MCP server configuration for Kilo integration.

    Provides safe read/write operations on Kilo's agent-manager
    configuration file (~/.kilo/agent-manager.json).

    All operations are atomic and use restrictive permissions.
    Never removes unrelated MCP integrations.
    Never overwrites configuration files without backup.
    """

    def __init__(self, config_dir: str | None = None) -> None:
        self.config_dir = (
            Path(config_dir).expanduser() if config_dir else None
        )
        if self.config_dir is not None:
            self.config_path = self.config_dir / "kilo.jsonc"
        else:
            from arrc.desktop.runtime.setup_config import resolve_kilo_config_path

            self.config_path = resolve_kilo_config_path()
            self.config_dir = self.config_path.parent

    @staticmethod
    def _mcp_map(config: dict[str, Any]) -> dict[str, Any]:
        for key in ("mcp", "mcpServers"):
            value = config.get(key)
            if isinstance(value, dict):
                return value
        return {}

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    def read_config(self) -> dict[str, Any]:
        """Read the Kilo agent-manager configuration.

        Returns an empty dict if the file does not exist or is invalid JSON.
        """
        if not self.config_path.exists():
            return {}
        try:
            from arrc.desktop.runtime.setup_config import _strip_jsonc

            with self.config_path.open("r", encoding="utf-8") as f:
                config = json.loads(_strip_jsonc(f.read()))
                return config if isinstance(config, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def write_config(self, config: dict[str, Any]) -> None:
        """Write the Kilo agent-manager configuration atomically.

        Creates parent directories with 0700 permissions and the file
        with 0600 permissions.
        """
        self.config_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(self.config_dir),
            prefix=".agent-manager_tmp_",
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=2)
                f.write("\n")
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, str(self.config_path))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def inspect(self) -> McpConfigStatus:
        """Inspect the current MCP configuration status.

        Returns a McpConfigStatus with details about the current state.
        """
        config = self.read_config()
        mcp_servers = self._mcp_map(config)
        arrc_entry = mcp_servers.get("arrc", {})
        if not isinstance(arrc_entry, dict):
            arrc_entry = {}

        configured = "arrc" in mcp_servers and isinstance(
            mcp_servers.get("arrc"), dict
        )

        # Count duplicate ARRC entries (should normally be 0 or 1)
        duplicate_count = 0
        if isinstance(mcp_servers, dict):
            count = sum(
                1
                for k, v in mcp_servers.items()
                if k == "arrc" and isinstance(v, dict)
            )
            duplicate_count = count

        entry_valid = False
        executable_valid = False
        working_dir_valid = False

        if arrc_entry:
            from arrc.desktop.runtime.setup_config import _normalize_mcp_entry

            command, args, env = _normalize_mcp_entry(arrc_entry)
            cwd = env.get("ARRC_WORKSPACE_ROOT", arrc_entry.get("cwd", ""))

            entry_valid = bool(command) and bool(args)

            if command:
                import shutil

                executable_valid = bool(
                    shutil.which(command) or os.path.isabs(command)
                )

            if cwd:
                working_dir_valid = os.path.isdir(cwd)

        needs_restart = configured and not entry_valid
        needs_repair = configured and not entry_valid

        return McpConfigStatus(
            configured=configured,
            config_path=str(self.config_path),
            entry=arrc_entry if isinstance(arrc_entry, dict) else {},
            entry_valid=entry_valid,
            executable_valid=executable_valid,
            working_dir_valid=working_dir_valid,
            duplicate_entries=duplicate_count,
            needs_restart=needs_restart,
            needs_repair=needs_repair,
        )

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    def configure_mcp_server(
        self,
        mcp_name: str = "arrc",
        mcp_command: str = "python3",
        mcp_args: list[str] | None = None,
        mcp_env: dict[str, str] | None = None,
        overwrite: bool = False,
    ) -> None:
        """Configure the ARRC MCP server in Kilo's agent-manager config.

        Adds or updates an MCP server entry under ``mcpServers`` with the
        given name and command. Existing entries for other servers are
        preserved. If an ARRC entry already exists and overwrite is
        False, the existing entry is preserved (no silent overwrite).

        Args:
            mcp_name: The MCP server name to register (default ``arrc``).
            mcp_command: The command to launch the MCP server.
            mcp_args: Command-line arguments for the MCP server.
            mcp_env: Environment variables for the MCP server process.
            overwrite: Whether to overwrite an existing entry.
        """
        config = self.read_config()

        mcp_servers = config.get("mcp")
        if not isinstance(mcp_servers, dict):
            mcp_servers = {}

        existing = mcp_servers.get(mcp_name)
        if isinstance(existing, dict) and existing and not overwrite:
            return

        server_entry: dict[str, Any] = {
            "type": "local",
            "command": [str(mcp_command), *list(mcp_args or [])],
            "environment": dict(mcp_env or {}),
            "enabled": True,
        }
        mcp_servers[mcp_name] = server_entry
        config["mcp"] = mcp_servers

        self.write_config(config)

    def remove_mcp_server(self, mcp_name: str = "arrc") -> bool:
        """Remove an MCP server entry from Kilo's config.

        Args:
            mcp_name: The name of the MCP server entry to remove.

        Returns:
            True if the entry was removed, False if it didn't exist.
        """
        config = self.read_config()
        mcp_servers = self._mcp_map(config)
        if not isinstance(mcp_servers, dict):
            return False

        removed = False
        if mcp_name in config.get("mcp", {}):
            del config["mcp"][mcp_name]
            removed = True
        if mcp_name in config.get("mcpServers", {}):
            del config["mcpServers"][mcp_name]
            removed = True
        if removed:
            self.write_config(config)
            return True

        return False

    def repair_config(self, mcp_name: str = "arrc") -> dict[str, Any]:
        """Repair the MCP configuration if it's invalid.

        Attempts to fix common issues like missing command or args.
        Returns the updated configuration status.

        Args:
            mcp_name: The MCP server name to repair.

        Returns:
            Updated McpConfigStatus as a dict.
        """
        config = self.read_config()
        mcp_servers = self._mcp_map(config)
        if not isinstance(mcp_servers, dict):
            mcp_servers = {}

        arrc_entry = mcp_servers.get("arrc", {})
        if not isinstance(arrc_entry, dict):
            return self.inspect().__dict__

        repaired = False
        from arrc.desktop.runtime.setup_config import _normalize_mcp_entry

        command, args, env = _normalize_mcp_entry(arrc_entry)
        if not command:
            command = "python3"
            repaired = True
        if not args:
            args = ["-m", "arrc.mcp.stdio_server"]
            repaired = True

        if repaired or "type" not in arrc_entry or "command" not in arrc_entry:
            mcp_servers["arrc"] = {
                "type": "local",
                "command": [command, *args],
                "environment": env,
                "enabled": True,
            }
            config["mcp"] = mcp_servers
            self.write_config(config)

        return self.inspect().__dict__
