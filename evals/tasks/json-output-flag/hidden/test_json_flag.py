import json
import subprocess
import sys
import unittest
from pathlib import Path


def todo(*args):
    return subprocess.run([sys.executable, "-m", "todo", *args], capture_output=True, text=True, timeout=30)


class TestJsonFlag(unittest.TestCase):
    def test_json(self):
        p = todo("list", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [
            {"title": "write report", "done": True},
            {"title": "email Sam", "done": False},
            {"title": "book flights", "done": False},
        ])

    def test_text_unchanged(self):
        self.assertEqual(todo("list").stdout, "[x] write report\n[ ] email Sam\n[ ] book flights\n")

    def test_formatting_in_format_py(self):
        self.assertIn("json", Path("todo/format.py").read_text())
