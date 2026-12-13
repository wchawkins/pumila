import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from pagekit.cli import main

SITE = Path(__file__).resolve().parent.parent / "site"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.site = Path(self.tmp.name) / "site"
        shutil.copytree(SITE, self.site, ignore=shutil.ignore_patterns("public"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_and_check(self):
        code, out, _ = run("build", "--site", str(self.site))
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^Built \d+ posts and 1 page into ")
        self.assertTrue((self.site / "public" / "index.html").is_file())
        self.assertEqual(run("check", "--site", str(self.site))[1], "No broken links.\n")

    def test_list(self):
        lines = run("list", "--site", str(self.site))[1].splitlines()
        self.assertEqual(lines[-1], "2024-01-08  Hello from the workshop  [meta]")

    def test_new_post(self):
        code, out, _ = run("new", 'Say "hi"', "--tags", "a, b", "--site", str(self.site))
        self.assertEqual(code, 0)
        path = self.site / "content" / "posts" / "say-hi.md"
        self.assertTrue(path.is_file())
        self.assertIn('title: "Say \\"hi\\""', path.read_text())
        self.assertEqual(run("new", 'Say "hi"', "--site", str(self.site))[0], 1)
        self.assertIn('Say "hi"', run("list", "--site", str(self.site))[1])

    def test_errors_are_short(self):
        code, _, err = run("build", "--site", str(self.site / "nope"))
        self.assertEqual((code, err.startswith("pagekit: no site.toml")), (1, True))
