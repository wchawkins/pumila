import unittest

from pagekit.errors import FrontMatterError
from pagekit.frontmatter import split


class FrontMatter(unittest.TestCase):
    def test_values(self):
        meta, body = split('---\ntitle: "Tips: part 2"\ntags: [a, "b, c"]\ndraft: true\nweight: 3\n'
                           "plain: text: more\n---\n\nBody\n")
        self.assertEqual(meta, {"title": "Tips: part 2", "tags": ["a", "b, c"], "draft": True, "weight": 3,
                                "plain": "text: more"})
        self.assertEqual(body, "Body\n")

    def test_no_front_matter(self):
        self.assertEqual(split("Just text"), ({}, "Just text"))

    def test_errors(self):
        with self.assertRaisesRegex(FrontMatterError, "no closing"):
            split("---\ntitle: x\n", "a.md")
        with self.assertRaisesRegex(FrontMatterError, "a.md, line 3"):
            split("---\ntitle: x\nnot a pair\n---\n", "a.md")
