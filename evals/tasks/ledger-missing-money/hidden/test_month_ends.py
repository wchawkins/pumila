import contextlib
import datetime as dt
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from ledger.cli import main
from ledger.dates import month_bounds
from ledger.store import Store
from ledger.web import make_app


class MonthEnds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"
        os.environ["LEDGER_FILE"] = str(self.path)
        self.store = Store(self.path)
        for day, cents in (("2024-02-29", 100), ("2024-03-01", 200), ("2024-03-31", 400), ("2024-04-01", 800),
                           ("2024-12-31", 1600), ("2025-01-01", 3200)):
            self.store.add(dt.date.fromisoformat(day), cents, "food")

    def tearDown(self):
        os.environ.pop("LEDGER_FILE", None)
        self.tmp.cleanup()

    def test_bounds_follow_the_docstring(self):
        self.assertEqual(month_bounds("2024-03"), (dt.date(2024, 3, 1), dt.date(2024, 4, 1)))
        self.assertEqual(month_bounds("2024-12"), (dt.date(2024, 12, 1), dt.date(2025, 1, 1)))
        self.assertEqual(month_bounds("2024-02"), (dt.date(2024, 2, 1), dt.date(2024, 3, 1)))

    def test_last_day_counts(self):
        self.assertEqual([e.amount for e in self.store.in_month("2024-03")], [200, 400])
        self.assertEqual([e.amount for e in self.store.in_month("2024-02")], [100])
        self.assertEqual([e.amount for e in self.store.in_month("2024-12")], [1600])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["report", "2024-03"])
        self.assertEqual(out.getvalue(), "2024-03: $6.00 in 2 expenses\n  food: $6.00\n")

    def test_web_report(self):
        environ = {}
        setup_testing_defaults(environ)
        environ.update({"REQUEST_METHOD": "GET", "PATH_INFO": "/api/report", "QUERY_STRING": "month=2024-12"})
        body = b"".join(make_app(self.store)(environ, lambda *a: None))
        self.assertEqual(json.loads(body)["total"], 1600)


if __name__ == "__main__":
    unittest.main()
