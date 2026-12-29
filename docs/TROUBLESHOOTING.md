# ARRC 2.2 — Troubleshooting Guide

**Project:** ARRC 2.2 — Autonomous Resource & Reasoning Coordinator  
**License:** Apache License 2.0

Common problems and their fixes. If your issue is not listed, see
`CONTRIBUTING.md` for how to report it.

---

## 1. Python version errors

### Symptom
```
Error: Python 3.9 detected. ARRC requires Python 3.10+.
```

### Cause
Python is older than 3.10.

### Fix
Install Python 3.10+ and recreate the virtual environment:

```bash
python3 --version        # confirm version
python3 -m venv .venv    # recreate with 3.10+
source .venv/bin/activate
./scripts/install_arrc.sh --profile core
```

---

## 2. Dependency installation failures

### Symptom
`pip install .` fails or reports missing packages.

### Cause
Missing build tools, network issues, or externally managed Python environment.

### Fix
- Ensure `python3-venv` and `pip` are installed
- If using a PEP 668 externally managed environment, use a venv:
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  ```
- For PySide6 (desktop profile), installation may fail on Python 3.14 due to
  platform wheel availability. This is a known limitation.

---

## 3. Redis connection failures

### Symptom
Redis-related errors when starting ARRC Core or Dashboard.

### Cause
`redis-server` is not running or not installed.

### Fix
1. Install Redis (Debian/Ubuntu/Mint):
   ```bash
   sudo apt-get install -y redis-server
   ```
2. Start Redis:
   ```bash
   redis-server --daemonize yes --port 6379
   ```
3. Verify:
   ```bash
   redis-cli ping
   # Expected: PONG
   ```

---

## 4. LiteLLM connection failures

### Symptom
GatewayClient errors, model routing failures, or "no eligible model" warnings.

### Cause
LiteLLM proxy is not running, not reachable, or misconfigured.

### Fix
1. Install LiteLLM:
   ```bash
   pip install litellm
   ```
2. Start LiteLLM (loopback only):
   ```bash
   litellm --config arrc/config/litellm_models.yaml --host 127.0.0.1 --port 4000
   ```
3. Verify it responds:
   ```bash
   curl -s http://localhost:4000/health  # or your LiteLLM health endpoint
   ```
4. Check `ARRC_LITELLM_BASE_URL` in `.env` matches `http://localhost:4000`

---

## 5. Missing NVIDIA credentials

### Symptom
Model inference fails with authentication or 401 errors.

### Cause
`NVIDIA_API_KEY` is not set or is invalid.

### Fix
1. Obtain an API key from https://build.nvidia.com/
2. Add it to `.env`:
   ```
   NVIDIA_API_KEY=your-nvidia-api-key-here
   ```
3. Or set it in `~/.config/arrc/secrets.env` for LiteLLM proxy auth
4. Never paste the key into terminal commands or commit it

---

## 6. Model configuration problems

### Symptom
"No eligible model" warnings, routing failures, or wrong model selected.

### Cause
\`arrc/config/models.yaml\` is misconfigured or models are marked `UNAVAILABLE`.

### Fix
1. Review `arrc/config/models.yaml` — verify model availability states
2. Check `ARRC_LITELLM_BASE_URL` points to a running LiteLLM proxy
3. Verify `NVIDIA_API_KEY` is set and valid
4. Model qualification and free-inference eligibility are enforced before
   routing — unavailable models are skipped

---

## 7. Kilo MCP startup failures

### Symptom
Kilo cannot launch or communicate with the ARRC MCP server.

### Cause
Wrong Python path, wrong working directory, or missing venv activation.

### Fix
1. Verify the MCP executable path in Kilo's config:
   `<ARRC_PROJECT>/.venv/bin/python`
2. Verify arguments: `-m arrc.mcp.stdio_server`
3. Verify working directory (`cwd`) is the ARRC project root
4. Test the server manually:
   ```bash
   source .venv/bin/activate
   python -c "from arrc.mcp.stdio_server import main; print('OK')"
   ```
5. Check Kilo's MCP server logs (stderr from the stdio server)

---

## 8. Tool discovery failures

### Symptom
Kilo connects to ARRC MCP but no tools appear.

### Cause
Module registration failed or workspace is inaccessible.

### Fix
1. Verify `ARRC_WORKSPACE_ROOT` is set and points to a writable directory
2. Check server stderr for registration errors
3. Verify the `bash.execute` tool module is registered and active
4. Restart Kilo and the MCP server

---

## 9. Desktop launch problems

### Symptom
`python -m arrc.desktop.main` fails or the GUI does not appear.

### Cause
PySide6 not installed, missing display, or desktop profile not installed.

### Fix
1. Install with the desktop profile:
   ```bash
   ./scripts/install_arrc.sh --profile desktop
   ```
2. PySide6 installation may fail on Python 3.14 due to platform wheel
   availability — this is a known limitation
3. Ensure a graphical environment (X11/Wayland) is available
4. Check `DISPLAY` or Wayland socket is set

---

## 10. Permission problems

### Symptom
`Permission denied` on `.env`, `secrets.env`, or workspace files.

### Cause
Incorrect file permissions.

### Fix
```bash
chmod 600 .env
chmod 600 ~/.config/arrc/secrets.env
chmod 700 ~/.config/arrc
```

### Symptom
Workspace file tool sandbox denies access.

### Cause
`ARRC_WORKSPACE_ROOT` points outside the allowed directory.

### Fix
Set `ARRC_WORKSPACE_ROOT` to a directory you own and can write to.

---

## 11. Port conflicts

### Symptom
"Address already in use" for Redis (6379), LiteLLM (4000), or Dashboard (8080).

### Cause
Another process is using the port.

### Fix
1. Check what's using the port:
   ```bash
   ss -tlnp | grep -E ':(6379|4000|8080)'
   ```
2. Stop the conflicting process or change the port in `.env`
3. For Redis: `redis-server --daemonize yes --port <alternate>`
4. For LiteLLM: `--port <alternate>` and update `ARRC_LITELLM_BASE_URL`
5. For Dashboard: `ARRC_DASHBOARD_PORT=<alternate>`

---

## 12. Database issues

### Symptom
`no such table: tasks` or migration errors.

### Cause
SQLite database is at an unexpected schema version or is corrupted.

### Fix
1. The database schema is at user_version 17 (includes `task_leases`)
2. Remove `arrc.db` and let ARRC recreate it (loses task history)
3. Or run migrations via `Database.migrate()`

---

## 13. Still stuck?

See `CONTRIBUTING.md` for how to report bugs. Include:
- OS and Python version
- ARRC profile installed (core/mcp/desktop)
- Exact error message
- Steps to reproduce

**Do not include API keys, credentials, or secrets in bug reports.**
