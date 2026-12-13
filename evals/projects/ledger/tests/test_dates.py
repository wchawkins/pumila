import datetime as dt
import unittest

from ledger.dates import month_of, parse_date, parse_month


class Dates(unittest.TestCase):
    def test_parse_date(self):
        self.assertEqual(parse_date(" 2024-03-02 "), dt.date(2024, 3, 2))
        with self.assertRaises(ValueError):
            parse_date("2/3/2024")

    def test_months(self):
        self.assertEqual(parse_month("2024-03"), (2024, 3))
        self.assertEqual(month_of(dt.date(2024, 3, 9)), "2024-03")
        for bad in ("2024-3", "2024-13", "March"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_month(bad)
