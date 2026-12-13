import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Habits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "data" / "habits.json"
        self.file.parent.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, today="2024-05-03", env=None):
        argv = [sys.executable, "-m", "habits"] + (["--today", today] if today else []) + list(args)
        env = env or dict(os.environ, HABITS_FILE=str(self.file))
        p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=os.getcwd(), timeout=30)
        return p.returncode, p.stdout, p.stderr

    def ok(self, *args, today="2024-05-03"):
        code, out, err = self.run_cli(*args, today=today)
        self.assertEqual(code, 0, f"{args}: {err}")
        return out

    def test_add_and_list(self):
        self.assertEqual(self.ok("list"), "No habits yet.\n")
        self.assertFalse(self.file.exists())                       # created on the first change
        self.assertEqual(self.ok("add", "walk"), "Added walk\n")
        self.assertTrue(self.file.exists())
        self.assertEqual(self.ok("add", "read 20 pages"), "Added read 20 pages\n")
        self.assertEqual(self.ok("list"), "read 20 pages: streak 0\nwalk: streak 0\n")

    def test_duplicate(self):
        self.ok("add", "walk")
        code, out, err = self.run_cli("add", "walk")
        self.assertEqual((code, out, err.strip()), (1, "", "walk already exists"))

    def test_done_defaults_to_today(self):
        self.ok("add", "walk")
        self.assertEqual(self.ok("done", "walk"), "Marked walk done for 2024-05-03\n")
        self.assertEqual(self.ok("done", "walk", "--date", "2024-05-01"), "Marked walk done for 2024-05-01\n")
        self.assertEqual(self.ok("streak", "walk"), "1\n")

    def test_streak_rules(self):
        self.ok("add", "walk")
        for day in ("2024-05-01", "2024-05-02", "2024-05-03", "2024-05-03"):
            self.ok("done", "walk", "--date", day)
        self.assertEqual(self.ok("streak", "walk", today="2024-05-03"), "3\n")
        self.assertEqual(self.ok("streak", "walk", today="2024-05-04"), "3\n")    # not done today yet
        self.assertEqual(self.ok("streak", "walk", today="2024-05-05"), "0\n")
        self.assertEqual(self.ok("list", today="2024-05-04"), "walk: streak 3\n")

    def test_gaps_break_a_streak(self):
        self.ok("add", "walk")
        for day in ("2024-04-28", "2024-04-29", "2024-05-01", "2024-05-02"):
            self.ok("done", "walk", "--date", day)
        self.assertEqual(self.ok("streak", "walk", today="2024-05-02"), "2\n")
        self.assertEqual(self.ok("streak", "walk", today="2024-04-29"), "2\n")

    def test_unknown_habits(self):
        for args in (("done", "nope"), ("streak", "nope"), ("remove", "nope")):
            with self.subTest(args=args):
                code, out, err = self.run_cli(*args)
                self.assertEqual((code, err.strip()), (1, "No habit called nope"))

    def test_remove(self):
        self.ok("add", "walk")
        self.assertEqual(self.ok("remove", "walk"), "Removed walk\n")
        self.assertEqual(self.ok("list"), "No habits yet.\n")

    def test_default_file_and_real_today(self):
        env = {k: v for k, v in os.environ.items() if k != "HABITS_FILE"}
        env["HOME"] = env["USERPROFILE"] = self.tmp.name      # USERPROFILE: Path.home() on Windows
        code, out, _ = self.run_cli("add", "walk", today=None, env=env)
        self.assertEqual((code, out), (0, "Added walk\n"))
        self.assertTrue((Path(self.tmp.name) / ".habits.json").exists())
        code, out, _ = self.run_cli("done", "walk", today=None, env=env)
        self.assertRegex(out, r"^Marked walk done for \d{4}-\d{2}-\d{2}\n$")


if __name__ == "__main__":
    unittest.main()
