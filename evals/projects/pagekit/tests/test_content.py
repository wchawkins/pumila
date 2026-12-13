import tempfile
import unittest
from pathlib import Path

from pagekit.config import load_config
from pagekit.content import load_content
from pagekit.errors import BuildError, FrontMatterError


class Content(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "site.toml").write_text('[site]\npermalink = "/{year}/{slug}/"\n')
        (self.root / "content" / "posts").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        (self.root / "content" / rel).write_text(text)

    def load(self):
        return {p.source: p for p in load_content(load_config(self.root))}

    def test_posts_and_pages(self):
        self.write("posts/first-post.md", "---\ntitle: First\ndate: 2024-01-02\ntags: [a, b]\n---\nHello *there*.\n")
        self.write("about.md", "About me.\n")
        self.write("_draft.md", "skipped\n")
        pages = self.load()
        post, about = pages["posts/first-post.md"], pages["about.md"]
        self.assertEqual((post.kind, post.slug, post.url, post.tags), ("post", "first-post", "/2024/first-post/",
                                                                       ["a", "b"]))
        self.assertEqual(post.content, "<p>Hello <em>there</em>.</p>")
        self.assertEqual(post.summary, "Hello there.")
        self.assertEqual(post.output, "2024/first-post/index.html")
        self.assertEqual((about.kind, about.title, about.url, about.date), ("page", "About", "/about/", None))
        self.assertNotIn("_draft.md", pages)

    def test_bad_date_names_the_file(self):
        self.write("posts/x.md", "---\ndate: soon\n---\n")
        with self.assertRaisesRegex(FrontMatterError, "posts/x.md: dates look like"):
            self.load()

    def test_duplicate_urls(self):
        self.write("posts/a.md", "---\nslug: same\ndate: 2024-01-01\n---\n")
        self.write("posts/b.md", "---\nslug: same\ndate: 2024-01-05\n---\n")
        with self.assertRaisesRegex(BuildError, "both want the URL /2024/same/"):
            self.load()
