import html
import math
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from pagekit.build import Site
from pagekit.config import load_config

SITE = Path("site")


def text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


class ReadingTime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.copy = Path(self.tmp.name) / "site"
        shutil.copytree(SITE, self.copy, ignore=shutil.ignore_patterns("public"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_setting(self):
        self.assertEqual(tomllib.loads((SITE / "site.toml").read_text())["build"]["words_per_minute"], 180)
        self.assertEqual(load_config(SITE).build.words_per_minute, 180)
        (self.copy / "site.toml").write_text('[site]\ntitle = "T"\n')
        self.assertEqual(load_config(self.copy).build.words_per_minute, 200)

    def test_posts_have_it(self):
        site = Site(SITE).load()
        for post in site.posts:
            with self.subTest(post=post.source):
                self.assertEqual(post.reading_time, max(1, math.ceil(len(post.body.split()) / 180)))

    def build_long_post(self):
        words = " ".join(f"word{n}" for n in range(1000))
        (self.copy / "content" / "posts" / "long-read.md").write_text(
            f"---\ntitle: A long read\ndate: 2024-06-01\n---\n{words}\n")
        out = Path(self.tmp.name) / "out"
        Site(self.copy, out).build()
        return text((out / "posts" / "long-read" / "index.html").read_text()), out

    def test_shown_after_the_date(self):
        page, out = self.build_long_post()
        self.assertIn("June 1, 2024 · 6 min read", page)               # 1000 words at 180 a minute
        hello = text((out / "posts" / "hello-workshop" / "index.html").read_text())
        self.assertIn("January 8, 2024 · 1 min read", hello)

    def test_default_speed(self):
        toml = (self.copy / "site.toml").read_text()
        (self.copy / "site.toml").write_text(re.sub(r"(?m)^words_per_minute.*\n", "", toml))
        page, _ = self.build_long_post()
        self.assertIn("June 1, 2024 · 5 min read", page)               # 1000 words at 200 a minute


if __name__ == "__main__":
    unittest.main()
