from __future__ import annotations

import asyncio
import os
import time

import pytest

from pumila.core.tools import sandbox
from pumila.core.tools.sandbox import SandboxError, Workspace
from tests.helpers import PY, needs_symlink, requires_bash, sh_path, stopped, ticker, windows_only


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


@needs_symlink
def test_symlink_pointing_outside_is_refused(ws, tmp_path):
    (ws.root / "link.txt").symlink_to(tmp_path / "outside.txt")
    (ws.root / "linkdir").symlink_to(tmp_path)
    with pytest.raises(SandboxError):
        ws.resolve("link.txt")
    with pytest.raises(SandboxError):
        ws.resolve("linkdir/outside.txt")


@needs_symlink
def test_symlink_inside_is_allowed(ws):
    (ws.root / "alias.py").symlink_to(ws.root / "src" / "app.py")
    assert ws.resolve("alias.py") == ws.root / "src" / "app.py"


@pytest.mark.parametrize("name", [".env", ".env.local", "id_rsa", "server.pem", "config/credentials.json",
                                  ".git-credentials", ".git/config", "vendor/lib/.git/config"])
def test_secret_files_refused_unless_allowed(ws, name):
    with pytest.raises(SandboxError):
        ws.resolve(name)
    assert Workspace(ws.root, allow_secrets=True).resolve(name)


def test_git_dir_readable_but_not_writable(ws):
    (ws.root / ".git").mkdir()
    assert ws.resolve(".git/HEAD")
    with pytest.raises(SandboxError):
        ws.resolve(".git/HEAD", for_write=True)


@requires_bash
async def test_command_runs_in_root_with_scrubbed_env(ws, monkeypatch):
    monkeypatch.setenv("MY_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-should-not-leak")
    res = await ws.run(f'{PY} -c "import os; print(os.getcwd())"; env')
    assert res.exit_code == 0
    assert str(ws.root) in res.output
    assert "should-not-leak" not in res.output
    assert "TERM=dumb" in res.output


@requires_bash
async def test_git_can_finish_a_rebase_without_an_editor(ws, monkeypatch):
    """H24: `git rebase --continue` wants an editor for the message. With none it failed ("Terminal is
    dumb, but EDITOR unset"), and the agent's workaround lost the rebase. The user's own editor setting
    (here one that would wait for a window) must not be used either."""
    monkeypatch.setenv("GIT_EDITOR", "code --wait")
    monkeypatch.setenv("EDITOR", "vim")
    git = ("git -c user.name=t -c user.email=t@example.invalid -c init.defaultBranch=main "
           "-c advice.mergeConflict=false")
    setup = (f"{git} init -q && echo base > f.txt && {git} add f.txt && {git} commit -qm base && "
             f"{git} checkout -qb side && echo side > f.txt && {git} commit -qam side && "
             f"{git} checkout -q main && echo main > f.txt && {git} commit -qam main && "
             f"{git} checkout -q side && ({git} rebase main >/dev/null 2>&1; true) && "
             f"echo both > f.txt && {git} add f.txt")
    assert (await ws.run(setup)).exit_code == 0
    res = await ws.run(f"{git} rebase --continue")
    assert res.exit_code == 0, res.output
    log = await ws.run(f"{git} log --format=%s")
    assert log.output.split()[-3:] == ["side", "main", "base"], log.output
    res = await ws.run(f"{git} commit --allow-empty")          # no -m: still refused, not hung
    assert res.exit_code != 0


@requires_bash
async def test_command_exit_code_and_stderr(ws):
    res = await ws.run("echo out; echo err >&2; exit 3")
    assert res.exit_code == 3
    assert "out" in res.output and "err" in res.output


@requires_bash
async def test_command_timeout_kills_process_group(ws):
    marker = ws.root / "child_still_running"
    start = time.monotonic()
    res = await ws.run(f"(sleep 2; touch {sh_path(marker)}) & sleep 30", timeout=0.5)
    assert res.timed_out and res.exit_code is None
    assert time.monotonic() - start < 5
    time.sleep(2.5)
    assert not marker.exists(), "background child should have been killed with the group"


@requires_bash
async def test_background_processes_dont_outlive_the_command(ws):
    marker = ws.root / "server_still_running"
    start = time.monotonic()
    res = await ws.run(f"echo started; (sleep 1.5; touch {sh_path(marker)}) &", timeout=10)
    assert res.exit_code == 0 and not res.timed_out
    assert res.left_running and "started" in res.output
    assert time.monotonic() - start < 3, "a background child holding the output mustn't make it wait"
    time.sleep(2)
    assert not marker.exists(), "the background child should have been stopped"

    res = await ws.run(f"(sleep 1.5; touch {sh_path(marker)}) > /dev/null 2>&1 &")
    assert res.left_running
    time.sleep(2)
    assert not marker.exists()


@requires_bash
async def test_a_program_left_running_is_stopped(ws, tmp_path):
    """The same with a real program (on Windows, not an MSYS subshell): it must end with the command."""
    marker = tmp_path / "ticks"
    res = await ws.run(f"{ticker(marker)} > /dev/null 2>&1 & sleep 1", timeout=10)
    assert res.exit_code == 0 and res.left_running
    assert await stopped(marker)


