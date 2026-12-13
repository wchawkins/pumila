import tempfile
import unittest
from pathlib import Path

from pagekit.config import load_config
from pagekit.errors import ConfigError


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        (self.root / "site.toml").write_text(text)

    def test_defaults_and_values(self):
        self.write('[site]\ntitle = "T"\nbase_url = "https://x.test/"\n[build]\nfeed_items = 3\n')
        config = load_config(self.root)
        self.assertEqual((config.title, config.base_url, config.posts_per_page), ("T", "https://x.test", 5))
        self.assertEqual((config.build.feed_items, config.build.output), (3, "public"))
        self.assertEqual(config.path("content"), self.root / "content")

    def test_unknown_and_mistyped_settings(self):
        self.write("[build]\nfeed_itemz = 3\n")
        with self.assertRaisesRegex(ConfigError, "unknown setting build.feed_itemz"):
            load_config(self.root)
        self.write('[site]\nposts_per_page = "four"\n')
        with self.assertRaisesRegex(ConfigError, "should be a int"):
            load_config(self.root)

    def test_missing_file(self):
        with self.assertRaisesRegex(ConfigError, "no site.toml"):
            load_config(self.root / "nowhere")
