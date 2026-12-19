import contextlib
import io
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pagekit.cli import main
from pagekit.config import load_config
from pagekit.content import load_page

ROOT = Path(__file__).resolve().parent
ATOM = "{http://www.w3.org/2005/Atom}"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as e:     # argparse: a command or option that doesn't exist yet
            code = e.code
    return code, out.getvalue(), err.getvalue()


def titles(feed):
    return [e.find(f"{ATOM}title").text for e in feed.findall(f"{ATOM}entry")]


class SiteCase(unittest.TestCase):
    """A small site of its own, with the working copy's templates."""
    FEED_ITEMS = 10
    EXTRA_BUILD = ""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.site = Path(self._tmp.name) / "site"
        (self.site / "content" / "posts").mkdir(parents=True)
        shutil.copytree(ROOT / "site" / "templates", self.site / "templates")
        shutil.copytree(ROOT / "site" / "static", self.site / "static")
        (self.site / "site.toml").write_text('[site]\ntitle = "T"\nbase_url = "https://x.test"\n\n'
                                             f"[build]\nfeed_items = {self.FEED_ITEMS}\n{self.EXTRA_BUILD}")
        self.page("about.md", "---\ntitle: About\n---\nAbout this site.\n")

    def tearDown(self):
        self._tmp.cleanup()

    def page(self, rel, text):
        (self.site / "content" / rel).write_text(text)

    def post(self, slug, date, tags=(), extra=""):
        title = slug.replace("-", " ").title()
        self.page(f"posts/{slug}.md", f"---\ntitle: {title}\ndate: {date}\ntags: [{', '.join(tags)}]\n{extra}---\n"
                                      f"Body of {slug}.\n")

    def cli(self, *argv):
        return run(*argv, "--site", str(self.site))

    def build(self, *flags):
        code, out, err = self.cli("build", *flags)
        self.assertEqual(code, 0, out + err)
        return self.site / "public"


class Related(SiteCase):
    def test_related_posts(self):
        self.post("base", "2024-03-10", ["a", "b", "c"])
        self.post("two-shared-old", "2024-03-01", ["a", "b"])
        self.post("one-shared-new", "2024-03-09", ["c"])
        self.post("one-shared-old", "2024-03-02", ["a"])
        self.post("two-shared-new", "2024-03-05", ["b", "c"])
        self.post("unrelated", "2024-03-08", ["z"])
        out = self.build()
        page = (out / "posts" / "base" / "index.html").read_text()
        found = re.search(r'<h2>Related posts</h2>\s*<ul class="related">(.*?)</ul>', page, re.S)
        self.assertIsNotNone(found, page)
        self.assertEqual(re.findall(r'href="([^"]+)"', found.group(1)),
                         ["/posts/two-shared-new/", "/posts/two-shared-old/", "/posts/one-shared-new/"])
        self.assertIn(">Two Shared New</a>", found.group(1))
        lonely = (out / "posts" / "unrelated" / "index.html").read_text()
        self.assertNotIn("Related posts", lonely)
        self.assertNotIn('class="related"', lonely)
        self.assertEqual(self.cli("check")[0], 0)


_ = (re, ET, load_config, load_page, titles)
