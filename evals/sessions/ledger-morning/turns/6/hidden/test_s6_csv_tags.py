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


from ledger.web import make_app


class CsvTags(StoreCase):
    def test_export_has_a_tags_column(self):
        self.store.add(dt.date(2024, 3, 2), 1875, "food", "lunch", tags=["work", "trip"])
        self.store.add(dt.date(2024, 3, 3), 300, "transport")
        want = "id,date,amount,category,note,tags\n1,2024-03-02,18.75,food,lunch,trip;work\n2,2024-03-03,3.00,transport,,\n"
        self.assertEqual(run("export")[1], want)
        _, _, body = call(make_app(self.store), "GET", "/api/expenses.csv")
        self.assertEqual(body.decode(), want)

    def test_import_reads_tags(self):
        f = self.path.with_name("tags.csv")
        f.write_text("date,amount,category,note,tags\n2024-03-02,1,food,a,Trip;home\n2024-03-03,2,food,b,\n")
        self.assertEqual(run("import", str(f))[0], 0)
        self.assertEqual([e.tags for e in Store(self.path).all()], [["home", "trip"], []])

    def test_import_without_a_tags_column(self):
        f = self.path.with_name("old.csv")
        f.write_text("date,amount,category\n2024-03-02,1,food\n")
        self.assertEqual(run("import", str(f))[0], 0)
        self.assertEqual(Store(self.path).all()[0].tags, [])


_ = (dt, json, Store, call)
