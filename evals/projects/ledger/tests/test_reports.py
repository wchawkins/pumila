import datetime as dt
import unittest

from ledger.models import Expense
from ledger.reports import format_summary, monthly_summary

EXPENSES = [
    Expense(1, dt.date(2024, 3, 3), 1200, "food"),
    Expense(2, dt.date(2024, 3, 15), 4000, "fun", "concert"),
    Expense(3, dt.date(2024, 3, 20), 850, "food"),
    Expense(4, dt.date(2024, 4, 2), 999, "food"),
]


class Reports(unittest.TestCase):
    def test_summary(self):
        s = monthly_summary(EXPENSES, "2024-03")
        self.assertEqual(s["total"], 6050)
        self.assertEqual(s["count"], 3)
        self.assertEqual(list(s["by_category"].items()), [("fun", 4000), ("food", 2050)])

    def test_format(self):
        text = format_summary(monthly_summary(EXPENSES, "2024-04"))
        self.assertEqual(text, "2024-04: $9.99 in 1 expense\n  food: $9.99")
