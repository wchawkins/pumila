import tempfile
import unittest
from pathlib import Path

from pagekit.links import check_links


class Links(unittest.TestCase):
    def test_finds_broken_internal_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "about").mkdir()
            (out / "about" / "index.html").write_text("")
            (out / "style.css").write_text("")
            (out / "index.html").write_text('<a href="/about/">a</a><a href="/about/#me">b</a>'
                                            '<link href="/style.css"><a href="/missing/">c</a>'
                                            '<a href="https://example.com/">d</a><img src="/cat.png">')
            self.assertEqual([(b.page, b.target) for b in check_links(out)],
                             [("index.html", "/missing/"), ("index.html", "/cat.png")])
