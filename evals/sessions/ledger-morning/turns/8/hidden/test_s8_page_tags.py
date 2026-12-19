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


class PageTags(StoreCase):
    def test_the_page_shows_tags(self):
        self.store.add(dt.date.today(), 100, "food", "x", tags=["b", "a"])
        self.store.add(dt.date.today(), 200, "fun", "untagged")
        _, _, body = call(make_app(self.store), "GET", "/")
        self.assertIn(b"[a, b]", body)
        self.assertNotIn(b"[]", body)


_ = (dt, json, Store, call)
