import datetime as dt
import json

from ledger.web import make_app
from tests.helpers import StoreCase, call


class Web(StoreCase):
    def setUp(self):
        super().setUp()
        self.app = make_app(self.store)
        self.store.add(dt.date(2024, 3, 2), 1875, "food", "lunch")
        self.store.add(dt.date(2024, 4, 1), 300, "transport")

    def test_list(self):
        status, headers, body = call(self.app, "GET", "/api/expenses")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual([e["id"] for e in json.loads(body)], [1, 2])
        _, _, body = call(self.app, "GET", "/api/expenses", query="month=2024-04")
        self.assertEqual([e["id"] for e in json.loads(body)], [2])

    def test_add(self):
        status, _, body = call(self.app, "POST", "/api/expenses",
                               {"date": "2024-03-05", "amount": 450, "category": "fun"})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["id"], 3)
        self.assertEqual(len(self.store.all()), 3)

    def test_bad_requests(self):
        status, _, body = call(self.app, "POST", "/api/expenses", {"date": "soon", "amount": 1, "category": "fun"})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        self.assertEqual(call(self.app, "GET", "/api/report")[0], 400)
        self.assertEqual(call(self.app, "GET", "/nope")[0], 404)
        self.assertEqual(call(self.app, "PUT", "/api/expenses")[0], 405)

    def test_report_and_csv(self):
        _, _, body = call(self.app, "GET", "/api/report", query="month=2024-03")
        self.assertEqual(json.loads(body)["total"], 1875)
        status, headers, body = call(self.app, "GET", "/api/expenses.csv")
        self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(body.decode().splitlines()[1], "1,2024-03-02,18.75,food,lunch")

    def test_delete(self):
        status, _, body = call(self.app, "DELETE", "/api/expenses/1")
        self.assertEqual((status, body), (204, b""))
        self.assertEqual([e.id for e in self.store.all()], [2])
        status, _, body = call(self.app, "DELETE", "/api/expenses/1")
        self.assertEqual((status, json.loads(body)), (404, {"error": "no expense with id 1"}))

    def test_page(self):
        status, headers, body = call(self.app, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Expenses for", body)
