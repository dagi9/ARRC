"""Tests for the stdio MCP server (Kilo integration).

Verifies:
- JSON-RPC initialize handshake returns server capabilities
- tools/list returns the bash.execute tool
- tools/call bash.execute actually executes a real command
- mcp.health returns module health
- mcp.discover lists registered modules
- Logs go to stderr, not stdout (clean JSON-RPC)
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _rpc(method: str, params: dict | None = None, req_id: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})


def _run_stdio(messages: list[str]) -> list[dict]:
    """Send JSON-RPC messages to the stdio server and parse responses."""
    input_text = "\n".join(messages) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "arrc.mcp.stdio_server"],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=10,
        cwd=str(Path(__file__).resolve().parent.parent),
    )
    responses = []
    for line in proc.stdout.strip().split("\n"):
        line = line.strip()
        if line:
            responses.append(json.loads(line))
    return responses, proc.stderr


def test_initialize():
    """Initialize handshake returns server info and capabilities."""
    responses, stderr = _run_stdio([_rpc("initialize", {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1.0"},
    }, 1)])
    assert len(responses) == 1
    assert responses[0]["jsonrpc"] == "2.0"
    assert responses[0]["id"] == 1
    assert "result" in responses[0]
    assert responses[0]["result"]["serverInfo"]["name"] == "arrc-mcp"
    assert responses[0]["result"]["protocolVersion"] == "2024-11-05"
    print("PASS: test_initialize")


def test_tools_list():
    """tools/list returns bash.execute tool."""
    responses, _ = _run_stdio([
        _rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {}}, 1),
        _rpc("tools/list", {}, 2),
    ])
    assert responses[1]["id"] == 2
    tools = responses[1]["result"]["tools"]
    assert len(tools) >= 1
    bash_tool = [t for t in tools if t["name"] == "bash.execute"]
    assert len(bash_tool) == 1
    assert "inputSchema" in bash_tool[0]
    assert "command" in bash_tool[0]["inputSchema"]["required"]
    print("PASS: test_tools_list")


def test_tools_call_bash():
    """tools/call bash.execute actually executes a real command."""
    responses, _ = _run_stdio([
        _rpc("initialize", {"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{}}, 1),
        _rpc("tools/list", {}, 2),
        _rpc("tools/call", {
            "name": "bash.execute",
            "arguments": {
                "command": "printf",
                "args": ["%s-%s", "mcp", "works"],
                "cwd": str(Path(__file__).resolve().parent.parent),
            },
        }, 3),
    ])
    assert responses[2]["id"] == 3
    result = responses[2]["result"]
    assert "content" in result
    text = result["content"][0]["text"]
    data = json.loads(text)
    assert data["status"] == "success"
    assert data["exit_code"] == 0
    assert "mcp-works" in data["stdout"]
    print("PASS: test_tools_call_bash")


def test_mcp_health():
    """mcp.health returns module health status."""
    responses, _ = _run_stdio([
        _rpc("mcp.health", {}, 1),
    ])
    assert responses[0]["id"] == 1
    assert "result" in responses[0]
    health = responses[0]["result"]
    assert "arrc-bash" in health
    print("PASS: test_mcp_health")


def test_mcp_discover():
    """mcp.discover lists registered modules."""
    responses, _ = _run_stdio([
        _rpc("mcp.discover", {}, 1),
    ])
    assert responses[0]["id"] == 1
    modules = responses[0]["result"]
    assert len(modules) >= 1
    assert modules[0]["module_id"] == "arrc-bash"
    print("PASS: test_mcp_discover")


def test_no_logs_on_stdout():
    """Verify no log lines leak to stdout (only JSON-RPC)."""
    responses, stderr = _run_stdio([
        _rpc("initialize", {"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{}}, 1),
    ])
    # Every line of stdout should be valid JSON-RPC
    for r in responses:
        assert "jsonrpc" in r
        assert "id" in r
    # Stderr should contain log messages
    assert "MCP stdio server ready" in stderr or "MCP stdio services initialized" in stderr
    print("PASS: test_no_logs_on_stdout")


if __name__ == "__main__":
    print("Running stdio MCP server tests...")
    test_initialize()
    test_tools_list()
    test_tools_call_bash()
    test_mcp_health()
    test_mcp_discover()
    test_no_logs_on_stdout()
    print("All stdio MCP tests passed.")
