import contextlib
import html
import io
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from pagekit.build import Site
from pagekit.cli import main
from pagekit.links import check_links

SITE = Path("site")
NAME = "Building a static site"
PARTS = ["posts/static-site-part-1.md", "posts/static-site-part-2.md", "posts/static-site-part-3.md"]
TITLES = ["Building a static site, part 1: why bother", "Building a static site, part 2: templates",
          "Building a static site, part 3: feeds and sitemaps"]


def text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


class Series(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "out"
        cls.site = Site(SITE, cls.out)
        cls.site.build()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, rel):
        return (self.out / rel).read_text(encoding="utf-8")

    def test_page_attributes(self):
        by_source = {p.source: p for p in self.site.posts}
        parts = [by_source[s] for s in PARTS]
        for n, post in enumerate(parts, start=1):
            self.assertEqual((post.series, post.series_part, post.series_total), (NAME, n, 3))
        def source(post):
            return post.source if post is not None else None
        self.assertEqual([(source(p.series_prev), source(p.series_next)) for p in parts],
                         [(None, PARTS[1]), (PARTS[0], PARTS[2]), (PARTS[1], None)])
        other = by_source["posts/hello-workshop.md"]
        self.assertEqual(other.series, "")
        self.assertIsNone(other.series_prev)

    def test_post_pages(self):
        first, middle, last = (text(self.read(f"posts/static-site-part-{n}/index.html")) for n in (1, 2, 3))
        self.assertIn(f"Part 2 of 3 in {NAME}", middle)
        self.assertIn(f"← Previous: {TITLES[0]}", middle)
        self.assertIn(f"Next: {TITLES[2]} →", middle)
        self.assertIn(f"Part 1 of 3 in {NAME}", first)
        self.assertNotIn("Previous:", first)
        self.assertIn(f"Next: {TITLES[1]} →", first)
        self.assertIn(f"Part 3 of 3 in {NAME}", last)
        self.assertNotIn("Next:", last)
        self.assertIn('href="/series/building-a-static-site/"', self.read("posts/static-site-part-2/index.html"))
        self.assertNotIn("Part 1 of", text(self.read("posts/hello-workshop/index.html")))

    def test_series_page(self):
        page = self.read("series/building-a-static-site/index.html")
        self.assertRegex(page, r"<h1[^>]*>\s*" + re.escape(NAME) + r"\s*</h1>")
        links = re.findall(r'href="(/posts/static-site-part-\d/)"', page)
        self.assertEqual(list(dict.fromkeys(links)), [f"/posts/static-site-part-{n}/" for n in (1, 2, 3)])

    def test_sitemap_and_links(self):
        self.assertIn("<loc>https://workshop.example.com/series/building-a-static-site/</loc>", self.read("sitemap.xml"))
        self.assertEqual(check_links(self.out), [])

    def test_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "site"
            shutil.copytree(SITE, copy, ignore=shutil.ignore_patterns("public"))
            (copy / "content" / "posts" / "zz.md").write_text("---\ntitle: Z\ndate: 2024-06-01\nseries: Another one\n---\nHi\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["series", "--site", str(copy)])
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertIn(lines[0], ("Another one (1 post)", "Another one (1 posts)"))
        self.assertEqual(lines[1:], [f"{NAME} (3 posts)"])


if __name__ == "__main__":
    unittest.main()
