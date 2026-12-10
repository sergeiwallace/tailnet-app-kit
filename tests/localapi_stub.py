from __future__ import annotations

import copy
import hashlib
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path

DNS_NAME = "example-host.tailnet.example."
CONFIG_PATH = "/localapi/v0/serve-config"
STATUS_PATH = "/localapi/v0/status"
WEB_KEY = "example-host.tailnet.example:443"


def config_with(handlers: dict[str, str]) -> dict:
    return {
        "TCP": {"443": {"HTTPS": True}},
        "Web": {
            WEB_KEY: {
                "Handlers": {path: {"Proxy": proxy} for path, proxy in handlers.items()}
            }
        },
    }


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    errors: list[BaseException]

    def handle_error(self, request: object, client_address: object) -> None:
        self.errors.append(sys.exc_info()[1])


class LocalAPIStub:
    def __init__(self, config: dict | None = None) -> None:
        self.directory = Path(tempfile.mkdtemp(prefix="tak-"))
        self.socket_path = str(self.directory / "tailscaled.sock")
        self.config = copy.deepcopy(config or {})
        self.lock = threading.Lock()
        self.requests: list[tuple[str, str, str]] = []
        self.posts = 0
        self.stale_gets = 0
        self.stale_config: dict | None = None
        self.fail_posts: set[int] = set()
        self.fail_gets: set[int] = set()
        self.drop_posts: set[int] = set()
        self._config_gets = 0
        self.after_first_get: Callable[[LocalAPIStub], None] | None = None
        self.after_post: Callable[[LocalAPIStub], None] | None = None
        self.get_delay = 0.0
        self.status_reply: tuple[int, dict] = (200, {"Self": {"DNSName": DNS_NAME}})
        self._gets = 0
        self._server: _Server | None = None

    @property
    def etag(self) -> str:
        return hashlib.sha256(
            json.dumps(self.config, sort_keys=True).encode()
        ).hexdigest()

    def canonical(self) -> str:
        return json.dumps(self.config, sort_keys=True)

    def start(self) -> LocalAPIStub:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return

            def _send(
                self, status: int, body: dict | None, etag: str | None = None
            ) -> None:
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if etag is not None:
                    self.send_header("Etag", etag)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if stub.get_delay:
                    time.sleep(stub.get_delay)
                with stub.lock:
                    stub.requests.append(("GET", self.path, ""))
                    if self.headers.get("Sec-Tailscale") != "localapi":
                        self._send(403, {"error": "missing Sec-Tailscale"})
                        return
                    if self.path == STATUS_PATH:
                        self._send(*stub.status_reply)
                        return
                    if self.path != CONFIG_PATH:
                        self._send(404, {"error": f"no route {self.path}"})
                        return
                    stub._config_gets += 1
                    if stub._config_gets in stub.fail_gets:
                        self._send(500, {})
                        return
                    if stub.stale_gets and stub.stale_config is not None:
                        stub.stale_gets -= 1
                        stale = stub.stale_config
                        self._send(
                            200,
                            stale,
                            hashlib.sha256(
                                json.dumps(stale, sort_keys=True).encode()
                            ).hexdigest(),
                        )
                        return
                    reply, etag = copy.deepcopy(stub.config), stub.etag
                    stub._gets += 1
                    if stub._gets == 1 and stub.after_first_get is not None:
                        stub.after_first_get(stub)
                    self._send(200, reply, etag)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                with stub.lock:
                    stub.posts += 1
                    stub.requests.append(
                        ("POST", self.path, self.headers.get("If-Match", ""))
                    )
                    if self.path != CONFIG_PATH:
                        self._send(404, {"error": f"no route {self.path}"})
                        return
                    if self.headers.get("Sec-Tailscale") != "localapi":
                        self._send(403, {"error": "missing Sec-Tailscale"})
                        return
                    if stub.posts in stub.drop_posts:
                        self.close_connection = True
                        return
                    if stub.posts in stub.fail_posts:
                        self._send(500, {"error": "stub failure"})
                        return
                    if self.headers.get("If-Match") != stub.etag:
                        self._send(412, {"error": "etag mismatch"})
                        return
                    previous = copy.deepcopy(stub.config)
                    stub.config = body
                    if stub.stale_gets:
                        stub.stale_config = previous
                    if stub.after_post is not None:
                        stub.after_post(stub)
                    self._send(200, None)

        self._server = _Server(self.socket_path, Handler)
        self._server.errors = []
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)
        os.rmdir(self.directory)
