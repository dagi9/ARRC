"""MCP Verification Engine tests for M7.8.

Tests the MCP verification engine including:
- Configuration validation
- Executable validation
- MCP initialization handshake
- Tool discovery
- Cleanup
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication, QCoreApplication
from PySide6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from arrc.desktop.runtime.mcp_verification import (
    McpVerificationEngine,
    McpVerificationError,
    VerificationResult,
)


class TestVerificationResult:
    """Tests for VerificationResult dataclass."""

    def test_default_values(self):
        result = VerificationResult()
        assert result.stage == ""
        assert result.success is False
        assert result.error_code == ""
        assert result.error_message == ""
        assert result.details == {}
        assert result.tools_discovered == []
        assert result.tool_count == 0
        assert result.initialization_valid is False
        assert result.executable_valid is False
        assert result.configuration_valid is False

    def test_to_dict(self):
        result = VerificationResult(
            stage="initialization",
            success=True,
            error_code="",
            error_message="",
            details={"key": "value"},
            tools_discovered=["tool1", "tool2"],
            tool_count=2,
            initialization_valid=True,
            executable_valid=True,
            configuration_valid=True,
        )
        d = result.__dict__
        assert d["stage"] == "initialization"
        assert d["success"] is True
        assert d["tool_count"] == 2


class TestVerificationEngine:
    """Tests for McpVerificationEngine."""

    def test_verify_empty_config(self):
        engine = McpVerificationEngine()
        result = engine.verify({})
        assert result.success is False
        assert result.stage == "configuration"
        assert result.error_code == "missing_command"

    def test_verify_no_command(self):
        engine = McpVerificationEngine()
        result = engine.verify({"capabilities": {}})
        assert result.success is False
        assert result.stage == "configuration"
        assert result.error_code == "missing_command"

    def test_verify_command_not_found(self):
        engine = McpVerificationEngine()
        result = engine.verify({"command": "nonexistent_command_xyz"})
        assert result.success is False
        assert result.stage == "executable"
        assert result.error_code == "command_not_found"

    def test_verify_valid_command(self):
        engine = McpVerificationEngine()
        result = engine.verify({"command": "python3", "args": ["--version"]})
        # Should pass executable validation at minimum
        assert result.executable_valid is True

    def test_verify_invalid_module(self):
        engine = McpVerificationEngine()
        result = engine.verify({"command": "python3", "args": ["-m", "nonexistent_module_xyz"]})
        # Python -m nonexistent_module_xyz passes executable validation
        # but fails at initialization
        assert result.success is False
        assert result.stage == "initialization"
        assert result.error_code == "initialization_timeout"

    def test_mcp_verification_error(self):
        err = McpVerificationError("test_error", "test message", {"key": "val"})
        assert err.code == "test_error"
        assert err.message == "test message"
        assert err.details == {"key": "val"}
        assert str(err) == "test message"


class TestMcpVerificationEngineIntegration:
    """Integration tests for McpVerificationEngine with real processes."""

    def test_verify_python3_help(self):
        """Verify python3 --help works as a basic executable test."""
        engine = McpVerificationEngine()
        result = engine.verify({"command": "python3", "args": ["--help"]})
        assert result.executable_valid is True

    def test_verify_modular_mcp_import(self):
        """Verify that arrc.mcp.modular_server can be imported."""
        engine = McpVerificationEngine()
        result = engine.verify(
            {
                "command": "python3",
                "args": ["-m", "arrc.mcp.modular_server"],
                "cwd": os.getcwd(),
            }
        )
        assert result.executable_valid is True, (
            f"Expected executable_valid=True, got {result.error_code}: {result.error_message}"
        )
