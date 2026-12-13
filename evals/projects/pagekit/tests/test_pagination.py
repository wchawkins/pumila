import unittest

from pagekit.pagination import paginate


class Pagination(unittest.TestCase):
    def test_pages(self):
        pages = paginate(list(range(5)), 2)
        self.assertEqual([p.items for p in pages], [[0, 1], [2, 3], [4]])
        self.assertEqual([p.url for p in pages], ["/", "/page/2/", "/page/3/"])
        self.assertEqual((pages[0].prev_url, pages[0].next_url), ("", "/page/2/"))
        self.assertEqual((pages[2].prev_url, pages[2].next_url, pages[2].total), ("/page/2/", "", 3))

    def test_empty(self):
        self.assertEqual([(p.items, p.url) for p in paginate([], 3)], [([], "/")])
