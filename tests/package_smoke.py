"""Install the built package the way a user would, and check that it runs.

CI's package job runs this on Ubuntu, Windows and macOS. It also runs locally:

    python -m build && python tests/package_smoke.py dist
    python tests/package_smoke.py --pypi [VERSION]      # install the published package instead (default: latest)

It checks what the wheel and the source archive contain, starts the fake Ollama, then installs the
wheel with the real install.sh (or install.ps1 on Windows) into temporary uv tool folders, and runs the
installed `pumila`. Nothing of yours is touched. It needs uv on PATH (so the installer never offers
Astral's installer) and fastapi and uvicorn in this Python (for the fake Ollama).

Not a pytest test: it builds nothing itself and takes about a minute.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"

WHEEL_NEEDS = ("pumila/core/prompts/agent.md", "pumila/server/static/app.js",
               "pumila/server/static/index.html", "pumila/server/static/favicon.svg", "pumila/cli/setup.py",
               "pumila/CHANGELOG.md")
SDIST_NEEDS = ("pyproject.toml", "README.md", "LICENSE", "install.sh", "install.ps1", "evals/lib.sh",
               "evals/sessions/README.md", "evals/realwork/README.md",     # their tests are in the archive too
               "evals/web/README.md",
               "legacy/smolcoder/pyproject.toml",
               "src/pumila/__init__.py", "tests/fixtures/mock_ollama.py")
SDIST_NEVER = ("evals/results", "data/", ".venv", ".github", ".claude", "CLAUDE.md")


def one(paths) -> Path:
    found = list(paths)
    if len(found) != 1:
        sys.exit(f"expected one file, found {[p.name for p in found]}")
    return found[0]


def check_contents(dist: Path) -> Path:
    wheel = one(dist.glob("pumila_ai-*.whl"))
    sdist = one(dist.glob("pumila_ai-*.tar.gz"))
    names = set(zipfile.ZipFile(wheel).namelist())
    missing = [n for n in WHEEL_NEEDS if n not in names]
    assert not missing, f"the wheel is missing {missing}"
    with tarfile.open(sdist) as t:
        members = [m.split("/", 1)[1] for m in t.getnames() if "/" in m]
    missing = [n for n in SDIST_NEEDS if n not in members]
    assert not missing, f"the source archive is missing {missing}"
    leaked = [m for m in members if m.startswith(SDIST_NEVER) or m.endswith((".db", ".env"))]
    assert not leaked, f"the source archive must not contain {leaked}"
    print(f"contents ok: {wheel.name} ({len(names)} files), {sdist.name} ({len(members)} files)")
    return wheel


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_fake_ollama(port: int) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.fixtures.mock_ollama:app",  # noqa: S603
                             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT)
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/version", timeout=1)  # noqa: S310
            return proc
        except OSError:
            time.sleep(0.2)
    proc.kill()
    sys.exit("the fake Ollama didn't start")


def run(cmd: list[str], env: dict, cwd: Path) -> subprocess.CompletedProcess:
    print("$", " ".join(cmd), flush=True)
    # No terminal: the installers must take every default without waiting for an answer.
    r = subprocess.run(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,  # noqa: S603
                       text=True, encoding="utf-8", errors="replace", timeout=600,
                       start_new_session=not WINDOWS)
    print(r.stdout + r.stderr, flush=True)
    return r


def latest_on_pypi() -> str:
    with urllib.request.urlopen("https://pypi.org/pypi/pumila-ai/json", timeout=30) as r:  # noqa: S310
        return json.load(r)["info"]["version"]


def main() -> None:
    # The output includes pumila's ✓ marks; a Windows console may default to a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    args = sys.argv[1:]
    if args[:1] == ["--pypi"]:
        # What a user gets: the installer's default (latest) or a given version, from PyPI.
        version = args[1] if len(args) > 1 else latest_on_pypi()
        package = None if len(args) == 1 else f"pumila-ai=={version}"
        print(f"installing pumila {version} from PyPI")
    else:
        wheel = check_contents(Path(args[0] if args else "dist").resolve())
        version = wheel.name.split("-")[1]
        package = str(wheel)
    port = free_port()
    ollama = start_fake_ollama(port)
    try:
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            env = {**os.environ, "PUMILA_NO_MODIFY_PATH": "1",
                   "UV_TOOL_DIR": str(tmp / "tools"), "UV_TOOL_BIN_DIR": str(tmp / "bin"),
                   "OLLAMA_HOST": f"127.0.0.1:{port}",
                   "PUMILA_CONFIG": str(tmp / "config.toml"), "PUMILA_DATA_DIR": str(tmp / "data")}
            env.pop("PUMILA_PACKAGE", None)
            env.pop("SMOLCODER_PACKAGE", None)
            if package:
                env["PUMILA_PACKAGE"] = package
            if WINDOWS:
                # The way users run it: the script's text piped into Invoke-Expression (irm ... | iex).
                installer = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                             f"Get-Content -Raw -LiteralPath '{ROOT / 'install.ps1'}' | Invoke-Expression"]
            else:
                installer = ["sh", "-c", f"sh < '{ROOT / 'install.sh'}'"]     # as with curl ... | sh
            r = run(installer, env, tmp)
            out = r.stdout + r.stderr
            assert r.returncode == 0, "the installer failed"
            assert f"pumila {version}" in out, "the installer didn't run the installed pumila"
            assert "Ollama mock is running" in out, "the installer didn't run pumila setup --check"

            pumila = tmp / "bin" / ("pumila.exe" if WINDOWS else "pumila")
            r = run([str(pumila), "setup", "--check"], env, tmp)
            assert r.returncode in (0, 1), "setup --check crashed"          # 1: a model this runner lacks
            assert "Ollama mock is running" in r.stdout

            # The installed copy, not this checkout.
            python = tmp / "tools" / "pumila-ai" / ("Scripts/python.exe" if WINDOWS else "bin/python")
            r = run([str(python), "-c", "import pumila; print(pumila.__file__)"], env, tmp)
            assert Path(r.stdout.strip()).resolve().is_relative_to(tmp.resolve()), "imported the wrong copy"
    finally:
        ollama.kill()
        ollama.wait()
    print("package smoke test passed")


if __name__ == "__main__":
    main()
