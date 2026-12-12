import unittest

from leap import is_leap_year


class TestLeap(unittest.TestCase):
    def test_ordinary(self):
        self.assertTrue(is_leap_year(2024))
        self.assertFalse(is_leap_year(2023))

    def test_century(self):
        self.assertFalse(is_leap_year(1900))

    def test_400(self):
        self.assertTrue(is_leap_year(2000))
