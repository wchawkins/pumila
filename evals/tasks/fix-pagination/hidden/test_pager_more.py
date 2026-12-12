import unittest

from pager import paginate


class TestMore(unittest.TestCase):
    def test_middle_page(self):
        self.assertEqual(paginate(list("abcdefg"), 2, 3), ["d", "e", "f"])

    def test_past_the_end(self):
        self.assertEqual(paginate(list(range(5)), 4, 2), [])

    def test_page_zero_rejected(self):
        with self.assertRaises(ValueError):
            paginate([1, 2], 0)
