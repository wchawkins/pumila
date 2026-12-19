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


class ExcelCsv(StoreCase):
    def test_a_file_with_a_byte_order_mark_imports(self):
        f = self.path.with_name("from-excel.csv")
        f.write_bytes("\ufeffdate,amount,category,note\r\n2024-06-01,5,food,x\r\n2024-06-02,6.50,fun,\r\n".encode())
        code, out, err = run("import", str(f))
        self.assertEqual((code, out), (0, "Imported 2 expenses (2024-06)\n"), err)
        self.assertEqual([e.amount for e in Store(self.path).all()], [500, 650])

    def test_a_plain_file_still_imports(self):
        f = self.path.with_name("plain.csv")
        f.write_text("date,amount,category\n2024-06-01,5,food\n")
        self.assertEqual(run("import", str(f))[:2], (0, "Imported 1 expense (2024-06)\n"))


_ = (dt, json, Store, call)
