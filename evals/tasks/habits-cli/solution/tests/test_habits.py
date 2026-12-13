import datetime as dt
import os
import subprocess
import sys
import tempfile
import unittest

from habits.store import streak


class Streak(unittest.TestCase):
    def test_streak(self):
        days = ["2024-05-01", "2024-05-02", "2024-05-03"]
        self.assertEqual(streak(days, dt.date(2024, 5, 3)), 3)
        self.assertEqual(streak(days, dt.date(2024, 5, 4)), 3)
        self.assertEqual(streak(days, dt.date(2024, 5, 5)), 0)


class Cli(unittest.TestCase):
    def test_add_and_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HABITS_FILE=os.path.join(tmp, "h.json"))

            def run(*args):
                return subprocess.run([sys.executable, "-m", "habits", "--today", "2024-05-03", *args],
                                      capture_output=True, text=True, env=env).stdout
            self.assertEqual(run("add", "walk"), "Added walk\n")
            self.assertEqual(run("done", "walk"), "Marked walk done for 2024-05-03\n")
            self.assertEqual(run("list"), "walk: streak 1\n")


if __name__ == "__main__":
    unittest.main()
