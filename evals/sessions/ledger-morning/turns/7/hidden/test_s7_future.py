import contextlib
import datetime as dt
import io
import json

from ledger.cli import main
from ledger.store import Store
from tests.helpers import StoreCase, call


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as e:     # argparse: an option that doesn't exist yet
            code = e.code
    return code, out.getvalue(), err.getvalue()


class NoFuture(StoreCase):
    def test_edit_refuses_a_future_date(self):
        self.store.add(dt.date(2024, 3, 2), 100, "food", "x")
        code, _, err = run("edit", "1", "--date", "2099-01-01", "--note", "y")
        self.assertEqual(code, 1)
        self.assertIn("ledger: dates can't be in the future: 2099-01-01", err)
        e = Store(self.path).get(1)
        self.assertEqual((e.date, e.note), (dt.date(2024, 3, 2), "x"))
        today = dt.date.today().isoformat()
        self.assertEqual(run("edit", "1", "--date", today)[0], 0)
        self.assertEqual(Store(self.path).get(1).date.isoformat(), today)


_ = (dt, json, Store, call)
