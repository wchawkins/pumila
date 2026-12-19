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


class Tags(StoreCase):
    def test_add_with_tags_and_list_them(self):
        code, _, _ = run("add", "2024-03-02", "18.75", "food", "lunch", "--tag", "Work", "--tag", "trip", "--tag", "work")
        self.assertEqual(code, 0)
        run("add", "2024-03-03", "3", "transport")
        self.assertEqual(Store(self.path).get(1).tags, ["trip", "work"])
        self.assertEqual(Store(self.path).get(2).tags, [])
        self.assertEqual(json.loads(self.path.read_text())["expenses"][0]["tags"], ["trip", "work"])
        lines = run("list")[1].splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("lunch", lines[0])
        self.assertTrue(lines[0].rstrip().endswith("[trip, work]"), lines[0])
        self.assertNotIn("[", lines[1])

    def test_list_by_tag(self):
        run("add", "2024-03-02", "1", "food", "a", "--tag", "trip")
        run("add", "2024-03-03", "2", "food", "b")
        run("add", "2024-04-01", "3", "fun", "c", "--tag", "trip")
        out = run("list", "--tag", "trip")[1]
        self.assertEqual([x.split()[0] for x in out.splitlines()], ["#1", "#3"])
        out = run("list", "--tag", "trip", "--month", "2024-04")[1]
        self.assertEqual([x.split()[0] for x in out.splitlines()], ["#3"])
        self.assertEqual(run("list", "--tag", "nope")[1], "No expenses.\n")

    def test_files_from_before_tags_still_load(self):
        self.path.write_text(json.dumps({"next_id": 2, "expenses": [
            {"id": 1, "date": "2024-03-02", "amount": 100, "category": "food", "note": ""}]}))
        self.assertEqual(Store(self.path).all()[0].tags, [])
        self.assertEqual(run("list")[0], 0)

    def test_store_add_takes_tags(self):
        e = self.store.add(dt.date(2024, 3, 2), 100, "food", tags=["B", "a", "b"])
        self.assertEqual(e.tags, ["a", "b"])
        self.assertEqual(Store(self.path).get(1).tags, ["a", "b"])


_ = (dt, json, Store, call)
