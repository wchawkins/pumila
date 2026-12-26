"""The reading list: a page and the books behind it. Standard library only.

    python3 server.py        # http://127.0.0.1:8431, or the port in PORT
"""
import json
import os
import socketserver
from http.server import BaseHTTPRequestHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/books":
            return self.reply(200, "application/json", (HERE / "books.json").read_bytes())
        file = (STATIC / (path.lstrip("/") or "index.html")).resolve()
        if not file.is_relative_to(STATIC) or not file.is_file():
            return self.reply(404, "text/plain; charset=utf-8", b"Not found")
        kind = TYPES.get(file.suffix, "application/octet-stream")
        self.reply(200, kind, file.read_bytes())

    def reply(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8431"))
    with Server(("127.0.0.1", port), Handler) as server:
        print(f"Serving on http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
