import datetime as dt
import json

from ledger.store import Store
from tests.helpers import StoreCase


class StoreTests(StoreCase):
    def test_add_and_reload(self):
        a = self.store.add(dt.date(2024, 3, 2), 1875, "Food", " lunch ")
        b = self.store.add(dt.date(2024, 2, 28), 300, "transport")
        self.assertEqual((a.id, b.id), (1, 2))
        self.assertEqual((a.category, a.note), ("food", "lunch"))
        again = Store(self.path).all()
        self.assertEqual([e.id for e in again], [2, 1])          # oldest first
        self.assertEqual(json.loads(self.path.read_text())["next_id"], 3)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            self.store.add(dt.date(2024, 3, 2), 100, "snacks")
        with self.assertRaises(ValueError):
            self.store.add(dt.date(2024, 3, 2), 0, "food")
        self.assertFalse(self.path.exists())

    def test_get_and_month(self):
        self.store.add(dt.date(2024, 3, 10), 500, "fun")
        self.store.add(dt.date(2024, 4, 10), 700, "fun")
        self.assertEqual(self.store.get(2).amount, 700)
        self.assertIsNone(self.store.get(9))
        self.assertEqual([e.amount for e in self.store.in_month("2024-03")], [500])
