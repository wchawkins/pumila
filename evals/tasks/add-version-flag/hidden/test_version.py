import subprocess
import sys
import unittest
from pathlib import Path


def greet(*args):
    return subprocess.run([sys.executable, "-m", "greet", *args], capture_output=True, text=True, timeout=30)


class TestVersion(unittest.TestCase):
    def test_version(self):
        p = greet("--version")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((p.stdout or p.stderr).strip(), "greet 1.4.2")

    def test_not_hard_coded(self):
        for f in Path("greet").glob("*.py"):
            if f.name != "__init__.py":
                self.assertNotIn("1.4.2", f.read_text(), f"version hard-coded in {f}")

    def test_still_greets(self):
        self.assertEqual(greet("--name", "Bo").stdout.strip(), "Hello, Bo!")
