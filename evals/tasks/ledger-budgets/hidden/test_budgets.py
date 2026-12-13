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
from ledger.store import Store
from ledger.web import make_app


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def get(app, path, query=""):
    environ = {}
    setup_testing_defaults(environ)
    environ.update({"REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": query})
    seen = {}
    body = b"".join(app(environ, lambda status, headers: seen.update(status=status)))
    return int(seen["status"].split()[0]), json.loads(body)


class Budgets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"
        os.environ["LEDGER_FILE"] = str(self.path)
        self.store = Store(self.path)
        self.store.add(dt.date(2024, 3, 2), 2000, "food")
        self.store.add(dt.date(2024, 3, 20), 3250, "food")
        self.store.add(dt.date(2024, 3, 21), 21200, "fun")
        self.store.add(dt.date(2024, 4, 1), 999, "food")

    def tearDown(self):
        os.environ.pop("LEDGER_FILE", None)
        self.tmp.cleanup()

    def test_store(self):
        self.assertEqual(self.store.budgets(), {})
        self.store.set_budget("food", 20000)
        self.store.set_budget("fun", 5000)
        self.store.set_budget("food", 25000)
        data = json.loads(self.path.read_text())
        self.assertEqual(data["budgets"], {"food": 25000, "fun": 5000})
        self.assertEqual(Store(self.path).budgets(), {"food": 25000, "fun": 5000})
        self.assertEqual(len(Store(self.path).all()), 4)            # expenses are still there
        self.store.add(dt.date(2024, 3, 22), 100, "fun")             # and adding keeps the budgets
        self.assertEqual(Store(self.path).budgets(), {"food": 25000, "fun": 5000})

    def test_cli(self):
        code, out, _ = run("budget", "food", "200")
        self.assertEqual((code, out), (0, "Budget for food: $200.00\n"))
        run("budget", "fun", "200")
        run("budget", "health", "50.5")
        code, _, err = run("budget", "snacks", "10")
        self.assertEqual(code, 1)
        self.assertNotIn("snacks", Store(self.path).budgets())
        self.assertEqual(run("budget", "food", "lots")[0], 1)
        code, out, _ = run("report", "2024-03")
        self.assertEqual(out, "2024-03: $264.50 in 3 expenses\n"
                              "  fun: $212.00\n"
                              "  food: $52.50\n"
                              "  food budget: $52.50 of $200.00, $147.50 left\n"
                              "  fun budget: $212.00 of $200.00, $12.00 over\n"
                              "  health budget: $0.00 of $50.50, $50.50 left\n")

    def test_report_without_budgets_is_unchanged(self):
        self.assertEqual(run("report", "2024-04")[1], "2024-04: $9.99 in 1 expense\n  food: $9.99\n")

    def test_api(self):
        app = make_app(self.store)
        status, data = get(app, "/api/report", "month=2024-03")
        self.assertEqual((status, data["budgets"], data["total"]), (200, {}, 26450))
        self.store.set_budget("food", 20000)
        self.store.set_budget("fun", 20000)
        _, data = get(app, "/api/report", "month=2024-03")
        self.assertEqual(data["budgets"], {"food": {"budget": 20000, "spent": 5250, "left": 14750},
                                           "fun": {"budget": 20000, "spent": 21200, "left": -1200}})
        _, data = get(app, "/api/report", "month=2024-05")
        self.assertEqual(data["budgets"]["food"], {"budget": 20000, "spent": 0, "left": 20000})


if __name__ == "__main__":
    unittest.main()
