import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from ledger.store import Store
from ledger.web import make_app


def call(app, method, path):
    environ = {}
    setup_testing_defaults(environ)
    environ.update({"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": "0", "wsgi.input": io.BytesIO()})
    seen = {}
    body = b"".join(app(environ, lambda status, headers: seen.update(status=status)))
    return int(seen["status"].split()[0]), body


class Delete(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"
        self.store = Store(self.path)
        for day in (2, 3, 4):
            self.store.add(dt.date(2024, 3, day), 100 * day, "food")
        self.app = make_app(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_delete(self):
        self.assertTrue(self.store.delete(2))
        self.assertFalse(self.store.delete(2))
        self.assertFalse(self.store.delete(99))
        self.assertEqual([e.id for e in Store(self.path).all()], [1, 3])

    def test_endpoint(self):
        status, body = call(self.app, "DELETE", "/api/expenses/2")
        self.assertEqual((status, body), (204, b""))
        self.assertEqual([e["id"] for e in json.loads(self.path.read_text())["expenses"]], [1, 3])
        status, body = call(self.app, "GET", "/api/expenses")
        self.assertEqual([e["id"] for e in json.loads(body)], [1, 3])

    def test_unknown_id(self):
        status, body = call(self.app, "DELETE", "/api/expenses/2")
        status, body = call(self.app, "DELETE", "/api/expenses/2")
        self.assertEqual((status, json.loads(body)), (404, {"error": "no expense with id 2"}))
        status, body = call(self.app, "DELETE", "/api/expenses/42")
        self.assertEqual((status, json.loads(body)), (404, {"error": "no expense with id 42"}))

    def test_other_routes_still_work(self):
        self.assertEqual(call(self.app, "GET", "/api/expenses")[0], 200)
        self.assertEqual(call(self.app, "GET", "/api/expenses.csv")[0], 200)
        # The spec says nothing about GET on one expense: a 404 or 405, or that one expense, is fine.
        # Answering with the whole list (an over-broad route) is not.
        status, body = call(self.app, "GET", "/api/expenses/2")
        if status == 200:
            data = json.loads(body)
            self.assertIsInstance(data, dict, "GET /api/expenses/2 answered with the whole list")
            self.assertEqual(data.get("id"), 2)
        else:
            self.assertIn(status, (404, 405))


if __name__ == "__main__":
    unittest.main()
