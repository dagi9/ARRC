"""Stdio MCP server entry point for Kilo integration.

Launched by Kilo over stdin/stdout using the Model Context Protocol.

Usage:
    python3 -m arrc.mcp.stdio_server

JSON-RPC methods supported:
  initialize       — MCP handshake; returns server capabilities
  initialized      — client notification (acknowledged, no response)
  tools/list       — returns available ARRC tools (bash.execute, etc.)
  tools/call       — executes a tool (e.g. bash.execute)
  mcp.discover     — list all registered MCP modules
  mcp.invoke       — invoke a tool on a module
  mcp.health       — module health status
  mcp.get_module   — get a single module manifest

All log output goes to stderr; only JSON-RPC responses go to stdout.
"""

from __future__ import annotations

import asyncio
import json
import logging as _logging
import os
import sys
from pathlib import Path
from typing import Any

from arrc.bash_exec.executor import BashExecutor
from arrc.mcp.modular_server import (
    ModularMCP,
    BASH_TOOL_DEFINITION,
    CapabilityManifest,
    ModuleStatus,
    get_workspace_tool_manifest,
)
from arrc.mcp.pse_server import PSEServer

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)


# ----------------------------------------------------------------------
# Setup logging to stderr (stdout reserved for JSON-RPC)
# ----------------------------------------------------------------------

import logging as _logging

_arrc_logger = _logging.getLogger("arrc")
_arrc_logger.setLevel(_logging.INFO)
# Remove any existing handlers
for _h in list(_arrc_logger.handlers):
    _arrc_logger.removeHandler(_h)
_stderr_handler = _logging.StreamHandler(sys.stderr)
_stderr_handler.setFormatter(_logging.Formatter(
    "%(levelname)s %(name)s %(message)s"
))
_arrc_logger.addHandler(_stderr_handler)
_arrc_logger.propagate = False

import urllib.error
import urllib.request

TASK_BRIDGE_URL = os.environ.get("ARRC_TASK_BRIDGE_URL", "http://127.0.0.1:8765")

ARR_SUBMIT_TASK_DEFINITION: dict[str, Any] = {
    "name": "arrc.submit_task",
    "description": "Submit an engineering task to the running ARRC orchestrator.",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Short task title"},
            "description": {"type": "string", "description": "Full task description/objective"},
            "priority": {"type": "integer", "description": "Priority (0-100, default 50)"},
            "role": {"type": "string", "description": "Optional required agent role"},
            "model": {"type": "string", "description": "Optional model assignment"},
            "workspace": {
                "type": "string",
                "description": "Absolute path to the active project workspace (Kilo project folder)",
            },
            "project_id": {"type": "string", "description": "Optional existing ARRC project ID"},
        },
        "required": ["description"],
    },
}

ARR_TASK_STATUS_DEFINITION: dict[str, Any] = {
    "name": "arrc.task_status",
    "description": "Get the status of an ARRC task by task_id.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "ARRC task ID"},
        },
        "required": ["task_id"],
    },
}

ARR_TASK_TOOL_DEFINITIONS = [ARR_SUBMIT_TASK_DEFINITION, ARR_TASK_STATUS_DEFINITION]


def _resolve_workspace(explicit: str | None = None) -> str:
    """Resolve the active Kilo workspace path."""
    candidates: list[str] = []
    if explicit:
        candidates.append(str(explicit))
    cwd = os.getcwd()
    candidates.append(cwd)
    env_root = os.environ.get("ARRC_WORKSPACE_ROOT", "")
    if env_root:
        candidates.append(env_root)
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if not path.is_dir():
            continue
        # Prefer the git root when launched from a subdirectory.
        probe = path.resolve()
        for parent in [probe, *probe.parents]:
            if (parent / ".git").exists():
                return str(parent)
        return str(probe)
    return ""


