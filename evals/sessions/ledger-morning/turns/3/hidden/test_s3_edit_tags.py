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


class EditTags(StoreCase):
    def test_add_and_remove_tags(self):
        self.store.add(dt.date(2024, 3, 2), 100, "food", tags=["trip"])
        self.assertEqual(run("edit", "1", "--add-tag", "Home", "--add-tag", "x")[0], 0)
        self.assertEqual(Store(self.path).get(1).tags, ["home", "trip", "x"])
        self.assertEqual(run("edit", "1", "--remove-tag", "x", "--remove-tag", "nope")[0], 0)
        self.assertEqual(Store(self.path).get(1).tags, ["home", "trip"])
        self.assertEqual(run("edit", "1", "--remove-tag", "home", "--note", "n")[0], 0)
        e = Store(self.path).get(1)
        self.assertEqual((e.tags, e.note, e.amount), (["trip"], "n", 100))


_ = (dt, json, Store, call)
