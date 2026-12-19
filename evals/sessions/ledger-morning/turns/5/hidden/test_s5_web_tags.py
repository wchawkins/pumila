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


class WebTags(StoreCase):
    def setUp(self):
        super().setUp()
        self.app = make_app(self.store)
        self.store.add(dt.date(2024, 3, 2), 100, "food", tags=["trip"])
        self.store.add(dt.date(2024, 4, 1), 200, "fun")
        self.store.add(dt.date(2024, 4, 2), 300, "fun", tags=["trip", "x"])

    def test_post_with_tags(self):
        status, _, body = call(self.app, "POST", "/api/expenses",
                               {"date": "2024-04-05", "amount": 450, "category": "fun", "tags": ["Trip", "trip", "Beach"]})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["tags"], ["beach", "trip"])
        self.assertEqual(Store(self.path).get(4).tags, ["beach", "trip"])
        status, _, body = call(self.app, "POST", "/api/expenses", {"date": "2024-04-06", "amount": 1, "category": "fun"})
        self.assertEqual((status, json.loads(body)["tags"]), (201, []))

    def test_bad_tags(self):
        for tags in ("trip", [1], {"a": 1}):
            status, _, body = call(self.app, "POST", "/api/expenses",
                                   {"date": "2024-04-05", "amount": 450, "category": "fun", "tags": tags})
            self.assertEqual(status, 400, tags)
            self.assertIn("error", json.loads(body))
        self.assertEqual(len(Store(self.path).all()), 3)

    def test_filter_by_tag(self):
        _, _, body = call(self.app, "GET", "/api/expenses")
        self.assertEqual([e["tags"] for e in json.loads(body)], [["trip"], [], ["trip", "x"]])
        _, _, body = call(self.app, "GET", "/api/expenses", query="tag=trip")
        self.assertEqual([e["id"] for e in json.loads(body)], [1, 3])
        _, _, body = call(self.app, "GET", "/api/expenses", query="tag=trip&month=2024-04")
        self.assertEqual([e["id"] for e in json.loads(body)], [3])


_ = (dt, json, Store, call)
