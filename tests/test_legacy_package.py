"""The last smolcoder release (legacy/smolcoder): it installs pumila-ai and keeps the smolcoder command."""
from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

from pumila import __version__

ROOT = Path(__file__).resolve().parent.parent
LEGACY = ROOT / "legacy" / "smolcoder"


def test_only_the_old_package_declares_the_old_command():
    # uv tool and pipx link only the commands of the package they install, so the smolcoder package must
    # declare `smolcoder` itself; if pumila-ai declared it too, both would write the same file.
    old = tomllib.loads((LEGACY / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    new = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert old["name"] == "smolcoder" and old["scripts"] == {"smolcoder": "smolcoder:main"}
    assert any(d.startswith("pumila-ai>=") for d in old["dependencies"])
    assert "smolcoder" not in new["scripts"]


def test_the_old_command_runs_pumila():
    env = {**os.environ, "PYTHONPATH": str(LEGACY / "src")}
    r = subprocess.run([sys.executable, "-c", "import sys, smolcoder; sys.argv[0] = 'smolcoder'; "
                        "sys.argv[1:] = ['--version']; smolcoder.main()"],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0 and f"pumila {__version__}" in r.stdout + r.stderr
    assert "smolcoder is now pumila" not in r.stderr         # not a terminal: nothing extra
