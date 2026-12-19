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


class Drafts(SiteCase):
    def setUp(self):
        super().setUp()
        self.post("published", "2024-03-01", ["web"])
        self.post("secret", "2024-03-05", ["web", "plans"], "draft: true\n")

    def test_drafts_are_left_out(self):
        out = self.build()
        self.assertTrue((out / "posts" / "published" / "index.html").is_file())
        self.assertFalse((out / "posts" / "secret").exists())
        self.assertFalse((out / "tags" / "plans").exists())
        for rel in ("index.html", "tags/web/index.html", "feed.xml", "sitemap.xml"):
            self.assertNotIn("ecret", (out / rel).read_text(), rel)

    def test_build_with_drafts(self):
        out = self.build("--drafts")
        self.assertTrue((out / "posts" / "secret" / "index.html").is_file())
        self.assertIn("Secret", (out / "index.html").read_text())

    def test_list_marks_drafts(self):
        lines = self.cli("list")[1].splitlines()
        self.assertEqual(lines, ["2024-03-05  Secret (draft)  [web, plans]", "2024-03-01  Published  [web]"])

    def test_the_draft_attribute(self):
        config = load_config(self.site)
        self.assertIs(load_page(self.site / "content" / "posts" / "secret.md", config).draft, True)
        self.assertIs(load_page(self.site / "content" / "posts" / "published.md", config).draft, False)


_ = (re, ET, load_config, load_page, titles)
