"""Lightweight local dashboard for ARRC 2.0.

Built on Python stdlib http.server (no external dependencies).
Connects to actual backend data: ARRC Core, Redis, Modular MCP, PSE MCP.
Uses long-polling for live updates (no WebSocket dependency).

Security:
- Authentication via ARRC_DASHBOARD_PASSWORD environment variable
- Session-based access control with secure, HttpOnly, SameSite cookies
- CSRF protection for state-changing operations
- Default bind to 127.0.0.1 (loopback only)
"""

from __future__ import annotations

import hashlib
import html
import hmac
import json
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from typing import Any


class DashboardServer:
    """Dashboard HTTP server that reads from ARRC backend services."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8080,
        orchestrator=None,
        redis_coordination=None,
        modular_mcp=None,
        pse_server=None,
        resource_governor=None,
    ) -> None:
        self.host = host
        self.port = port
        self.orchestrator = orchestrator
        self.redis = redis_coordination
        self.mcp = modular_mcp
        self.pse = pse_server
        self.resource_governor = resource_governor
        self._server: HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._log_buffer: list[dict[str, Any]] = []
        self._max_logs = 500

        # --- Authentication (M6.5) ---
        self._dashboard_password = os.environ.get("ARRC_DASHBOARD_PASSWORD", "")
        self._auth_required = bool(self._dashboard_password)
        self._sessions: dict[str, dict[str, Any]] = {}  # session_id -> {created_at, last_access, csrf_token, identity}
        self._session_ttl_seconds = 3600  # 1 hour
        self._login_attempts: dict[str, list[float]] = {}  # ip -> [timestamps]
        self._login_rate_limit = 5  # max attempts per minute
        self._login_rate_window = 60.0

    def add_log(self, entry: dict[str, Any]) -> None:
        """Add a log entry for display."""
        self._log_buffer.append(entry)
        if len(self._log_buffer) > self._max_logs:
            self._log_buffer = self._log_buffer[-self._max_logs :]

    # ------------------------------------------------------------------
    # Authentication helpers (M6.5)
    # ------------------------------------------------------------------

    def _cleanup_expired_sessions(self) -> None:
        """Remove expired sessions."""
        now = time.time()
        expired = [
            sid for sid, s in self._sessions.items()
            if now - s["last_access"] > self._session_ttl_seconds
        ]
        for sid in expired:
            del self._sessions[sid]

    def _create_session(self, identity: str = "dashboard-user") -> str:
        """Create a new authenticated session. Returns session ID."""
        self._cleanup_expired_sessions()
        session_id = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(16)
        self._sessions[session_id] = {
            "created_at": time.time(),
            "last_access": time.time(),
            "csrf_token": csrf_token,
            "identity": identity,
        }
        return session_id

    def _validate_session(self, session_id: str | None) -> dict[str, Any] | None:
        """Validate a session cookie. Returns session data or None."""
        if not session_id or session_id not in self._sessions:
            return None
        session = self._sessions[session_id]
        now = time.time()
        if now - session["last_access"] > self._session_ttl_seconds:
            del self._sessions[session_id]
            return None
        session["last_access"] = now
        return session

    def _destroy_session(self, session_id: str | None) -> None:
        """Destroy a session."""
        if session_id and session_id in self._sessions:
            del self._sessions[session_id]

    @staticmethod
    def _extract_session_id(cookie_header: str | None) -> str | None:
        """Extract session ID from a Cookie header string."""
        if not cookie_header:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except Exception:
            return None
        morsel = cookie.get("arrc_session")
        if morsel is None:
            return None
        return morsel.value

    def _check_login_rate_limit(self, client_ip: str) -> bool:
        """Check if login attempts are rate-limited for the given IP."""
        now = time.time()
        attempts = self._login_attempts.get(client_ip, [])
        # Remove old attempts outside the window
        attempts = [t for t in attempts if now - t < self._login_rate_window]
        self._login_attempts[client_ip] = attempts
        if len(attempts) >= self._login_rate_limit:
            return False
        attempts.append(now)
        self._login_attempts[client_ip] = attempts
        return True

    def _verify_password(self, password: str) -> bool:
        """Constant-time password comparison."""
        if not self._dashboard_password:
            return False
        return hmac.compare_digest(password, self._dashboard_password)

    def _require_auth(self, session_id: str | None) -> bool:
        """Check if the given session is authenticated.

        Returns True if authenticated (or auth not required), False otherwise.
        """
        if not self._auth_required:
            return True
        session = self._validate_session(session_id)
        return session is not None

    def _get_session_identity(self, session_id: str | None) -> str:
        """Get the authenticated identity from a session."""
        session = self._validate_session(session_id)
        if session:
            return session.get("identity", "dashboard-user")
        return "unauthenticated"

    def _validate_csrf(self, token: str | None, session_id: str | None) -> bool:
        """Validate a CSRF token against the current session."""
        if not token or not session_id:
            return False
        session = self._validate_session(session_id)
        if not session:
            return False
        return hmac.compare_digest(token, session.get("csrf_token", ""))



    def start(self) -> None:
        """Start the dashboard server in a background thread."""
        handler = self._make_handler()
        self._server = HTTPServer((self.host, self.port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the dashboard server."""
        if self._server:
            self._server.shutdown()
        if self._thread:
            self._thread.join(timeout=5)

    def _make_handler(self):
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass  # Suppress default logging

            def do_GET(self):
                parsed = urlparse(self.path)
                path = parsed.path

                # --- Authentication (M6.5) ---
                cookie_header = self.headers.get("Cookie", "")
                session_id = DashboardServer._extract_session_id(cookie_header)

                # Public routes (no auth required)
                public_routes = {"/", "/api/auth/login", "/api/auth/status", "/style.css", "/app.js"}
                if path not in public_routes:
                    if not dashboard._require_auth(session_id):
                        self._send_json({"error": "authentication required"}, status=401)
                        return

                # Auth routes
                if path == "/api/auth/login":
                    # GET login returns session status (not a form)
                    self._send_json({"authenticated": dashboard._require_auth(session_id)})
                    return
                if path == "/api/auth/status":
                    session = dashboard._validate_session(session_id)
                    self._send_json({
                        "authenticated": session is not None,
                        "identity": session.get("identity", "unauthenticated") if session else "unauthenticated",
                        "csrf_token": session.get("csrf_token") if session else None,
                    })
                    return

                if path == "/":
                    self._send_html(dashboard._overview_page())
                elif path == "/api/overview":
                    self._send_json(dashboard._api_overview())
                elif path == "/api/agents":
                    self._send_json(dashboard._api_agents())
                elif path == "/api/tasks":
                    self._send_json(dashboard._api_tasks())
                elif path == "/api/models":
                    self._send_json(dashboard._api_models())
                elif path == "/api/resources":
                    self._send_json(dashboard._api_resources())
                elif path == "/api/resources/enhanced":
                    self._send_json(dashboard._api_resources_enhanced())
                elif path == "/api/mcp":
                    self._send_json(dashboard._api_mcp())
                elif path == "/api/pse":
                    self._send_json(dashboard._api_pse())
                elif path == "/api/logs":
                    self._send_json(dashboard._api_logs())
                elif path == "/api/executions":
                    self._send_json(dashboard._api_executions())
                elif path == "/api/artifacts":
                    self._send_json(dashboard._api_artifacts())
                elif path == "/api/agents/detail":
                    self._send_json(dashboard._api_agents_detail())
                elif path == "/api/poll":
                    self._send_json(dashboard._api_poll())
                elif path == "/api/conversations":
                    self._send_json(dashboard._api_conversations())
                elif path == "/api/messages":
                    self._send_json(dashboard._api_messages())
                elif path == "/api/channels":
                    self._send_json(dashboard._api_channels())
                elif path == "/api/agents/presence":
                    self._send_json(dashboard._api_agents_presence())
                elif path == "/api/resources/governor":
                    self._send_json(dashboard._api_governor_resources())
                elif path == "/api/resources/reservations":
                    self._send_json(dashboard._api_reservations())
                elif path == "/api/resources/admission":
                    self._send_json(dashboard._api_admission_decisions())
                elif path == "/api/resources/tokens":
                    self._send_json(dashboard._api_token_accounting())
                elif path == "/api/resources/leases":
                    self._send_json(dashboard._api_leases())
                elif path == "/api/resources/queues":
                    self._send_json(dashboard._api_queues())
                elif path == "/style.css":
                    self._send_css()
                elif path == "/app.js":
                    self._send_js()
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                parsed = urlparse(self.path)
                path = parsed.path
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8") if length else "{}"

                # --- Authentication (M6.5) ---
                cookie_header = self.headers.get("Cookie", "")
                session_id = DashboardServer._extract_session_id(cookie_header)

                # Auth routes (no prior auth required for login)
                if path == "/api/auth/login":
                    try:
                        data = json.loads(body)
                    except json.JSONDecodeError:
                        data = {}
                    password = data.get("password", "")
                    if not dashboard._check_login_rate_limit(self.client_address[0]):
                        self._send_json({"error": "rate limited"}, status=429)
                        return
                    if dashboard._verify_password(password):
                        new_session = dashboard._create_session(identity="dashboard-user")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header(
                            "Set-Cookie",
                            f"arrc_session={new_session}; HttpOnly; SameSite=Strict; Path=/; Max-Age={dashboard._session_ttl_seconds}",
                        )
                        self.end_headers()
                        self._send_json({"status": "ok", "identity": "dashboard-user"})
                    else:
                        self.send_response(401)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self._send_json({"error": "invalid credentials"})
                    return

                if path == "/api/auth/logout":
                    dashboard._destroy_session(session_id)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header(
                        "Set-Cookie",
                        "arrc_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0",
                    )
                    self.end_headers()
                    self._send_json({"status": "logged out"})
                    return

                # All other POST routes require authentication
                if not dashboard._require_auth(session_id):
                    self._send_json({"error": "authentication required"}, status=401)
                    return

                # CSRF protection for state-changing operations (only when auth is required)
                if dashboard._auth_required:
                    csrf_token = self.headers.get("X-CSRF-Token", "")
                    if not dashboard._validate_csrf(csrf_token, session_id):
                        self._send_json({"error": "CSRF token invalid"}, status=403)
                        return

                if path == "/api/agents/spawn":
                    data = json.loads(body)
                    result = dashboard._api_spawn_agent(data)
                    self._send_json(result)
                elif path == "/api/agents/stop":
                    data = json.loads(body)
                    result = dashboard._api_stop_agent(data)
                    self._send_json(result)
                elif path == "/api/pse/approve":
                    data = json.loads(body)
                    result = dashboard._api_pse_approve(data)
                    self._send_json(result)
                elif path == "/api/pse/reject":
                    data = json.loads(body)
                    result = dashboard._api_pse_reject(data)
                    self._send_json(result)
                elif path == "/api/chat/send":
                    data = json.loads(body)
                    result = dashboard._api_chat_send(data)
                    self._send_json(result)
                else:
                    self.send_response(404)
                    self.end_headers()

            def _send_html(self, content: str):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(content.encode("utf-8"))

            def _send_json(self, data: Any, status: int = 200):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data, default=str).encode("utf-8"))

            def _send_css(self):
                css = dashboard._css()
                self.send_response(200)
                self.send_header("Content-Type", "text/css; charset=utf-8")
                self.end_headers()
                self.wfile.write(css.encode("utf-8"))

            def _send_js(self):
                js = dashboard._js()
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.end_headers()
                self.wfile.write(js.encode("utf-8"))

        return Handler

    def _run_async(self, coro):
        """Run an async coroutine in a new event loop (for handler threads)."""
        import asyncio
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # Can't use running loop; create a new one
                new_loop = asyncio.new_event_loop()
                asyncio.set_event_loop(new_loop)
                try:
                    return new_loop.run_until_complete(coro)
                finally:
                    new_loop.close()
                    asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro)
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(coro)
            finally:
                loop.close()

    def _api_overview(self) -> dict[str, Any]:
        agents = self._get_agents()
        tasks = self._get_tasks()
        active_agents = len([a for a in agents if a.get("status") in ("idle", "running")])
        running_agents = len([a for a in agents if a.get("status") == "running"])
        pending_tasks = len([t for t in tasks if t.get("status") == "pending"])
        completed_tasks = len([t for t in tasks if t.get("status") == "completed"])
        failed_tasks = len([t for t in tasks if t.get("status") == "failed"])

        redis_healthy = False
        if self.redis:
            redis_healthy = self.redis.connected

        return {
            "active_agents": active_agents,
            "running_agents": running_agents,
            "max_agents": 7,
            "available_slots": 7 - len(agents),
            "pending_tasks": pending_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "redis_healthy": redis_healthy,
            "recent_activity": self._log_buffer[-10:] if self._log_buffer else [],
        }

    def _api_agents(self) -> list[dict[str, Any]]:
        return self._get_agents()

    def _api_tasks(self) -> list[dict[str, Any]]:
        return self._get_tasks()

    def _api_models(self) -> dict[str, Any]:
        if self.orchestrator and hasattr(self.orchestrator, "_model_router"):
            router = self.orchestrator._model_router
            if router:
                return {
                    "role_assignments": router.role_model_map,
                    "health": router.get_health_status(),
                }
        return {"role_assignments": {}, "health": {}}

    def _api_resources(self) -> dict[str, Any]:
        agents = self._get_agents()
        running = len([a for a in agents if a.get("status") == "running"])
        return {
            "agent_concurrency": len(agents),
            "max_agents": 7,
            "model_request_concurrency": running,
            "max_model_requests": 7,
            "redis_healthy": self.redis.connected if self.redis else False,
            "agents": agents,
        }

    def _api_resources_enhanced(self) -> dict[str, Any]:
        """Enhanced resource view with RPM usage and reservations."""
        agents = self._get_agents()
        running = len([a for a in agents if a.get("status") == "running"])
        resource_tracker_stats = {}
        # Try to get resource tracker stats from orchestrator
        if self.orchestrator and hasattr(self.orchestrator, '_resource_tracker'):
            rt = self.orchestrator._resource_tracker
            if rt:
                import asyncio
                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        resource_tracker_stats = {}
                    else:
                        resource_tracker_stats = loop.run_until_complete(rt.get_stats())
                except RuntimeError:
                    resource_tracker_stats = {}
        return {
            "agent_concurrency": len(agents),
            "max_agents": 7,
            "available_agent_slots": max(0, 7 - len(agents)),
            "model_request_concurrency": running,
            "max_model_requests": 7,
            "redis_healthy": self.redis.connected if self.redis else False,
            "resource_tracker": resource_tracker_stats,
            "agents": agents,
        }

    def _api_executions(self) -> dict[str, Any]:
        """Execution trace data from agent runtimes."""
        executions = []
        if self.orchestrator:
            for agent_id, runtime in self.orchestrator._agent_runtimes.items():
                # Get recent traces
                traces = runtime.trace_store.get_traces_for_agent(agent_id) if hasattr(runtime, 'trace_store') else []
                executions.append({
                    "execution_id": getattr(runtime, '_execution_id', 'unknown'),
                    "agent_id": agent_id,
                    "agent_role": runtime.agent_role,
                    "model_alias": runtime.model_alias,
                    "iterations": getattr(runtime, '_iteration_count', 0),
                    "model_requests": getattr(runtime, '_model_request_count', 0),
                    "tool_calls": getattr(runtime, '_tool_call_count', 0),
                    "status": "running",
                })
        return {"executions": executions}

    def _api_artifacts(self) -> dict[str, Any]:
        """Artifact data from artifact manager."""
        artifacts = []
        if self.orchestrator and hasattr(self.orchestrator, 'db'):
            db = self.orchestrator.db
            try:
                rows = db.fetchall("SELECT * FROM artifacts ORDER BY created_at DESC LIMIT 50")
                artifacts = [
                    {
                        "artifact_id": row["artifact_id"],
                        "task_id": row["task_id"],
                        "producing_agent_id": row["producing_agent_id"],
                        "artifact_type": row["artifact_type"],
                        "storage_location": row["storage_location"],
                        "integrity_hash": row["integrity_hash"],
                        "verification_status": row["verification_status"],
                        "created_at": row["created_at"],
                    }
                    for row in rows
                ]
            except Exception:
                artifacts = []
        return {"artifacts": artifacts}

    def _api_agents_detail(self) -> dict[str, Any]:
        """Detailed agent info with iteration, model, tool activity, execution duration."""
        agents = []
        if self.orchestrator:
            for agent_id, runtime in self.orchestrator._agent_runtimes.items():
                agents.append({
                    "agent_id": agent_id,
                    "role": runtime.agent_role,
                    "model": runtime.model_alias,
                    "status": "running",
                    "iterations": getattr(runtime, '_iteration_count', 0),
                    "model_requests": getattr(runtime, '_model_request_count', 0),
                    "tool_calls": getattr(runtime, '_tool_call_count', 0),
                    "total_latency_ms": runtime._total_latency_ms if hasattr(runtime, '_total_latency_ms') else 0,
                })
            # Also include agents from registry that aren't currently running
            registry_agents = self._get_agents()
            running_ids = {a["agent_id"] for a in agents}
            for ra in registry_agents:
                if ra["agent_id"] not in running_ids:
                    agents.append({
                        "agent_id": ra["agent_id"],
                        "role": ra["role"],
                        "model": ra["model"],
                        "status": ra["status"],
                        "iterations": 0,
                        "model_requests": 0,
                        "tool_calls": 0,
                        "total_latency_ms": 0,
                    })
        return {"agents": agents}


    def _api_mcp(self) -> dict[str, Any]:
        if self.mcp:
            modules = await_safe(self.mcp.discover())
            health = await_safe(self.mcp.get_health_status())
            return {
                "modules": [m.to_dict() for m in modules],
                "health": {k: v.value for k, v in health.items()},
            }
        return {"modules": [], "health": {}}

    def _api_pse(self) -> dict[str, Any]:
        if self.pse:
            proposals = self.pse.list_proposals()
            problems = self.pse.get_discovered_problems()
            return {
                "proposals": [p.to_dict() for p in proposals],
                "problems": [
                    {
                        "problem_id": p.problem_id,
                        "description": p.description,
                        "severity": p.severity,
                        "source": p.source.value,
                        "detected_at": p.detected_at,
                    }
                    for p in problems
                ],
            }
        return {"proposals": [], "problems": []}

    def _api_logs(self) -> dict[str, Any]:
        return {"logs": self._log_buffer[-100:] if self._log_buffer else []}

    def _api_poll(self) -> dict[str, Any]:
        """Long-polling endpoint for live updates."""
        return self._api_overview()

    # ------------------------------------------------------------------
    # Chat API (M3)
    # ------------------------------------------------------------------

    def _get_communication_service(self):
        """Get the communication service from the orchestrator."""
        if self.orchestrator and hasattr(self.orchestrator, '_communication_service'):
            return self.orchestrator._communication_service
        return None

    def _api_conversations(self) -> dict[str, Any]:
        """List recent conversations accessible to the dashboard user.

        Uses CommunicationService with human identity and authorization.
        Never elevates human to orchestrator role.
        """
        comm = self._get_communication_service()
        if not comm:
            return {"error": "Communication service not available"}
        try:
            # Ensure human identity exists (auto-initialized, server-side)
            self._run_async(comm.ensure_human_identity("dashboard-user"))

            # List channels accessible to the human
            channels_result = self._run_async(
                comm.list_channels(
                    agent_id="dashboard-user",
                    agent_role="human",
                )
            )
            if not channels_result.get("success"):
                return channels_result

            # Build conversation list from accessible channels and recent messages
            conversations = []
            for ch in channels_result.get("channels", []):
                conversations.append({
                    "conversation_id": f"conv-channel-{ch['channel_id']}",
                    "channel_id": ch["channel_id"],
                    "name": ch["name"],
                    "channel_type": ch["channel_type"],
                    "created_by": ch["created_by"],
                    "created_at": ch["created_at"],
                })

            # Also include direct conversations the human participates in
            rows = comm.db.fetchall(
                """SELECT DISTINCT conversation_id, sender_id, recipient_id,
                          message_type, created_at
                   FROM messages
                   WHERE sender_id = ? OR recipient_id = ?
                   ORDER BY created_at DESC
                   LIMIT 100""",
                ("dashboard-user", "dashboard-user"),
            )
            seen = {c["conversation_id"] for c in conversations}
            for row in rows:
                cid = row["conversation_id"]
                if cid not in seen:
                    conversations.append({
                        "conversation_id": cid,
                        "sender_id": row["sender_id"],
                        "recipient_id": row["recipient_id"],
                        "message_type": row["message_type"],
                        "last_message_at": row["created_at"],
                    })
                    seen.add(cid)

            return {
                "success": True,
                "conversations": conversations,
                "count": len(conversations),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_messages(self) -> dict[str, Any]:
        """Get messages for a conversation with human authorization.

        Never represents the human dashboard user as an orchestrator.
        Enforces conversation/channel membership via CommunicationService.
        """
        from urllib.parse import parse_qs, urlparse
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        conversation_id = qs.get("conversation_id", [None])[0]
        limit = int(qs.get("limit", [50])[0])

        # Reject any caller-supplied identity/role override attempts
        # Identity is always server-side: "dashboard-user" / "human"
        if qs.get("agent_id") or qs.get("agent_role"):
            return {"error": "Caller-supplied identity or role is not allowed"}

        comm = self._get_communication_service()
        if not comm:
            return {"error": "Communication service not available"}
        if not conversation_id:
            return {"error": "conversation_id is required"}

        try:
            # Ensure human identity exists (auto-initialized, server-side)
            self._run_async(comm.ensure_human_identity("dashboard-user"))

            result = self._run_async(
                comm.get_conversation(
                    conversation_id=conversation_id,
                    agent_id="dashboard-user",
                    agent_role="human",
                    limit=limit,
                )
            )
            return result
        except Exception as exc:
            return {"error": str(exc)}

    def _api_channels(self) -> dict[str, Any]:
        """List channels accessible to the dashboard user.

        Uses human identity and authorization. Never elevates to orchestrator.
        """
        comm = self._get_communication_service()
        if not comm:
            return {"error": "Communication service not available"}
        try:
            # Ensure human identity exists (auto-initialized, server-side)
            self._run_async(comm.ensure_human_identity("dashboard-user"))

            result = self._run_async(
                comm.list_channels(
                    agent_id="dashboard-user",
                    agent_role="human",
                )
            )
            return result
        except Exception as exc:
            return {"error": str(exc)}

    def _api_agents_presence(self) -> dict[str, Any]:
        """Get agent presence information."""
        if not self.orchestrator:
            return {"error": "Orchestrator not available"}
        try:
            agents = self._run_async(self.orchestrator.registry.list_agents())
            presence = []
            for a in agents:
                presence.append({
                    "agent_id": a.agent_id,
                    "role": a.role.value,
                    "status": a.status.value,
                    "task_id": a.task_id,
                    "updated_at": a.updated_at,
                })
            return {"success": True, "agents": presence, "count": len(presence)}
        except Exception as exc:
            return {"error": str(exc)}

    # ------------------------------------------------------------------
    # M6 Resource Governance API
    # ------------------------------------------------------------------

    def _api_governor_resources(self) -> dict[str, Any]:
        """ResourceGovernor stats: reservations, admission, tokens, leases, queues, adaptive concurrency."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            stats = self._run_async(self.resource_governor.get_stats())
            snapshot = self.resource_governor.get_resource_snapshot()
            pressure = self.resource_governor.get_memory_pressure()
            return {
                "success": True,
                "stats": stats,
                "snapshot": snapshot.to_dict(),
                "memory_pressure": pressure.value,
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_reservations(self) -> dict[str, Any]:
        """List resource reservations."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            rows = self.resource_governor.db.fetchall(
                "SELECT * FROM resource_reservations ORDER BY created_at DESC LIMIT 100"
            )
            return {
                "success": True,
                "reservations": [dict(r) for r in rows],
                "count": len(rows),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_admission_decisions(self) -> dict[str, Any]:
        """List admission decisions."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            rows = self.resource_governor.db.fetchall(
                "SELECT * FROM admission_decisions ORDER BY created_at DESC LIMIT 100"
            )
            return {
                "success": True,
                "decisions": [dict(r) for r in rows],
                "count": len(rows),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_token_accounting(self) -> dict[str, Any]:
        """List token accounting records."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            rows = self.resource_governor.db.fetchall(
                "SELECT * FROM token_accounting ORDER BY recorded_at DESC LIMIT 100"
            )
            return {
                "success": True,
                "accounting": [dict(r) for r in rows],
                "count": len(rows),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_leases(self) -> dict[str, Any]:
        """List reservation leases."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            rows = self.resource_governor.db.fetchall(
                "SELECT * FROM reservation_leases ORDER BY heartbeat_at DESC LIMIT 100"
            )
            return {
                "success": True,
                "leases": [dict(r) for r in rows],
                "count": len(rows),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_queues(self) -> dict[str, Any]:
        """List queue entries."""
        if not self.resource_governor:
            return {"error": "ResourceGovernor not available"}
        try:
            rows = self.resource_governor.db.fetchall(
                "SELECT * FROM queue_entries ORDER BY enqueued_at DESC LIMIT 100"
            )
            return {
                "success": True,
                "queues": [dict(r) for r in rows],
                "count": len(rows),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _api_chat_send(self, data: dict[str, Any]) -> dict[str, Any]:
        """Send a message from the dashboard user."""
        comm = self._get_communication_service()
        if not comm:
            return {"error": "Communication service not available"}
        try:
            recipient_id = data.get("recipient_id", "")
            content = data.get("content", "")
            conversation_id = data.get("conversation_id", "")
            message_type = data.get("message_type", "direct")
            channel_id = data.get("channel_id")
            task_id = data.get("task_id")

            result = self._run_async(
                comm.send_message(
                    sender_id="dashboard-user",
                    sender_role="human",
                    recipient_id=recipient_id or None,
                    content=content,
                    message_type=message_type,
                    channel_id=channel_id,
                    conversation_id=conversation_id or None,
                    task_id=task_id,
                    metadata={"source": "dashboard"},
                )
            )
            return result
        except Exception as exc:
            return {"error": str(exc)}

    def _api_spawn_agent(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.orchestrator:
            return {"error": "Orchestrator not available"}
        try:
            import asyncio

            role = data.get("role", "backend_builder")
            model = data.get("model", "nim/llama-3.1-8b-instruct")
            agent_id = data.get("agent_id", f"agent-{role}-{len(self._get_agents())+1:03d}")

            from arrc.core.agent_registry import AgentRole

            role_enum = AgentRole(role)
            self._run_async(
                self.orchestrator.registry.spawn(
                    agent_id=agent_id,
                    role=role_enum,
                    model=model,
                )
            )
            return {"success": True, "agent_id": agent_id}
        except Exception as exc:
            return {"error": str(exc)}

    def _api_stop_agent(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.orchestrator:
            return {"error": "Orchestrator not available"}
        try:
            agent_id = data.get("agent_id", "")
            self._run_async(
                self.orchestrator.registry.stop(agent_id)
            )
            return {"success": True}
        except Exception as exc:
            return {"error": str(exc)}

    def _api_pse_approve(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.pse:
            return {"error": "PSE not available"}
        proposal_id = data.get("proposal_id", "")
        approver = data.get("approver", "dashboard-user")
        try:
            success = self._run_async(
                self.pse.approve_proposal(proposal_id, approver)
            )
            return {"success": success}
        except Exception as exc:
            return {"error": str(exc)}

    def _api_pse_reject(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.pse:
            return {"error": "PSE not available"}
        proposal_id = data.get("proposal_id", "")
        reason = data.get("reason", "Rejected via dashboard")
        try:
            success = self._run_async(
                self.pse.reject_proposal(proposal_id, "dashboard-user", reason)
            )
            return {"success": success}
        except Exception as exc:
            return {"error": str(exc)}

    # ------------------------------------------------------------------
    # Data access helpers
    # ------------------------------------------------------------------

    def _get_agents(self) -> list[dict[str, Any]]:
        if self.orchestrator:
            try:
                agents = self._run_async(
                    self.orchestrator.registry.list_agents()
                )
                return [a.to_dict() for a in agents]
            except Exception:
                return []
        return []

    def _get_tasks(self) -> list[dict[str, Any]]:
        if self.orchestrator:
            try:
                tasks = self._run_async(
                    self.orchestrator.list_tasks()
                )
                return [t.to_dict() for t in tasks]
            except Exception:
                return []
        return []

    # ------------------------------------------------------------------
    # HTML/CSS/JS
    # ------------------------------------------------------------------

    def _overview_page(self) -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARRC 2.0 Dashboard</title>
<link rel="stylesheet" href="/style.css">
</head>
<body>
<div class="dashboard">
  <header>
    <h1>ARRC 2.0</h1>
    <div class="status-indicator" id="system-status">System status</div>
  </header>

  <nav>
    <button onclick="showSection('overview')">Overview</button>
    <button onclick="showSection('agents')">Agent Manager</button>
    <button onclick="showSection('tasks')">Task Manager</button>
    <button onclick="showSection('models')">Model Manager</button>
    <button onclick="showSection('resources')">Resource Manager</button>
    <button onclick="showSection('governor')">Resource Governor</button>
    <button onclick="showSection('mcp')">Modular MCP</button>
    <button onclick="showSection('pse')">PSE Center</button>
    <button onclick="showSection('logs')">Logs & Diagnostics</button>
    <button onclick="showSection('chat')">Agent Chat</button>
  </nav>

  <section id="overview" class="section active">
    <h2>Overview</h2>
    <div class="grid">
      <div class="card">
        <h3>Active Agents</h3>
        <div class="big-number" id="stat-active-agents">-</div>
        <div class="stat-label">/ 7 max</div>
      </div>
      <div class="card">
        <h3>Running</h3>
        <div class="big-number" id="stat-running-agents">-</div>
      </div>
      <div class="card">
        <h3>Available Slots</h3>
        <div class="big-number" id="stat-available-slots">-</div>
      </div>
      <div class="card">
        <h3>Pending Tasks</h3>
        <div class="big-number" id="stat-pending-tasks">-</div>
      </div>
      <div class="card">
        <h3>Completed</h3>
        <div class="big-number" id="stat-completed-tasks">-</div>
      </div>
      <div class="card">
        <h3>Failed</h3>
        <div class="big-number" id="stat-failed-tasks">-</div>
      </div>
      <div class="card">
        <h3>Redis</h3>
        <div class="big-number" id="stat-redis">-</div>
      </div>
    </div>
    <div class="card">
      <h3>Recent Activity</h3>
      <div id="recent-activity">Loading...</div>
    </div>
  </section>

  <section id="agents" class="section">
    <h2>Agent Manager</h2>
    <div class="card">
      <h3>Spawn Agent</h3>
      <form id="spawn-form">
        <input type="text" id="spawn-agent-id" placeholder="Agent ID" />
        <select id="spawn-role">
          <option value="orchestrator">Orchestrator</option>
          <option value="planner">Planner</option>
          <option value="researcher">Researcher</option>
          <option value="frontend_builder">Frontend Builder</option>
          <option value="backend_builder">Backend Builder</option>
          <option value="specialized_builder">Specialized Builder</option>
          <option value="qa_reviewer">QA Reviewer</option>
          <option value="auditor">Auditor</option>
          <option value="innovation_analyst">Innovation Analyst</option>
        </select>
        <input type="text" id="spawn-model" placeholder="Model" value="nim/llama-3.1-8b-instruct" />
        <button type="button" onclick="spawnAgent()">Spawn</button>
      </form>
      <div id="spawn-result"></div>
    </div>
    <div class="card">
      <h3>Agents</h3>
      <table id="agents-table">
        <thead><tr><th>ID</th><th>Role</th><th>Model</th><th>Status</th><th>Task</th><th>Action</th></tr></thead>
        <tbody id="agents-tbody"></tbody>
      </table>
    </div>
  </section>

  <section id="tasks" class="section">
    <h2>Task Manager</h2>
    <div class="card">
      <table id="tasks-table">
        <thead><tr><th>ID</th><th>Title</th><th>Status</th><th>Priority</th><th>Role</th><th>Agent</th></tr></thead>
        <tbody id="tasks-tbody"></tbody>
      </table>
    </div>
  </section>

  <section id="models" class="section">
    <h2>Model Manager</h2>
    <div class="card">
      <h3>LiteLLM Role Assignments</h3>
      <table id="models-table">
        <thead><tr><th>Role</th><th>Model</th><th>Healthy</th></tr></thead>
        <tbody id="models-tbody"></tbody>
      </table>
    </div>
  </section>

  <section id="resources" class="section">
    <h2>Resource Manager</h2>
    <div class="card">
      <h3>Resource Utilization</h3>
      <div id="resources-data">Loading...</div>
    </div>
  </section>

  <section id="governor" class="section">
    <h2>Resource Governor (M6)</h2>
    <div class="card">
      <h3>Memory Pressure</h3>
      <div id="gov-memory-pressure">Loading...</div>
    </div>
    <div class="card">
      <h3>Adaptive Concurrency</h3>
      <div id="gov-adaptive">Loading...</div>
    </div>
    <div class="card">
      <h3>Queue Lengths</h3>
      <div id="gov-queues">Loading...</div>
    </div>
    <div class="card">
      <h3>Local Resources</h3>
      <div id="gov-local-resources">Loading...</div>
    </div>
  </section>

  <section id="mcp" class="section">
    <h2>Modular MCP Manager</h2>
    <div class="card">
      <table id="mcp-table">
        <thead><tr><th>Module</th><th>Version</th><th>Status</th><th>Health</th></tr></thead>
        <tbody id="mcp-tbody"></tbody>
      </table>
    </div>
  </section>

  <section id="pse" class="section">
    <h2>PSE Center</h2>
    <div class="card">
      <h3>Problems Discovered</h3>
      <table id="pse-problems-table">
        <thead><tr><th>ID</th><th>Description</th><th>Severity</th><th>Source</th></tr></thead>
        <tbody id="pse-problems-tbody"></tbody>
      </table>
    </div>
    <div class="card">
      <h3>Proposals</h3>
      <table id="pse-proposals-table">
        <thead><tr><th>ID</th><th>Problem</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody id="pse-proposals-tbody"></tbody>
      </table>
    </div>
  </section>

  <section id="logs" class="section">
    <h2>Logs &amp; Diagnostics</h2>
    <div class="card">
      <div id="logs-content">Loading...</div>
    </div>
  </section>

  <section id="chat" class="section">
    <h2>Agent Chat</h2>
    <div class="chat-layout">
      <div class="chat-sidebar">
        <div class="card">
          <h3>Conversations</h3>
          <div class="card">
            <input type="text" id="chat-search" placeholder="Search conversations" />
            <div id="chat-conversations-list">Loading...</div>
          </div>
          <div class="card" style="margin-top:12px;">
            <h3>Channels</h3>
            <div id="chat-channels-list">Loading...</div>
          </div>
          <div class="card" style="margin-top:12px;">
            <h3>Agent Presence</h3>
            <div id="chat-agents-list">Loading...</div>
          </div>
        </div>
      </div>
      <div class="chat-main">
        <div class="chat-header">
          <h3 id="chat-current-conversation">Select a conversation</h3>
          <div id="chat-connection-status" class="status-indicator">Disconnected</div>
        </div>
        <div class="chat-messages" id="chat-messages">
          <div class="chat-empty">Select a conversation to view messages</div>
        </div>
        <div class="chat-composer-card card">
          <div class="chat-composer">
            <input type="text" id="chat-message-input" placeholder="Type a message..." />
            <select id="chat-message-type">
              <option value="direct">Direct</option>
              <option value="channel">Channel</option>
              <option value="broadcast">Broadcast</option>
            </select>
            <button id="chat-send-btn" disabled>Send</button>
            <div id="chat-send-result"></div>
          </div>
        </div>
      </div>
    </div>
  </section>
</div>
<script src="/app.js"></script>
</body>
</html>"""

    def _css(self) -> str:
        return """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, -apple-system, sans-serif; background: #f5f5f7; color: #1d1d1f; padding: 20px; }
.dashboard { max-width: 1200px; margin: 0 auto; }
header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; padding: 20px 0; border-bottom: 1px solid #d2d2d7; }
h1 { font-size: 24px; font-weight: 600; letter-spacing: -0.02em; }
.status-indicator { font-size: 12px; padding: 4px 10px; border: 1px solid #d2d2d7; border-radius: 12px; background: #fff; }
nav { display: flex; gap: 8px; margin-bottom: 20px; flex-wrap: wrap; }
nav button { padding: 8px 16px; border: 1px solid #d2d2d7; background: #fff; border-radius: 8px; cursor: pointer; font-size: 14px; transition: all 0.2s; }
nav button:hover { background: #f5f5f7; border-color: #0071e3; }
nav button.active { background: #0071e3; color: #fff; border-color: #0071e3; }
.section { display: none; margin-bottom: 20px; }
.section.active { display: block; }
h2 { font-size: 20px; margin-bottom: 12px; font-weight: 600; }
.card { background: #fff; border: 1px solid #d2d2d7; border-radius: 12px; padding: 16px; margin-bottom: 16px; }
h3 { font-size: 16px; margin-bottom: 12px; font-weight: 600; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 20px; }
.big-number { font-size: 32px; font-weight: 700; color: #0071e3; }
.stat-label { font-size: 12px; color: #86868b; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #f0f0f0; }
th { background: #f8f8f8; font-weight: 600; color: #86868b; }
tr:hover { background: #f5f5f7; }
form { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
form input, form select { padding: 8px; border: 1px solid #d2d2d7; border-radius: 6px; font-size: 13px; }
form button { padding: 8px 16px; background: #0071e3; color: #fff; border: none; border-radius: 6px; cursor: pointer; }
form button:hover { background: #0077ed; }
#spawn-result { margin-top: 10px; font-size: 13px; }
.status-healthy { color: #34c759; }
.status-unhealthy { color: #ff3b30; }
.status-unknown { color: #afb2b8; }
.approve-btn { background: #34c759; color: #fff; border: none; padding: 4px 10px; border-radius: 4px; cursor: pointer; margin-right: 4px; }
.reject-btn { background: #ff3b30; color: #fff; border: none; padding: 4px 10px; border-radius: 4px; cursor: pointer; }
.stop-btn { background: #afb2b8; color: #fff; border: none; padding: 4px 10px; border-radius: 4px; cursor: pointer; }
.log-entry { font-family: monospace; font-size: 11px; padding: 4px 8px; border-bottom: 1px solid #f0f0f0; white-space: pre-wrap; }

/* Chat styles (M3) */
.chat-layout { display: flex; gap: 16px; height: calc(100vh - 140px); }
.chat-sidebar { flex: 0 0 320px; display: flex; flex-direction: column; gap: 12px; overflow-y: auto; }
.chat-main { flex: 1; display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.chat-header { display: flex; justify-content: space-between; align-items: center; padding-bottom: 8px; border-bottom: 1px solid #d2d2d7; }
.chat-messages { flex: 1; overflow-y: auto; border: 1px solid #d2d2d7; border-radius: 8px; padding: 12px; background: #fff; display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.chat-empty { color: #86868b; font-size: 14px; text-align: center; margin-top: 40px; }
.chat-message { display: flex; gap: 8px; padding: 8px; border-radius: 8px; max-width: 80%; }
.chat-message.self { margin-left: auto; background: #e7f5ff; border: 1px solid #0071e3; }
.chat-message.other { margin-right: auto; background: #f5f5f7; border: 1px solid #d2d2d7; }
.chat-message.system { margin-left: auto; margin-right: auto; max-width: 100%; background: #fff7e6; border: 1px solid #ffd08c; font-style: italic; }
.chat-message .sender { font-size: 11px; font-weight: 600; color: #86868b; margin-bottom: 2px; }
.chat-message .content { font-size: 13px; line-height: 1.4; white-space: pre-wrap; }
.chat-message .timestamp { font-size: 10px; color: #afb2b8; margin-top: 4px; }
.chat-composer { display: flex; gap: 8px; align-items: center; }
.chat-composer input[type="text"] { flex: 1; padding: 8px; border: 1px solid #d2d2d7; border-radius: 6px; font-size: 13px; }
.chat-composer select { padding: 8px; border: 1px solid #d2d2d7; border-radius: 6px; font-size: 13px; }
.chat-composer button { padding: 8px 16px; background: #0071e3; color: #fff; border: none; border-radius: 6px; cursor: pointer; }
.chat-composer button:disabled { background: #afb2b8; cursor: not-allowed; }
.chat-composer button:hover:not(:disabled) { background: #0077ed; }
#chat-send-result { font-size: 11px; margin-top: 4px; }
.conversation-item, .channel-item, .agent-item { padding: 8px; border: 1px solid #d2d2d7; border-radius: 6px; cursor: pointer; font-size: 13px; }
.conversation-item:hover, .channel-item:hover, .agent-item:hover { background: #f5f5f7; border-color: #0071e3; }
.conversation-item.active { background: #e7f5ff; border-color: #0071e3; }
.conversation-item .name { font-weight: 600; }
.conversation-item .meta { font-size: 11px; color: #86868b; margin-top: 2px; }
.agent-item .status-badge { font-size: 10px; padding: 2px 6px; border-radius: 10px; margin-left: 6px; }
.status-online { background: #34c759; color: #fff; }
.status-offline { background: #afb2b8; color: #fff; }
"""

    def _js(self) -> str:
        return """
let currentSection = 'overview';

function showSection(name) {
  document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
  document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
  document.getElementById(name).classList.add('active');
  document.querySelector(`nav button[onclick="showSection('${name}')"]`).classList.add('active');
  currentSection = name;
  loadData();
}

async function loadData() {
  try {
    const res = await fetch('/api/overview');
    const data = await res.json();
    document.getElementById('stat-active-agents').textContent = data.active_agents || 0;
    document.getElementById('stat-running-agents').textContent = data.running_agents || 0;
    document.getElementById('stat-available-slots').textContent = data.available_slots || 0;
    document.getElementById('stat-pending-tasks').textContent = data.pending_tasks || 0;
    document.getElementById('stat-completed-tasks').textContent = data.completed_tasks || 0;
    document.getElementById('stat-failed-tasks').textContent = data.failed_tasks || 0;

    const redisEl = document.getElementById('stat-redis');
    redisEl.textContent = data.redis_healthy ? 'Healthy' : 'Down';
    redisEl.className = 'big-number ' + (data.redis_healthy ? 'status-healthy' : 'status-unhealthy');

    const activityEl = document.getElementById('recent-activity');
    if (data.recent_activity && data.recent_activity.length) {
      activityEl.innerHTML = data.recent_activity.map(a => `<div class="log-entry">${JSON.stringify(a)}</div>`).join('');
    } else {
      activityEl.innerHTML = '<div class="log-entry">No recent activity</div>';
    }
  } catch (e) { console.error(e); }

  if (currentSection === 'agents') loadAgents();
  if (currentSection === 'tasks') loadTasks();
  if (currentSection === 'models') loadModels();
  if (currentSection === 'resources') loadResources();
  if (currentSection === 'governor') loadGovernor();
  if (currentSection === 'mcp') loadMCP();
  if (currentSection === 'pse') loadPSE();
  if (currentSection === 'logs') loadLogs();
  if (currentSection === 'chat') loadChat();
}

async function loadAgents() {
  const res = await fetch('/api/agents');
  const agents = await res.json();
  const tbody = document.getElementById('agents-tbody');
  tbody.innerHTML = agents.map(a => `
    <tr>
      <td>${a.agent_id}</td>
      <td>${a.role}</td>
      <td>${a.model}</td>
      <td><span class="status-${a.status || 'unknown'}">${a.status}</span></td>
      <td>${a.task_id || '-'}</td>
      <td><button class="stop-btn" onclick="stopAgent('${a.agent_id}')">Stop</button></td>
    </tr>
  `).join('');
}

async function loadTasks() {
  const res = await fetch('/api/tasks');
  const tasks = await res.json();
  const tbody = document.getElementById('tasks-tbody');
  tbody.innerHTML = tasks.map(t => `
    <tr>
      <td>${t.task_id}</td>
      <td>${t.title}</td>
      <td>${t.status}</td>
      <td>${t.priority}</td>
      <td>${t.role_required || '-'}</td>
      <td>${t.assigned_agent_id || '-'}</td>
    </tr>
  `).join('');
}

async function loadModels() {
  const res = await fetch('/api/models');
  const data = await res.json();
  const tbody = document.getElementById('models-tbody');
  const roles = data.role_assignments || {};
  const health = data.health || {};
  tbody.innerHTML = Object.entries(roles).map(([role, model]) => `
    <tr>
      <td>${role}</td>
      <td>${model}</td>
      <td><span class="status-${health[model] ? 'healthy' : 'unknown'}">${health[model] !== false ? 'Healthy' : 'Unknown'}</span></td>
    </tr>
  `).join('');
}

async function loadResources() {
  const res = await fetch('/api/resources');
  const data = await res.json();
  document.getElementById('resources-data').innerHTML = `
    <p>Agents: ${data.agent_concurrency || 0} / ${data.max_agents || 7}</p>
    <p>Model requests: ${data.model_request_concurrency || 0} / ${data.max_model_requests || 7}</p>
    <p>Redis: ${data.redis_healthy ? 'Healthy' : 'Down'}</p>
  `;
}

async function loadGovernor() {
  const res = await fetch('/api/resources/governor');
  const data = await res.json();
  if (!data.success) {
    document.getElementById('gov-memory-pressure').innerHTML = '<p style="color:#86868b">ResourceGovernor not available</p>';
    document.getElementById('gov-adaptive').innerHTML = '<p style="color:#86868b">ResourceGovernor not available</p>';
    document.getElementById('gov-queues').innerHTML = '<p style="color:#86868b">ResourceGovernor not available</p>';
    document.getElementById('gov-local-resources').innerHTML = '<p style="color:#86868b">ResourceGovernor not available</p>';
    return;
  }
  const stats = data.stats || {};
  const tracker = stats.tracker || {};
  const adaptive = stats.adaptive_concurrency || {};
  const queues = stats.queue_lengths || {};
  const local = data.snapshot || {};
  const pressure = data.memory_pressure || 'UNKNOWN';

  document.getElementById('gov-memory-pressure').innerHTML = `
    <p>Pressure: <strong>${pressure}</strong></p>
    <p>Agent concurrency: ${tracker.agent_concurrency?.current || 0} / ${tracker.agent_concurrency?.max || 7}</p>
    <p>Model requests: ${tracker.model_request_concurrency?.current || 0} / ${tracker.model_request_concurrency?.max || 7}</p>
    <p>Tool executions: ${tracker.tool_execution_concurrency?.current || 0} / ${tracker.tool_execution_concurrency?.max || 5}</p>
    <p>Provider RPM: ${tracker.provider_rpm?.current || 0} / ${tracker.provider_rpm?.max || 100}</p>
  `;

  document.getElementById('gov-adaptive').innerHTML = `
    ${Object.entries(adaptive).map(([rt, s]) => `
      <p>${rt}: effective=${s.effective_max || 1}, hard=${s.hard_max || 1}, error_rate=${(s.error_rate || 0).toFixed(3)}</p>
    `).join('')}
  `;

  document.getElementById('gov-queues').innerHTML = `
    ${Object.entries(queues).map(([rt, len]) => `
      <p>${rt}: ${len} queued</p>
    `).join('') || '<p>No queued items</p>'}
  `;

  document.getElementById('gov-local-resources').innerHTML = `
    <p>Memory: ${local.mem_used_kb || 0} KB used / ${local.mem_total_kb || 0} KB total</p>
    <p>CPU: ${local.cpu_percent || 0}%</p>
    <p>Load 1m: ${local.load_1m || 0}</p>
  `;
}

async function loadMCP() {
  const res = await fetch('/api/mcp');
  const data = await res.json();
  const tbody = document.getElementById('mcp-tbody');
  const modules = data.modules || [];
  const health = data.health || {};
  tbody.innerHTML = modules.map(m => `
    <tr>
      <td>${m.module_id}</td>
      <td>${m.version}</td>
      <td>${m.health_status || 'unknown'}</td>
      <td><span class="status-${health[m.module_id] || 'unknown'}">${health[m.module_id] || 'unknown'}</span></td>
    </tr>
  `).join('');
}

async function loadPSE() {
  const res = await fetch('/api/pse');
  const data = await res.json();

  const problemsTbody = document.getElementById('pse-problems-tbody');
  problemsTbody.innerHTML = (data.problems || []).map(p => `
    <tr>
      <td>${p.problem_id}</td>
      <td>${p.description}</td>
      <td>${p.severity}</td>
      <td>${p.source}</td>
    </tr>
  `).join('');

  const proposalsTbody = document.getElementById('pse-proposals-tbody');
  proposalsTbody.innerHTML = (data.proposals || []).map(p => `
    <tr>
      <td>${p.proposal_id}</td>
      <td>${p.problem_statement}</td>
      <td>${p.status}</td>
      <td>
        ${p.status === 'evaluated' ? `
          <button class="approve-btn" onclick="approvePSE('${p.proposal_id}')">Approve</button>
          <button class="reject-btn" onclick="rejectPSE('${p.proposal_id}')">Reject</button>
        ` : '--'}
      </td>
    </tr>
  `).join('');
}

async function loadLogs() {
  const res = await fetch('/api/logs');
  const data = await res.json();
  document.getElementById('logs-content').innerHTML = (data.logs || []).map(l => `<div class="log-entry">${JSON.stringify(l)}</div>`).join('');
}

let currentConversationId = null;
let chatPollInterval = null;

async function loadChat() {
  await loadConversations();
  await loadChannels();
  await loadAgentsPresence();
  if (currentConversationId) {
    await loadMessages(currentConversationId);
  }
  startChatPoll();
}

async function loadConversations() {
  try {
    const res = await fetch('/api/conversations');
    const data = await res.json();
    const container = document.getElementById('chat-conversations-list');
    if (!data.success || !data.conversations) {
      container.innerHTML = '<div style="color:#86868b;font-size:12px">No conversations</div>';
      return;
    }
    container.innerHTML = data.conversations.map(c => `
      <div class="conversation-item ${currentConversationId === c.conversation_id ? 'active' : ''}" onclick="selectConversation('${c.conversation_id}')">
        <div class="name">${htmlEscape(c.sender_id || 'Unknown')}</div>
        <div class="meta">${c.message_type || 'direct'} • ${c.last_message_at || ''}</div>
      </div>
    `).join('');
  } catch (e) { console.error(e); }
}

async function loadChannels() {
  try {
    const res = await fetch('/api/channels');
    const data = await res.json();
    const container = document.getElementById('chat-channels-list');
    if (!data.success || !data.channels) {
      container.innerHTML = '<div style="color:#86868b;font-size:12px">No channels</div>';
      return;
    }
    container.innerHTML = data.channels.map(c => `
      <div class="channel-item" onclick="selectChannel('${c.channel_id}')">
        <div class="name">${htmlEscape(c.name || c.channel_id)}</div>
        <div class="meta">${c.channel_type || 'group'}</div>
      </div>
    `).join('');
  } catch (e) { console.error(e); }
}

async function loadAgentsPresence() {
  try {
    const res = await fetch('/api/agents/presence');
    const data = await res.json();
    const container = document.getElementById('chat-agents-list');
    if (!data.success || !data.agents) {
      container.innerHTML = '<div style="color:#86868b;font-size:12px">No agents</div>';
      return;
    }
    container.innerHTML = data.agents.map(a => `
      <div class="agent-item">
        <div>${htmlEscape(a.agent_id)}</div>
        <div class="meta">${a.role || ''} <span class="status-badge ${a.status === 'running' ? 'status-online' : 'status-offline'}">${a.status || 'idle'}</span></div>
      </div>
    `).join('');
  } catch (e) { console.error(e); }
}

async function selectConversation(conversationId) {
  currentConversationId = conversationId;
  document.getElementById('chat-current-conversation').textContent = 'Conversation: ' + conversationId;
  document.getElementById('chat-send-btn').disabled = false;
  await loadMessages(conversationId);
  // Refresh conversations list to update active state
  loadConversations();
}

async function selectChannel(channelId) {
  currentConversationId = 'conv-channel-' + channelId;
  document.getElementById('chat-current-conversation').textContent = 'Channel: ' + channelId;
  document.getElementById('chat-send-btn').disabled = false;
  await loadMessages(currentConversationId);
}

async function loadMessages(conversationId) {
  try {
    const res = await fetch('/api/messages?conversation_id=' + encodeURIComponent(conversationId) + '&limit=50');
    const data = await res.json();
    const container = document.getElementById('chat-messages');
    if (!data.success || !data.messages) {
      container.innerHTML = '<div class="chat-empty">No messages</div>';
      return;
    }
    const isHuman = (senderId) => senderId === 'dashboard-user';
    container.innerHTML = data.messages.map(m => {
      const self = isHuman(m.sender_id);
      const typeClass = m.message_type === 'system' ? 'system' : (self ? 'self' : 'other');
      return `
        <div class="chat-message ${typeClass}">
          <div class="sender">${htmlEscape(m.sender_id || 'unknown')} (${m.sender_role || ''})</div>
          <div class="content">${htmlEscape(m.content || '')}</div>
          <div class="timestamp">${m.created_at || ''}</div>
        </div>
      `;
    }).join('');
    container.scrollTop = container.scrollHeight;
  } catch (e) { console.error(e); }
}

async function sendMessage() {
  const input = document.getElementById('chat-message-input');
  const typeSelect = document.getElementById('chat-message-type');
  const content = input.value.trim();
  if (!content) return;
  const messageType = typeSelect.value;
  const recipientId = document.getElementById('chat-recipient-id')?.value || '';
  const channelId = document.getElementById('chat-channel-id')?.value || '';
  const resultDiv = document.getElementById('chat-send-result');

  try {
    const res = await fetch('/api/chat/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        recipient_id: recipientId || undefined,
        content: content,
        message_type: messageType,
        channel_id: channelId || undefined,
        conversation_id: currentConversationId || undefined,
      })
    });
    const result = await res.json();
    if (result.success) {
      input.value = '';
      resultDiv.innerHTML = '<span style="color:green">Sent</span>';
      setTimeout(() => { resultDiv.innerHTML = ''; }, 2000);
      if (currentConversationId) {
        await loadMessages(currentConversationId);
      }
      loadConversations();
    } else {
      resultDiv.innerHTML = '<span style="color:red">Error: ' + (result.error || 'unknown') + '</span>';
    }
  } catch (e) {
    resultDiv.innerHTML = '<span style="color:red">Error: ' + e.message + '</span>';
  }
}

function startChatPoll() {
  if (chatPollInterval) clearInterval(chatPollInterval);
  chatPollInterval = setInterval(async () => {
    if (currentConversationId) {
      await loadMessages(currentConversationId);
    }
    loadConversations();
    loadAgentsPresence();
  }, 5000);
}

function htmlEscape(text) {
  if (!text) return '';
  return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// Wire up send button
document.addEventListener('DOMContentLoaded', function() {
  const btn = document.getElementById('chat-send-btn');
  const input = document.getElementById('chat-message-input');
  if (btn && input) {
    btn.addEventListener('click', sendMessage);
    input.addEventListener('keypress', function(e) {
      if (e.key === 'Enter') sendMessage();
    });
    input.addEventListener('input', function() {
      btn.disabled = !input.value.trim();
    });
  }
});

async function spawnAgent() {
  const agentId = document.getElementById('spawn-agent-id').value;
  const role = document.getElementById('spawn-role').value;
  const model = document.getElementById('spawn-model').value;
  const res = await fetch('/api/agents/spawn', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({agent_id: agentId, role, model})
  });
  const result = await res.json();
  document.getElementById('spawn-result').innerHTML = result.success
    ? `<span style="color:green">Spawned: ${result.agent_id}</span>`
    : `<span style="color:red">Error: ${result.error}</span>`;
  if (result.success) loadAgents();
}

async function stopAgent(agentId) {
  const res = await fetch('/api/agents/stop', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({agent_id: agentId})
  });
  const result = await res.json();
  if (result.success) loadAgents();
}

async function approvePSE(proposalId) {
  const res = await fetch('/api/pse/approve', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({proposal_id: proposalId, approver: 'dashboard-user'})
  });
  const result = await res.json();
  if (result.success) loadPSE();
}

async function rejectPSE(proposalId) {
  const reason = prompt('Rejection reason:');
  if (!reason) return;
  const res = await fetch('/api/pse/reject', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({proposal_id: proposalId, reason})
  });
  const result = await res.json();
  if (result.success) loadPSE();
}

// Poll for live updates every 5 seconds
setInterval(loadData, 5000);

// Initial load
loadData();
"""


def await_safe(coro):
    """Safely run an async coroutine from sync context."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Can't run in running loop — return empty
            return []
        return loop.run_until_complete(coro)
    except RuntimeError:
        return []


if __name__ == "__main__":
    import asyncio
    import sys

    from arrc.core.config import load_config
    from arrc.core.logging import setup_logging, logger
    from arrc.core.resource_governor import ResourceGovernor
    from arrc.persistence.database import init_db

    config = load_config()
    setup_logging(level=config.log_level, debug=config.debug)

    db = init_db(config.sqlite_path)
    governor = ResourceGovernor(db=db)

    dashboard = DashboardServer(
        host=os.environ.get("ARRC_DASHBOARD_HOST", "127.0.0.1"),
        port=int(os.environ.get("ARRC_DASHBOARD_PORT", "8080")),
        resource_governor=governor,
    )
    dashboard.start()

    logger.info(
        "Dashboard started",
        extra={
            "component": "dashboard",
            "host": config.dashboard_host,
            "port": config.dashboard_port,
            "auth_required": dashboard._auth_required,
        },
    )

    try:
        while True:
            import asyncio as _asyncio
            _asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutdown requested", extra={"component": "dashboard"})
    finally:
        dashboard.stop()
        db.close()
