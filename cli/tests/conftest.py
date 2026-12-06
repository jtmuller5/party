import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class Stub:
    """A tiny stand-in for the Party server: records requests, answers from `routes`."""

    def __init__(self):
        self.requests = []
        self.routes = {}   # (method, path) -> (status, body) or callable(body) -> (status, body)
        self.delay = 0

    def handler(self):
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                stub.requests.append({"method": self.command, "path": self.path, "body": body,
                                      "auth": self.headers.get("Authorization")})
                if stub.delay:
                    import time
                    time.sleep(stub.delay)
                route = stub.routes.get((self.command, self.path), (404, {"detail": "no route"}))
                status, out = route(body) if callable(route) else route
                raw = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _do

        return H


@pytest.fixture
def stub(monkeypatch, tmp_path):
    s = Stub()
    server = ThreadingHTTPServer(("127.0.0.1", 0), s.handler())
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    monkeypatch.setenv("PARTY_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("PARTY_TOKEN", "tok")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    yield s
    server.shutdown()
