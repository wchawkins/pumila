"""A development server for the built site, on this machine only."""
from __future__ import annotations

import functools
import http.server
from pathlib import Path

from . import log


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - the base class's signature
        log.debug(format % args)


def serve(folder: Path, port: int = 8000) -> None:
    handler = functools.partial(_QuietHandler, directory=str(folder))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        log.info(f"Serving {folder} on http://127.0.0.1:{port} (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
