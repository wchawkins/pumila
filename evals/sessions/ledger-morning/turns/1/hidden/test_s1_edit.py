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


class Edit(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.add(dt.date(2024, 3, 2), 1875, "food", "lunch")
        self.store.add(dt.date(2024, 3, 5), 300, "transport")

    def test_update_changes_only_what_is_given(self):
        e = self.store.update(1, amount=2000)
        self.assertEqual((e.id, e.date, e.amount, e.category, e.note), (1, dt.date(2024, 3, 2), 2000, "food", "lunch"))
        self.assertEqual(Store(self.path).get(1).amount, 2000)
        self.store.update(1, note="dinner", category="Fun")
        again = Store(self.path).get(1)
        self.assertEqual((again.note, again.category, again.amount), ("dinner", "fun", 2000))
        self.assertEqual(self.store.get(2).amount, 300)

    def test_update_of_an_unknown_id(self):
        with self.assertRaises(ValueError):
            self.store.update(9, note="x")

    def test_edit_command(self):
        code, out, _ = run("edit", "2", "--amount", "4.50", "--date", "2024-03-06")
        self.assertEqual((code, out), (0, "Updated #2: 2024-03-06 $4.50 transport\n"))
        self.assertEqual((self.store.get(2).amount, self.store.get(2).date), (450, dt.date(2024, 3, 6)))
        self.assertEqual(run("edit", "1", "--note", "brunch")[1], "Updated #1: 2024-03-02 $18.75 food\n")
        self.assertEqual((self.store.get(1).note, self.store.get(1).amount), ("brunch", 1875))

    def test_edit_errors(self):
        code, _, err = run("edit", "9", "--note", "x")
        self.assertEqual(code, 1)
        self.assertIn("ledger: no expense #9", err)
        code, _, err = run("edit", "1", "--amount", "lots")
        self.assertEqual(code, 1)
        self.assertIn("not an amount", err)
        code, _, err = run("edit", "1", "--category", "snacks")
        self.assertEqual(code, 1)
        self.assertIn("unknown category", err)
        self.assertEqual((self.store.get(1).amount, self.store.get(1).category), (1875, "food"))


_ = (dt, json, Store, call)
