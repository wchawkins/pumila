import datetime as dt
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pagekit.build import Site
from pagekit.dates import parse_date

ATOM = "{http://www.w3.org/2005/Atom}"


class TimedDates(unittest.TestCase):
    def test_parse_date_keeps_the_time(self):
        self.assertEqual(parse_date("2024-05-02 14:30"), dt.datetime(2024, 5, 2, 14, 30))
        self.assertEqual(parse_date("2024-05-02T09:05"), dt.datetime(2024, 5, 2, 9, 5))
        self.assertEqual(parse_date("2024-05-02"), dt.datetime(2024, 5, 2))
        for value in ("2024-05-02 14:30", "2024-05-02T09:05", "2024-05-02", dt.date(2024, 5, 2)):
            self.assertIsInstance(parse_date(value), dt.datetime)

    def test_site_builds_with_the_post_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Site(Path("site"), tmp)
            site.build()
            self.assertEqual(site.posts[0].source, "posts/python-tips.md")
            self.assertEqual(site.posts[0].date, dt.datetime(2024, 5, 2, 14, 30))
            feed = ET.fromstring((Path(tmp) / "feed.xml").read_text())
            self.assertEqual(feed.find(f"{ATOM}updated").text, "2024-05-02T14:30:00Z")

    def test_same_day_posts_sort_by_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "site.toml").write_text("[site]\n")
            (root / "content" / "posts").mkdir(parents=True)
            for name, when in (("morning", "2024-05-02 08:00"), ("evening", "2024-05-02 21:15"),
                               ("day-before", "2024-05-01")):
                (root / "content" / "posts" / f"{name}.md").write_text(f"---\ndate: {when}\n---\nHi\n")
            site = Site(root).load()
            self.assertEqual([p.slug for p in site.posts], ["evening", "morning", "day-before"])


if __name__ == "__main__":
    unittest.main()
