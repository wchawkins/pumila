from __future__ import annotations

import os
import time

import pytest

from smolcoder.core.tools.sandbox import SandboxError, Workspace


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hi')\n")
    (tmp_path / "outside.txt").write_text("secret outside\n")
    return Workspace(root)


def test_relative_paths_resolve_inside(ws):
    assert ws.resolve("src/app.py") == ws.root / "src" / "app.py"
    assert ws.resolve("./src/../src/app.py") == ws.root / "src" / "app.py"
    assert ws.resolve(".") == ws.root


@pytest.mark.parametrize("bad", ["../outside.txt", "src/../../outside.txt", "/etc/passwd", "~/.ssh/id_rsa", ""])
def test_escapes_are_refused(ws, bad):
    if bad.startswith("~"):
        bad = os.path.expanduser(bad)
    with pytest.raises(SandboxError):
        ws.resolve(bad)


def test_symlink_pointing_outside_is_refused(ws, tmp_path):
    (ws.root / "link.txt").symlink_to(tmp_path / "outside.txt")
    (ws.root / "linkdir").symlink_to(tmp_path)
    with pytest.raises(SandboxError):
        ws.resolve("link.txt")
    with pytest.raises(SandboxError):
        ws.resolve("linkdir/outside.txt")


def test_symlink_inside_is_allowed(ws):
    (ws.root / "alias.py").symlink_to(ws.root / "src" / "app.py")
    assert ws.resolve("alias.py") == ws.root / "src" / "app.py"


@pytest.mark.parametrize("name", [".env", ".env.local", "id_rsa", "server.pem", "config/credentials.json"])
def test_secret_files_refused_unless_allowed(ws, name):
    with pytest.raises(SandboxError):
        ws.resolve(name)
    assert Workspace(ws.root, allow_secrets=True).resolve(name)


def test_git_dir_readable_but_not_writable(ws):
    (ws.root / ".git").mkdir()
    assert ws.resolve(".git/HEAD")
    with pytest.raises(SandboxError):
        ws.resolve(".git/HEAD", for_write=True)


async def test_command_runs_in_root_with_scrubbed_env(ws, monkeypatch):
    monkeypatch.setenv("MY_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-should-not-leak")
    res = await ws.run("pwd; env")
    assert res.exit_code == 0
    assert str(ws.root) in res.output
    assert "should-not-leak" not in res.output
    assert "TERM=dumb" in res.output


async def test_command_exit_code_and_stderr(ws):
    res = await ws.run("echo out; echo err >&2; exit 3")
    assert res.exit_code == 3
    assert "out" in res.output and "err" in res.output


async def test_command_timeout_kills_process_group(ws):
    marker = ws.root / "child_still_running"
    start = time.monotonic()
    res = await ws.run(f"(sleep 2; touch {marker}) & sleep 30", timeout=0.5)
    assert res.timed_out and res.exit_code is None
    assert time.monotonic() - start < 5
    time.sleep(2.5)
    assert not marker.exists(), "background child should have been killed with the group"


async def test_background_processes_dont_outlive_the_command(ws):
    marker = ws.root / "server_still_running"
    start = time.monotonic()
    res = await ws.run(f"echo started; (sleep 1.5; touch {marker}) &", timeout=10)
    assert res.exit_code == 0 and not res.timed_out
    assert res.left_running and "started" in res.output
    assert time.monotonic() - start < 3, "a background child holding the output mustn't make it wait"
    time.sleep(2)
    assert not marker.exists(), "the background child should have been stopped"

    res = await ws.run(f"(sleep 1.5; touch {marker}) > /dev/null 2>&1 &")
    assert res.left_running
    time.sleep(2)
    assert not marker.exists()


async def test_an_ordinary_command_leaves_nothing_behind(ws):
    res = await ws.run("echo a; sleep 0.2; echo b")
    assert res.exit_code == 0 and not res.left_running
    assert res.output.split() == ["a", "b"]


async def test_command_output_is_capped(ws):
    res = await ws.run("yes x | head -c 50000", max_bytes=1000)
    assert len(res.output) < 1200
    assert "output stopped" in res.output


def test_output_without_carriage_returns():
    from smolcoder.core.tools.sandbox import clean_output
    assert clean_output("a\r\nb\r\n") == "a\nb\n"
    assert clean_output("get 10%\rget 50%\rget 100%\ndone\n") == "get 100%\ndone\n"
    assert clean_output("ok\r\n\r\n") == "ok\n\n"
    assert clean_output("stuck\r") == "stuck"


async def test_command_output_has_lf_endings(ws):
    res = await ws.run("printf 'one\\r\\ntwo\\r\\n'")
    assert res.output == "one\ntwo\n"
