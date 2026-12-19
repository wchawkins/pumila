import contextlib
import io

from ledger.cli import main
from tests.helpers import StoreCase


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(StoreCase):
    def test_add_list_report(self):
        self.assertEqual(run("add", "2024-03-02", "18.75", "food", "lunch")[1], "Added #1: 2024-03-02 $18.75 food\n")
        run("add", "2024-03-09", "40", "fun")
        code, out, _ = run("list", "--month", "2024-03")
        self.assertEqual(code, 0)
        self.assertIn("lunch", out)
        self.assertEqual(run("report", "2024-03")[1], "2024-03: $58.75 in 2 expenses\n  fun: $40.00\n  food: $18.75\n")

    def test_errors(self):
        code, _, err = run("add", "2024-03-02", "lots", "food")
        self.assertEqual(code, 1)
        self.assertIn("not an amount", err)
        self.assertEqual(run("report", "March")[0], 1)

    def test_import_and_export(self):
        csv_file = self.path.with_name("bank.csv")
        csv_file.write_text("date,amount,category,note\n2024-03-02,18.75,food,lunch\n2024-04-01,3,transport,\n")
        self.assertEqual(run("import", str(csv_file))[1], "Imported 2 expenses (2024-03, 2024-04)\n")
        _, out, _ = run("export", "--month", "2024-04")
        self.assertEqual(out, "id,date,amount,category,note,tags\n2,2024-04-01,3.00,transport,,\n")
