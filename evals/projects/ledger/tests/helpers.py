"""Shared test helpers: a store in a temp folder, and calling the WSGI app without a server."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from ledger.store import Store


class StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "ledger.json"
        self.store = Store(self.path)
        self._env = os.environ.get("LEDGER_FILE")
        os.environ["LEDGER_FILE"] = str(self.path)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("LEDGER_FILE", None)
        else:
            os.environ["LEDGER_FILE"] = self._env
        self._tmp.cleanup()


def call(app, method: str, path: str, body=None, query: str = ""):
    """Returns (status code, headers dict, body bytes)."""
    environ: dict = {}
    setup_testing_defaults(environ)
    raw = b"" if body is None else json.dumps(body).encode()
    environ.update({"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
                    "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw)})
    seen = {}

    def start_response(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    out = b"".join(app(environ, start_response))
    return int(seen["status"].split()[0]), seen["headers"], out
