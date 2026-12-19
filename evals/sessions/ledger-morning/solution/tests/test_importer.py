import datetime as dt
import unittest

from ledger.importer import CsvError, read_csv


class Importer(unittest.TestCase):
    def test_reads_rows(self):
        rows = read_csv("date,amount,category,note\n2024-03-02,18.75,Food,lunch\n2024-03-03,3,transport,\n")
        self.assertEqual(rows, [(dt.date(2024, 3, 2), 1875, "food", "lunch", []),
                                (dt.date(2024, 3, 3), 300, "transport", "", [])])

    def test_errors_name_the_line(self):
        with self.assertRaisesRegex(CsvError, "line 3"):
            read_csv("date,amount,category\n2024-03-02,1,food\n2024-03-02,x,food\n")
        with self.assertRaisesRegex(CsvError, "amount"):
            read_csv("date,category\n")
