import datetime as dt
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pagekit.config import SiteConfig
from pagekit.content import Page
from pagekit.feeds import atom_feed
from pagekit.sitemap import sitemap

ATOM = "{http://www.w3.org/2005/Atom}"


def post(n):
    return Page(source=f"posts/p{n}.md", kind="post", title=f"Post {n} & more", slug=f"p{n}", url=f"/posts/p{n}/",
                body="", summary="Sum", date=dt.datetime(2024, 1, n))


class Feeds(unittest.TestCase):
    def test_atom(self):
        config = SiteConfig(root=Path("."), title="T", base_url="https://x.test")
        config.build.feed_items = 2
        feed = ET.fromstring(atom_feed(config, [post(3), post(2), post(1)]))
        entries = feed.findall(f"{ATOM}entry")
        self.assertEqual([e.find(f"{ATOM}title").text for e in entries], ["Post 3 & more", "Post 2 & more"])
        self.assertEqual(entries[0].find(f"{ATOM}id").text, "https://x.test/posts/p3/")
        self.assertEqual(feed.find(f"{ATOM}updated").text, "2024-01-03T00:00:00Z")

    def test_sitemap(self):
        config = SiteConfig(root=Path("."), base_url="https://x.test")
        root = ET.fromstring(sitemap(config, ["/b/", "/", "/b/"]))
        locs = [e.text for e in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertEqual(locs, ["https://x.test/", "https://x.test/b/"])
