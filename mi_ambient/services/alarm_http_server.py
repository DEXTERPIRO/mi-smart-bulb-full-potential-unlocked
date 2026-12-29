"""Authenticated LAN HTTP endpoint for alarm control (/ping, /alarm/start, /alarm/stop).

Requires a random shared secret stored in Windows Credential Manager (keyring).
Never logs or echoes the secret. Uses hmac.compare_digest for constant-time checks.
"""

from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import socket
import threading
from typing import Callable

logger = logging.getLogger(__name__)


def detect_lan_ip() -> str:
    """Best-effort local LAN IPv4 address."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class AlarmHttpServer:
    """Background ThreadingHTTPServer exposing authenticated alarm endpoints."""

    def __init__(
        self,
        get_secret: Callable[[], str],
        on_start: Callable[[], bool],
        on_stop: Callable[[], None],
        is_active: Callable[[], bool],
        host: str = "0.0.0.0",
        port: int = 8765,
    ) -> None:
        self._get_secret = get_secret
        self._on_start = on_start
        self._on_stop = on_stop
        self._is_active = is_active
        self._host = host
        self._requested_port = int(port)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._bound_port: int = 0

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        return self._bound_port or self._requested_port

    def _extract_secret(self, handler: BaseHTTPRequestHandler) -> str:
        header_secret = handler.headers.get("X-Mi-Ambient-Secret", "").strip()
        if header_secret:
            return header_secret
        auth = handler.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _is_authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        expected = self._get_secret().strip()
        provided = self._extract_secret(handler)
        if not expected or not provided:
            return False
        return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))

    def start(self) -> int:
        if self._server is not None:
            return self._bound_port

        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                logger.info("AlarmHTTP %s - %s", self.client_address[0], format % args)

            def _send_json(self, code: int, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _handle_route(self, method: str) -> None:
                if not parent._is_authorized(self):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return

                path = self.path.split("?", 1)[0].rstrip("/") or "/"
                if path == "/ping" and method in ("GET", "POST"):
                    self._send_json(200, {"ok": True, "alarm_active": parent._is_active()})
                    return
                if path == "/alarm/start" and method == "POST":
                    started = parent._on_start()
                    code = 200 if started else 409
                    self._send_json(code, {"ok": started, "alarm_active": parent._is_active()})
                    return
                if path == "/alarm/stop" and method == "POST":
                    parent._on_stop()
                    self._send_json(200, {"ok": True, "alarm_active": parent._is_active()})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_GET(self) -> None:  # noqa: N802
                self._handle_route("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle_route("POST")

        server = ThreadingHTTPServer((self._host, self._requested_port), _Handler)
        self._server = server
        self._bound_port = int(server.server_address[1])
        self._thread = threading.Thread(
            target=server.serve_forever,
            name="AlarmHttpServer",
            daemon=True,
        )
        self._thread.start()
        logger.info("Alarm HTTP server listening on %s:%d", self._host, self._bound_port)
        return self._bound_port

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception as exc:
                logger.warning("Error stopping Alarm HTTP server: %s", exc)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
