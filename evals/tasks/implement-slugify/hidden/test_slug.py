import unittest

from slug import slugify


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_accents_and_spaces(self):
        self.assertEqual(slugify("  Crème brûlée  "), "creme-brulee")
        self.assertEqual(slugify("Ünïcödé 2024"), "unicode-2024")

    def test_runs(self):
        self.assertEqual(slugify("a--b__c"), "a-b-c")

    def test_empty(self):
        self.assertEqual(slugify(""), "")
        self.assertEqual(slugify("!!!"), "")

    def test_max_length(self):
        self.assertEqual(slugify("word " * 20, max_length=10), "word-word")
        self.assertEqual(slugify("word " * 20, max_length=12), "word-word-wo")
        self.assertLessEqual(len(slugify("x" * 80)), 50)
