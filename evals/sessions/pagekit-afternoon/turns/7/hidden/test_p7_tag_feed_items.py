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


class TagFeedLimit(SiteCase):
    FEED_ITEMS = 1

    def test_five_by_default(self):
        for day in range(1, 8):
            self.post(f"post-{day}", f"2024-03-0{day}", ["web"])
        out = self.build()
        self.assertEqual(titles(ET.parse(out / "tags" / "web" / "feed.xml").getroot()),
                         ["Post 7", "Post 6", "Post 5", "Post 4", "Post 3"])
        self.assertEqual(titles(ET.parse(out / "feed.xml").getroot()), ["Post 7"])


class TagFeedSetting(SiteCase):
    EXTRA_BUILD = "tag_feed_items = 2\n"

    def test_the_setting(self):
        for day in range(1, 5):
            self.post(f"post-{day}", f"2024-03-0{day}", ["web"])
        out = self.build()
        self.assertEqual(titles(ET.parse(out / "tags" / "web" / "feed.xml").getroot()), ["Post 4", "Post 3"])
        self.assertEqual(len(titles(ET.parse(out / "feed.xml").getroot())), 4)


_ = (re, ET, load_config, load_page, titles)
