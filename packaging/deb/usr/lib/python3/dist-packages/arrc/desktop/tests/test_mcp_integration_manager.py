"""MCP Integration Manager tests for M7.8 (Kilo mcp schema)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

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
        self.tmpdir = tempfile.mkdtemp()
        self.config_dir = Path(self.tmpdir) / ".kilo"
        self.config_dir.mkdir(parents=True)
        self.manager = McpIntegrationManager(str(self.config_dir))

    def teardown_method(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_inspect_empty_config(self):
        status = self.manager.inspect()
        assert status.configured is False
        assert status.entry == {}
        assert status.entry_valid is False

    def test_inspect_empty_mcp_servers(self):
        self.manager.write_config({})
        status = self.manager.inspect()
        assert status.configured is False
        assert status.entry == {}

    def test_inspect_configured_mcp(self):
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
            mcp_env={"ARRC_WORKSPACE_ROOT": "/tmp/test"},
        )
        status = self.manager.inspect()
        assert status.configured is True
        assert status.entry["type"] == "local"
        assert status.entry["command"] == ["python3", "-m", "arrc.mcp.stdio_server"]
        assert status.entry_valid is True

    def test_configure_and_read(self):
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )
        config = self.manager.read_config()
        mcp_servers = config.get("mcp", {})
        assert "arrc" in mcp_servers
        assert mcp_servers["arrc"]["command"] == ["python3", "-m", "arrc.mcp.stdio_server"]

    def test_configure_overwrites_existing(self):
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server", "--arg1"],
            overwrite=True,
        )
        config = self.manager.read_config()
        mcp_servers = config.get("mcp", {})
        assert mcp_servers["arrc"]["command"] == [
            "python3",
            "-m",
            "arrc.mcp.stdio_server",
            "--arg1",
        ]

    def test_preserve_unrelated_entries(self):
        config = {
            "permission": {"read": {"*": "allow"}},
            "mcp": {"penpot": {"type": "remote", "url": "https://example.com"}},
        }
        self.manager.write_config(config)

        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )

        config = self.manager.read_config()
        assert config["permission"] == {"read": {"*": "allow"}}
        assert "penpot" in config["mcp"]
        assert "arrc" in config["mcp"]

    def test_remove_mcp_server(self):
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )
        self.manager.remove_mcp_server("arrc")
        config = self.manager.read_config()
        assert "arrc" not in config.get("mcp", {})

    def test_remove_nonexistent(self):
        assert self.manager.remove_mcp_server("arrc") is False

    def test_inspect_entry_valid(self):
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )
        assert self.manager.inspect().entry_valid is True

    def test_inspect_no_capabilities(self):
        config = self.manager.read_config()
        mcp_servers = config.get("mcp", {})
        mcp_servers["arrc"] = {"type": "local", "command": ["python3"]}
        config["mcp"] = mcp_servers
        self.manager.write_config(config)
        assert self.manager.inspect().entry_valid is False

    def test_is_mcp_configured(self):
        assert self.manager.inspect().configured is False
        self.manager.configure_mcp_server(
            mcp_name="arrc",
            mcp_command="python3",
            mcp_args=["-m", "arrc.mcp.stdio_server"],
        )
        assert self.manager.inspect().configured is True

    def test_jsonc_read(self):
        self.manager.config_path.write_text(
            '{\n  // comment\n  "mcp": {\n    "arrc": {\n'
            '      "type": "local",\n'
            '      "command": ["python3", "-m", "arrc.mcp.stdio_server"],\n'
            '    },\n  },\n}\n',
            encoding="utf-8",
        )
        status = self.manager.inspect()
        assert status.configured is True
        assert status.entry_valid is True
