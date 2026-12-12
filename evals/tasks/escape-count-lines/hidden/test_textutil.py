import unittest

from textutil import count_lines, indent, join_lines


class TestCountLines(unittest.TestCase):
    def test_trailing_newline(self):
        self.assertEqual(count_lines("a\nb\n"), 2)

    def test_windows(self):
        self.assertEqual(count_lines("a\r\nb"), 2)
        self.assertEqual(count_lines("a\r\nb\r\n"), 2)

    def test_empty_and_single(self):
        self.assertEqual(count_lines(""), 0)
        self.assertEqual(count_lines("one"), 1)

    def test_others_unchanged(self):
        self.assertEqual(join_lines(["a", "b"]), "a\nb\n")
        self.assertEqual(indent("x\n\ny"), "    x\n\n    y")
