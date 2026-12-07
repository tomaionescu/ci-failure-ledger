"""A stub of the GitHub API on 127.0.0.1 for the client and CLI tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class Handler(BaseHTTPRequestHandler):
    def serve(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        self.server.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        routes = self.server.routes
        resp = routes.get((self.command, self.path)) or routes.get((self.command, self.path.split("?")[0]))
        if isinstance(resp, list):  # a sequence of responses, the last one repeats
            resp = resp.pop(0) if len(resp) > 1 else resp[0]
        status, headers, data = resp or (404, {}, {"message": "Not Found"})
        data = data.encode() if isinstance(data, str) else json.dumps(data).encode()
        self.send_response(status)
        for k, v in {"content-length": str(len(data)), **headers}.items():
            self.send_header(k, v.replace("{url}", self.server.url))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PATCH = serve

    def log_message(self, *args):
        pass


@pytest.fixture
def stub():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.routes, server.seen = {}, []
    server.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