@requires_bash
async def test_a_timed_out_program_is_stopped(ws, tmp_path):
    marker = tmp_path / "ticks"
    res = await ws.run(ticker(marker), timeout=1.5)
    assert res.timed_out and marker.exists()
    assert await stopped(marker)


@requires_bash
async def test_an_ordinary_command_leaves_nothing_behind(ws):
    res = await ws.run("echo a; sleep 0.2; echo b")
    assert res.exit_code == 0 and not res.left_running
    assert res.output.split() == ["a", "b"]


@requires_bash
async def test_command_output_is_capped(ws):
    res = await ws.run("yes x | head -c 50000", max_bytes=1000)
    assert len(res.output) < 1200
    assert "output stopped" in res.output


def test_output_without_carriage_returns():
    from pumila.core.tools.sandbox import clean_output
    assert clean_output("a\r\nb\r\n") == "a\nb\n"
    assert clean_output("get 10%\rget 50%\rget 100%\ndone\n") == "get 100%\ndone\n"
    assert clean_output("ok\r\n\r\n") == "ok\n\n"
    assert clean_output("stuck\r") == "stuck"


@requires_bash
async def test_command_output_has_lf_endings(ws):
    res = await ws.run("printf 'one\\r\\ntwo\\r\\n'")
    assert res.output == "one\ntwo\n"


@pytest.mark.parametrize("name", [".ENV", "Server.PEM", "ID_RSA"])
def test_secret_names_are_matched_without_case(ws, name):
    """macOS and Windows filesystems ignore case: .ENV opens .env."""
    with pytest.raises(SandboxError, match="secrets"):
        ws.resolve(name)


def test_nested_git_dirs_are_protected(ws):
    """A hook written into a nested repository runs on the user's next git command there."""
    (ws.root / "vendor" / "lib" / ".git" / "hooks").mkdir(parents=True)
    assert ws.resolve("vendor/lib/.git/hooks/pre-commit.sample")
    with pytest.raises(SandboxError, match="may not modify"):
        ws.resolve("vendor/lib/.git/hooks/pre-commit", for_write=True)
    assert ws.resolve("vendor/lib/git_notes.md", for_write=True)
    assert ws.resolve("config", for_write=True)


def test_hard_linked_files_are_not_written(ws, tmp_path):
    """A hard link shares its contents with a file elsewhere (uv and pnpm caches link files in)."""
    outside = tmp_path / "cache-copy.py"
    outside.write_text("shared\n")
    try:
        os.link(outside, ws.root / "linked.py")
    except OSError:
        pytest.skip("no hard links on this filesystem")
    assert ws.resolve("linked.py")                           # reading is fine
    with pytest.raises(SandboxError, match="hard-linked"):
        ws.resolve("linked.py", for_write=True)
    assert ws.resolve("src/app.py", for_write=True) and ws.resolve("new_file.py", for_write=True)


def test_git_dir_is_protected_without_case(ws):
    (ws.root / ".git").mkdir()
    with pytest.raises(SandboxError, match="may not modify"):
        ws.resolve(".GIT/HEAD", for_write=True)


def test_windows_path_forms(monkeypatch):
    monkeypatch.setattr(sandbox, "WINDOWS", True)
    assert sandbox.native_path("/c/Users/me/proj/x.py") == "C:/Users/me/proj/x.py"
    assert sandbox.native_path("/d") == "D:/"
    assert sandbox.native_path("C:/x/y.py") == "C:/x/y.py" and sandbox.native_path("src/a.py") == "src/a.py"
    for stream in (".env:secret", "src/app.py::$DATA", "C:/x/.env:x"):
        with pytest.raises(SandboxError, match="alternate data stream"):
            sandbox.native_path(stream)
    assert sandbox._name_key(".env.") == ".env" and sandbox._name_key(".ENV ") == ".env"
    monkeypatch.setattr(sandbox, "WINDOWS", False)
    assert sandbox.native_path("/c/Users") == "/c/Users"      # a real path elsewhere
    assert sandbox._name_key(".env.") == ".env."


@windows_only
@requires_bash
async def test_the_whole_command_is_in_its_job(ws, tmp_path):
    """Git Bash's bash.exe only launches the real bash. Started before it was in its job, the real bash
    and the program escaped, and a timeout killed the launcher alone (seen in CI: 1 process in the job)."""
    from pumila.core.tools import _winjob
    from pumila.core.tools.procs import ProcessGroup

    marker = tmp_path / "ticks"
    group = await ProcessGroup.start(ticker(marker), ws.root, ws.command_env())
    try:
        for _ in range(100):
            if marker.exists():
                break
            await asyncio.sleep(0.05)
        assert marker.exists()
        assert _winjob.active_processes(group._job) >= 2      # the launcher, and the bash and program under it
    finally:
        group.close()
    assert await stopped(marker)


@windows_only
def test_git_bash_paths_resolve_inside(ws):
    drive, rest = ws.root.as_posix().split(":", 1)
    assert ws.resolve(f"/{drive.lower()}{rest}/src/app.py") == ws.root / "src" / "app.py"
    with pytest.raises(SandboxError, match="secrets"):
        ws.resolve(".env.")
