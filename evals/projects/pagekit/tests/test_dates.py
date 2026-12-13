import datetime as dt
import unittest

from pagekit.dates import format_date, parse_date, rfc3339


class Dates(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_date("2024-02-03"), dt.datetime(2024, 2, 3))
        self.assertEqual(parse_date(dt.date(2024, 2, 3)), dt.datetime(2024, 2, 3))
        with self.assertRaises(ValueError):
            parse_date("3 Feb 2024")

    def test_format(self):
        when = dt.datetime(2024, 2, 3, 9, 30)
        self.assertEqual(format_date(when, "{month_name} {day}, {year}"), "February 3, 2024")
        self.assertEqual(format_date(when, "{iso}"), "2024-02-03")
        self.assertEqual(format_date(None, "{year}"), "")
        self.assertEqual(rfc3339(when), "2024-02-03T09:30:00Z")
