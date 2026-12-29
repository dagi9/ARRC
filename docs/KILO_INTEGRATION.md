# ARRC 2.2 — Kilo MCP Integration Guide

**Project:** ARRC 2.2 — Autonomous Resource & Reasoning Coordinator  
**License:** Apache License 2.0  
**MCP server:** `arrc.mcp.stdio_server` (stdio-based JSON-RPC 2.0)

This guide explains how to connect ARRC to Kilo (or any MCP-compatible client)
through the existing ARRC stdio MCP server.

---

## 1. Overview

ARRC provides a stdio-based MCP server at `arrc.mcp.stdio_server`. Kilo can
launch it as a subprocess over stdin/stdout using the Model Context Protocol
(JSON-RPC 2.0). The server exposes ARRC tools (e.g., `bash.execute`) and
ARRC-specific methods (`mcp.discover`, `mcp.invoke`, `mcp.health`, PSE methods).

**Architecture:**

```
Kilo  ← stdio (JSON-RPC 2.0)  →  arrc.mcp.stdio_server  →  ModularMCP  →  BashExecutor / workspace tools
```

All log output from the MCP server goes to stderr; only JSON-RPC responses go
to stdout.

---

## 2. Prerequisites

- ARRC installed (see `docs/INSTALLATION.md`)
- ARRC virtual environment activated
- Kilo installed (external to ARRC)
- Workspace directory accessible to ARRC

---

## 3. Step 1 — Install or locate Kilo

Kilo is an external coding client. It is not part of ARRC and is not installed
by the ARRC installer.

- Install Kilo per its own documentation
- Ensure `kilo` (or the Kilo executable) is available on your PATH
- Verify Kilo version: `kilo --version`

---

## 4. Step 2 — Install ARRC MCP dependencies

The ARRC MCP stdio server uses only the Python standard library plus the ARRC
package itself. No additional Python packages are required beyond a standard
ARRC installation.

Activate the ARRC virtual environment:

```bash
source .venv/bin/activate
```

Verify the MCP module imports:

```bash
python -c "from arrc.mcp.stdio_server import main; print('MCP server OK')"
```

---

## 5. Step 3 — Locate the Kilo MCP configuration file

Kilo maintains its own MCP client configuration. The exact file path depends on
your Kilo installation and operating system. Common locations:

- Linux: `~/.config/kilo/mcp.json` or `~/.local/share/kilo/mcp.json`
- macOS: `~/Library/Application Support/Kilo/mcp.json`
- Windows: `%APPDATA%\Kilo\mcp.json`

Consult Kilo's documentation for the precise location. The configuration file
is typically JSON and lists MCP server definitions.

---

## 6. Step 4 — Configure the ARRC stdio server

Add an ARRC server entry to Kilo's MCP configuration. The entry must specify
the executable and arguments needed to launch the ARRC stdio server.

### 6.1 Executable

Use the Python interpreter from the ARRC virtual environment:

```
<ARRC_PROJECT>/.venv/bin/python
```

### 6.2 Arguments

```
-m arrc.mcp.stdio_server
```

### 6.3 Working directory

Set the working directory (cwd) to the ARRC project root so the server can
resolve `config/`, `arrc/`, and the workspace.

### 6.4 Environment variables

Provide the following environment variables without exposing real credentials:

| Variable | Source | Notes |
|----------|--------|-------|
| `ARRC_WORKSPACE_ROOT` | Your choice | Workspace root for file tool sandboxing |
| `ARRC_LOG_LEVEL` | Optional | Log level (default: INFO) |
| `NVIDIA_API_KEY` | From `~/.config/arrc/secrets.env` or your own source | Required for real inference |

**Do not paste real API keys directly into the MCP configuration file.** Use
environment variable references or a separate secrets file that Kilo can load.

### 6.5 Example configuration (illustrative — adapt to your Kilo version)

```json
{
  "mcpServers": {
    "arrc": {
      "command": "/path/to/ARRC/.venv/bin/python",
      "args": ["-m", "arrc.mcp.stdio_server"],
      "cwd": "/path/to/ARRC",
      "env": {
        "ARRC_WORKSPACE_ROOT": "/path/to/ARRC",
        "ARRC_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

This is an example structure only. Your Kilo version may use different keys.
Do not invent configuration keys not supported by your Kilo installation.

---

## 7. Step 5 — Restart or refresh Kilo's MCP integrations

After saving the MCP configuration:

1. Restart Kilo so it reads the updated configuration
2. Or use Kilo's MCP integration refresh/reload command if available
3. Verify Kilo detects the ARRC server without errors

---

## 8. Step 6 — Verify the server initializes

Kilo should launch `python -m arrc.mcp.stdio_server` as a subprocess. Check
Kilo's MCP server status panel or logs for:

- Server process started successfully
- MCP initialize handshake completed
- Server capabilities reported (tools)

If Kilo reports a startup failure, verify:
- The Python executable path is correct
- The ARRC virtual environment is activated (or use the full path)
- The working directory is the ARRC project root
- No port conflicts or permission issues

---

## 9. Step 7 — Verify tool discovery

Kilo should discover ARRC tools via `tools/list`. Expected tools include:

- `bash.execute` — Execute a bash command (workspace-bounded)

Verify in Kilo:
- Tool list is populated
- `bash.execute` appears with its input schema
- Tool descriptions match ARRC's ModularMCP definitions

**Tool discovery ≠ active Kilo connection.** Successful discovery means Kilo
can list ARRC's tools. An active connection means Kilo has successfully
established the stdio session and can invoke tools.

---

## 10. Step 8 — Verify tool invocation

Test invoking `bash.execute` through Kilo:

1. In Kilo, request a simple bash command (e.g., `echo hello`)
2. Kilo forwards `tools/call` to the ARRC MCP server over stdio
3. The server executes via `BashExecutor` within the workspace root
4. Results return to Kilo as JSON-RPC responses

If invocation fails:
- Check `ARRC_WORKSPACE_ROOT` is set and accessible
- Check Kilo MCP server logs (stderr from the stdio server)
- Verify the `bash:run` permission is granted

---

## 11. ARRC Desktop MCP Integration view

ARRC Desktop includes an MCP Integration view (`arrc.desktop.views.mcp_integration_view`).
Use it to:

- View registered MCP modules
- Check module health status
- Invoke MCP tools directly from the GUI

Launch Desktop:

```bash
python -m arrc.desktop.main   # requires [desktop] profile
```

The Desktop MCP Integration view is a local management interface; it does not
replace Kilo's MCP client configuration.

---

## 12. Troubleshooting Kilo MCP

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Server fails to start | Wrong Python path or missing venv | Use full path to `.venv/bin/python` |
| `ModuleNotFoundError: arrc` | Wrong working directory or venv not activated | Set `cwd` to ARRC project root; use venv Python |
| No tools discovered | Module registration failed | Check `ARRC_WORKSPACE_ROOT`; review server stderr |
| `bash.execute` fails | Permission or workspace issue | Verify workspace is writable; check `bash:run` permission |
| Kilo doesn't detect server | Config file wrong path or format | Consult Kilo docs; validate JSON syntax |

---

## 13. Security

- Never put real API keys in Kilo's MCP configuration file
- Use environment variable references or a separate secrets file
- The ARRC stdio server logs to stderr only; stdout is reserved for JSON-RPC
- `ARRC_WORKSPACE_ROOT` should point to a directory you control
- The `bash.execute` tool runs within the workspace sandbox; it does not
  provide unrestricted shell access
