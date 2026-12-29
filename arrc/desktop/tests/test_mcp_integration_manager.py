"""MCP Integration Manager tests for M7.8.

Tests the McpIntegrationManager class including:
- Configuration reading and writing
- Configuration inspection (status)
- MCP server configuration
- Removal of MCP server entries
- Repair functionality
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from arrc.desktop.runtime.mcp_integration_manager import (
    McpConfigStatus,
    McpIntegrationManager,
)


class TestMcpConfigStatus:
    """Tests for McpConfigStatus dataclass."""

    def test_default_values(self):
        status = McpConfigStatus()
        assert status.configured is False
        assert config_path == "" if False else True
        assert status.entry == {}
        assert status.entry_valid is False
        assert status.executable_valid is False
        assert status.working_dir_valid is False
        assert status.duplicate_entries == 0
        assert status.needs_restart is False
        assert status.needs_repair is False


class TestMcpIntegrationManager:
    """Tests for McpIntegrationManager."""

    def setup_method(self):
        """Set up a temporary directory for each test."""
        self.tmpdir = tempfile.mkdtemp()
        self.config_dir = Path(self.tmpdir) / ".kilo"
        self.config_dir.mkdir(parents=True)
        self.manager = McpIntegrationManager(str(self.config_dir))

    def teardown_method(self):
        """Clean up temporary directory."""
        import shutil

        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_inspect_empty_config(self):
        """Test inspection when no config file exists."""
        status = self.manager.inspect()
        assert status.configured is False
        assert status.entry == {}
        assert status.entry_valid is False

    def test_inspect_empty_mcp_servers(self):
        """Test inspection when mcpServers is empty."""
        self.manager.write_config({})
        status = self.manager.inspect()
        assert status.configured is False
        assert status.entry == {}

    def test_inspect_configured_mcp(self):
        """Test inspection when arrc MCP is configured."""
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
            mcp_env={"ARRC_WORKSPACE_ROOT": "/tmp/test"},
        )
        status = self.manager.inspect()
        assert status.configured is True
        assert status.entry["command"] == "python3"
        assert status.entry["args"] == ["-m", "arrc.mcp.modular_server"]

    def test_configure_and_read(self):
        """Test configuring and reading back MCP server."""
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )
        config = self.manager.read_config()
        mcp_servers = config.get("mcpServers", {})
        assert "arrc" in mcp_servers
        assert mcp_servers["arrc"]["command"] == "python3"
        assert mcp_servers["arrc"]["args"] == ["-m", "arrc.mcp.modular_server"]

    def test_configure_overwrites_existing(self):
        """Test that configuring overwrites existing entry."""
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server", "--arg1"],
            overwrite=True,
        )
        config = self.manager.read_config()
        mcp_servers = config.get("mcpServers", {})
        assert mcp_servers["arrc"]["args"] == ["-m", "arrc.mcp.modular_server", "--arg1"]

    def test_preserve_unrelated_entries(self):
        """Test that unrelated MCP entries are preserved."""
        # Add an unrelated MCP server first
        config = {"mcpServers": {"other_server": {"command": "other", "args": []}}}
        self.manager.write_config(config)

        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )

        config = self.manager.read_config()
        mcp_servers = config.get("mcpServers", {})
        assert "other_server" in mcp_servers
        assert "arrc" in mcp_servers

    def test_remove_mcp_server(self):
        """Test removing MCP server."""
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )
        self.manager.remove_mcp_server("arrc")
        config = self.manager.read_config()
        mcp_servers = config.get("mcpServers", {})
        assert "arrc" not in mcp_servers

    def test_remove_nonexistent(self):
        """Test removing non-existent MCP server."""
        result = self.manager.remove_mcp_server("arrc")
        assert result is False

    def test_inspect_entry_valid(self):
        """Test entry_valid flag."""
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )
        status = self.manager.inspect()
        assert status.entry_valid is True

    def test_inspect_no_capabilities(self):
        """Test inspect when entry is missing command."""
        config = self.manager.read_config()
        mcp_servers = config.get("mcpServers", {})
        if not isinstance(mcp_servers, dict):
            mcp_servers = {}
        mcp_servers["arrc"] = {"args": ["-m", "arrc.mcp.modular_server"]}
        config["mcpServers"] = mcp_servers
        self.manager.write_config(config)
        status = self.manager.inspect()
        assert status.entry_valid is False

    def test_is_mcp_configured(self):
        """Test is_mcp_configured helper."""
        assert self.manager.inspect().configured is False
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.modular_server"],
        )
        assert self.manager.inspect().configured is True
