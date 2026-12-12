import os
import subprocess
import sys
import unittest


def deadline_with(env):
    p = subprocess.run([sys.executable, "-c", "import settings; print(settings.deadline(100))"],
                       capture_output=True, text=True, timeout=30, env={**os.environ, **env})
    return p.stdout.strip(), p.stderr


class TestEnv(unittest.TestCase):
    def test_env_value(self):
        out, err = deadline_with({"APP_TIMEOUT": "45"})
        self.assertEqual(out, "145", err)

    def test_default(self):
        env = {k: v for k, v in os.environ.items() if k != "APP_TIMEOUT"}
        p = subprocess.run([sys.executable, "-c", "import settings; print(settings.deadline(100))"],
                           capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(p.stdout.strip(), "130", p.stderr)
