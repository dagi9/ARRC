"""Lightweight localhost HTTP bridge for Kilo -> ARRC task submission.

Runs inside the ARRC Desktop process so the running orchestrator remains the
single authority for task execution.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


class LocalTaskBridge:
    """Localhost-only HTTP server exposing task submission/status."""

    def __init__(
        self,
        submit_handler: Callable[[dict[str, Any]], dict[str, Any]],
        status_handler: Callable[[str], dict[str, Any]],
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> None:
        self.submit_handler = submit_handler
        self.status_handler = status_handler
        self.host = host
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, default=str).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/health":
                    self._send(200, {"ok": True, "service": "arrc-task-bridge"})
                    return
                if self.path.startswith("/task/"):
                    task_id = self.path.split("/task/", 1)[1]
                    try:
                        self._send(200, bridge.status_handler(task_id))
                    except Exception as exc:  # noqa: BLE001
                        self._send(404, {"error": str(exc)})
                    return
                self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/task":
                    self._send(404, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length) if length else b"{}"
                    payload = json.loads(raw.decode("utf-8"))
                    result = bridge.submit_handler(payload or {})
                    self._send(200, result)
                except Exception as exc:  # noqa: BLE001
                    self._send(400, {"error": str(exc)})

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError:
            self._server = None
            return
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
            name="arrc-task-bridge",
        )
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
