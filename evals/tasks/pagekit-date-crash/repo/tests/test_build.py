"""Integration test: build the example site in site/ and check what comes out."""
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pagekit import plugins
from pagekit.build import Site
from pagekit.links import check_links

SITE = Path(__file__).resolve().parent.parent / "site"
POSTS = 7
NEWEST = ("Python: tips I keep forgetting", "May 2, 2024")


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


class BuildSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.site = Site(SITE, cls.out)
        cls.report = cls.site.build()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, rel):
        return (self.out / rel).read_text(encoding="utf-8")

    def test_counts(self):
        self.assertEqual(self.report.posts, POSTS)
        self.assertEqual(self.report.pages, POSTS + 1)

    def test_index_lists_newest_first(self):
        index = text(self.read("index.html"))
        title, date = NEWEST
        self.assertTrue(index.split("About Feed ", 1)[1].startswith(f"{date} {title}"), index[:200])
        dates = [p.date for p in self.site.posts]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertIn("Page 1 of 2", index)

    def test_post_page(self):
        page = self.read("posts/static-site-part-2/index.html")
        self.assertIn("<title>Building a static site, part 2: templates · Notes from the workshop</title>", page)
        self.assertIn("February 17, 2024", text(page))
        self.assertIn('<a href="/tags/python/">python</a>', page)
        self.assertIn('<h2 id="escaping">Escaping</h2>', page)
        self.assertIn('href="/posts/static-site-part-1/">← Building a static site, part 1', page)

    def test_tags_feed_and_sitemap(self):
        tagged = text(self.read("tags/web/index.html"))
        self.assertIn("Posts tagged “web”", tagged)
        self.assertEqual(tagged.count("Building a static site"), 3)
        feed = ET.fromstring(self.read("feed.xml"))
        self.assertEqual(len(feed.findall("{http://www.w3.org/2005/Atom}entry")), POSTS)
        self.assertIn("<loc>https://workshop.example.com/about/</loc>", self.read("sitemap.xml"))

    def test_no_broken_links(self):
        self.assertEqual(check_links(self.out), [])

    def test_static_files(self):
        self.assertTrue((self.out / "style.css").is_file())


class Hooks(unittest.TestCase):
    def tearDown(self):
        plugins.clear()

    def test_page_rendered_hook(self):
        plugins.hook("page_rendered")(lambda page, html: html.replace("</body>", "<!-- hooked --></body>"))
        with tempfile.TemporaryDirectory() as tmp:
            Site(SITE, tmp).build()
            self.assertIn("<!-- hooked -->", (Path(tmp) / "about" / "index.html").read_text())
