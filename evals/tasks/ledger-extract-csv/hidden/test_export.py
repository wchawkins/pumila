import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from ledger.cli import main
from ledger.export import to_csv
from ledger.models import Expense
from ledger.store import Store
from ledger.web import make_app

EXPECTED = ('id,date,amount,category,note\n'
            '1,2024-03-02,18.75,food,"lunch, with Sam"\n'
            '2,2024-03-05,1234.50,housing,\n'
            '3,2024-04-01,0.05,fun,"say ""hi"""\n')


class Export(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"
        os.environ["LEDGER_FILE"] = str(self.path)
        self.store = Store(self.path)
        self.store.add(dt.date(2024, 3, 2), 1875, "food", "lunch, with Sam")
        self.store.add(dt.date(2024, 3, 5), 123450, "housing")
        self.store.add(dt.date(2024, 4, 1), 5, "fun", 'say "hi"')

    def tearDown(self):
        os.environ.pop("LEDGER_FILE", None)
        self.tmp.cleanup()

    def test_to_csv(self):
        self.assertEqual(to_csv(self.store.all()), EXPECTED)
        self.assertEqual(to_csv([]), "id,date,amount,category,note\n")
        self.assertEqual(to_csv([Expense(7, dt.date(2024, 1, 1), 100, "other")]),
                         "id,date,amount,category,note\n7,2024-01-01,1.00,other,\n")

    def test_cli_output_is_unchanged(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["export"])
        self.assertEqual(out.getvalue(), EXPECTED)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["export", "--month", "2024-04"])
        self.assertEqual(out.getvalue(), 'id,date,amount,category,note\n3,2024-04-01,0.05,fun,"say ""hi"""\n')

    def test_web_output_is_unchanged(self):
        environ = {}
        setup_testing_defaults(environ)
        environ.update({"REQUEST_METHOD": "GET", "PATH_INFO": "/api/expenses.csv"})
        seen = {}
        body = b"".join(make_app(self.store)(environ, lambda s, h: seen.update(status=s, headers=dict(h))))
        self.assertEqual(body.decode(), EXPECTED)
        self.assertEqual(seen["headers"]["Content-Type"], "text/csv; charset=utf-8")


if __name__ == "__main__":
    unittest.main()