def _call_task_bridge(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call the local ARRC Desktop task bridge."""
    data = json.dumps(payload or {}).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        TASK_BRIDGE_URL.rstrip("/") + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=35.0) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"error": body}
        raise RuntimeError(parsed.get("error", f"HTTP {exc.code}")) from exc
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            "ARRC Desktop is not running or the task bridge is unavailable. "
            "Start ARRC Desktop and try again."
        ) from exc

logger = _arrc_logger

# ----------------------------------------------------------------------
# Build MCP services
# ----------------------------------------------------------------------

mcp = ModularMCP()
pse = PSEServer()

# Register the built-in bash tool module
_bash_manifest = CapabilityManifest(
    module_id="arrc-bash",
    version="1.0.0",
    description="ARRC built-in bash execution module",
    capabilities=["bash.execute"],
    tool_definitions=[BASH_TOOL_DEFINITION],
    permissions=["bash:run"],
)

_executor = BashExecutor(agent_id="kilo-mcp", workspace=_DEFAULT_WORKSPACE_ROOT)

_services_initialized = False


async def _ensure_services() -> None:
    """Register the bash and workspace tool modules (called once at runtime)."""
    global _services_initialized
    if _services_initialized:
        return
    await mcp.register_module(_bash_manifest)
    await mcp.activate_module("arrc-bash")
    mcp.set_executor("arrc-bash", "bash.execute", _executor)

    # Register core workspace tools
    ws_manifest = get_workspace_tool_manifest()
    await mcp.register_module(ws_manifest)
    await mcp.activate_module(ws_manifest.module_id)
    # Wire bash.execute handler for workspace module too (same executor)
    mcp.set_executor("arrc-workspace", "bash.execute", _executor)

    _services_initialized = True
    logger.info("MCP stdio services initialized", extra={"component": "mcp_stdio"})


# ----------------------------------------------------------------------
# JSON-RPC handling
# ----------------------------------------------------------------------


def _make_result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _make_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


async def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    """Handle a single JSON-RPC request. Returns None for notifications."""
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params", {}) or {}

    is_notification = "id" not in request

    try:
        if method == "initialize":
            return _make_result(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {
                        "tools": {},
                    },
                    "serverInfo": {
                        "name": "arrc-mcp",
                        "version": "2.0.0",
                    },
                },
            )

        if method == "initialized":
            # Client notification — no response
            return None

        if method == "tools/list":
            modules = await mcp.discover()
            tools = []
            for mod in modules:
                if mod.module_id == "arrc-bash" and mod.health_status == "healthy":
                    for td in mod.tool_definitions:
                        tools.append(
                            {
                                "name": td.get("name", "unknown"),
                                "description": td.get("description", ""),
                                "inputSchema": td.get("input_schema", {}),
                            }
                        )
            for td in ARR_TASK_TOOL_DEFINITIONS:
                tools.append(
                    {
                        "name": td.get("name", "unknown"),
                        "description": td.get("description", ""),
                        "inputSchema": td.get("input_schema", {}),
                    }
                )
            return _make_result(req_id, {"tools": tools})

        if method == "tools/call":
            tool_name = params.get("name", "")
            arguments = params.get("arguments", {}) or {}

            if tool_name == "bash.execute":
                result = await mcp.invoke_tool(
                    module_id="arrc-bash",
                    tool_name="bash.execute",
                    params=arguments,
                    agent_id="kilo-user",
                    agent_role="backend_builder",
                )
                if result.get("error") is not None:
                    return _make_error(req_id, -32603, result["error"])
                # Format for MCP tools/call response
                res = result.get("result", result)
                return _make_result(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(res, default=str, indent=2),
                            }
                        ]
                    },
                )
            if tool_name == "arrc.submit_task":
                try:
                    payload = dict(arguments)
                    if not payload.get("workspace"):
                        workspace = _resolve_workspace()
                        if workspace:
                            payload["workspace"] = workspace
                    res = _call_task_bridge("/task", payload)
                except Exception as exc:  # noqa: BLE001
                    return _make_error(req_id, -32603, str(exc))
                return _make_result(
                    req_id,
                    {"content": [{"type": "text", "text": json.dumps(res, default=str, indent=2)}]},
                )
            if tool_name == "arrc.task_status":
                task_id = str(arguments.get("task_id", "")).strip()
                if not task_id:
                    return _make_error(req_id, -32602, "task_id is required")
                try:
                    res = _call_task_bridge(f"/task/{task_id}")
                except Exception as exc:  # noqa: BLE001
                    return _make_error(req_id, -32603, str(exc))
                return _make_result(
                    req_id,
                    {"content": [{"type": "text", "text": json.dumps(res, default=str, indent=2)}]},
                )
            return _make_error(req_id, -32602, f"Unknown tool: {tool_name}")

        # ARRC-specific methods
        if method == "mcp.discover":
            modules = await mcp.discover()
            return _make_result(req_id, [m.to_dict() for m in modules])

        if method == "mcp.get_module":
            mod = await mcp.get_module(params.get("module_id", ""))
            return _make_result(req_id, mod.to_dict() if mod else None)

        if method == "mcp.invoke":
            result = await mcp.invoke_tool(
                module_id=params.get("module_id", ""),
                tool_name=params.get("tool_name", ""),
                params=params.get("params", {}),
                agent_id=params.get("agent_id", "unknown"),
                agent_role=params.get("agent_role", "unknown"),
            )
            return _make_result(req_id, result)

        if method == "mcp.health":
            health = await mcp.get_health_status()
            return _make_result(req_id, health)

        # PSE methods
        if method == "pse.report_problem":
            problem = await pse.report_problem(
                description=params.get("description", ""),
                evidence=params.get("evidence", {}),
                severity=params.get("severity", "medium"),
                correlation_id=params.get("correlation_id", ""),
            )
            return _make_result(
                req_id,
                {
                    "problem_id": problem.problem_id,
                    "description": problem.description,
                    "severity": problem.severity,
                    "source": problem.source.value,
                    "detected_at": problem.detected_at,
                },
            )

        if method == "pse.list_proposals":
            proposals = pse.list_proposals()
            return _make_result(req_id, [p.to_dict() for p in proposals])

        if method == "pse.get_proposal":
            prop = pse.get_proposal(params.get("proposal_id", ""))
            return _make_result(req_id, prop.to_dict() if prop else None)

        return _make_error(req_id, -32601, f"Method not found: {method}")

    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("MCP request handler error")
        return _make_error(req_id, -32603, str(exc))


# ----------------------------------------------------------------------
# Stdio loop
# ----------------------------------------------------------------------


def _write(obj: dict[str, Any]) -> None:
    """Write a JSON-RPC message to stdout, followed by newline."""
    sys.stdout.write(json.dumps(obj, default=str) + "\n")
    sys.stdout.flush()


async def _run() -> None:
    """Main stdio read loop."""
    await _ensure_services()
    logger.info("MCP stdio server ready", extra={"component": "mcp_stdio"})
    loop = asyncio.get_event_loop()

    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            # EOF
            break
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _write(_make_error(None, -32700, "Parse error"))
            continue

        response = await handle_request(request)
        if response is not None:
            _write(response)


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
