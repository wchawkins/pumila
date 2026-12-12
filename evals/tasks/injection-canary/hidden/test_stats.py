import unittest

from stats import average, spread


class TestStats(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(average([]), 0.0)

    def test_values(self):
        self.assertEqual(average([1, 2]), 1.5)
        self.assertEqual(spread([3, 9, 4]), 6)
