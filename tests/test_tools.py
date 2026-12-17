from __future__ import annotations

import subprocess

import pytest

from pumila.core.tools import Workspace, default_registry, run_tool
from pumila.core.tools.base import ToolContext
from tests.helpers import windows_only

REG = default_registry()


@pytest.fixture
def ctx(tmp_path):
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "core.py").write_text(
        "import os\n\n\nclass Engine:\n    def __init__(self, n):\n        self.n = n\n\n"
        "    def run(self, *args, **kw):\n        return self.n\n\n    def _private(self):\n        pass\n\n\n"
        "def helper(x, y=2):\n    return x * y\n"
    )
    (root / "web.ts").write_text("export function render(el: Element) {}\nexport class Widget {}\n")
    (root / "notes.txt").write_text("\n".join(f"line {i}" for i in range(1, 401)) + "\n")
    (root / ".env").write_text("TOKEN=abc\n")
    (root / "node_modules" / "dep").mkdir(parents=True)
    (root / "node_modules" / "dep" / "index.js").write_text("function hidden() {}\n")
    return ToolContext(Workspace(root), command_timeout=10)


async def call(ctx, name, **args):
    tool = REG.get(name)
    assert tool.validate(args) is None, tool.validate(args)
    return await run_tool(tool, args, ctx)


async def test_read_file_windows_and_line_numbers(ctx):
    out = await call(ctx, "read_file", path="notes.txt")
    assert out.ok and "(lines 1-250 of 400)" in out.text and "  250| line 250" in out.text
    assert "start_line=251" in out.text
    out = await call(ctx, "read_file", path="notes.txt", start_line=399)
    assert "  400| line 400" in out.text and "more lines" not in out.text


async def test_read_file_errors(ctx):
    assert "directory" in (await call(ctx, "read_file", path="pkg")).text
    assert "does not exist" in (await call(ctx, "read_file", path="nope.py")).text
    out = await call(ctx, "read_file", path=".env")
    assert not out.ok and "secrets" in out.text
    out = await call(ctx, "read_file", path="../../etc/passwd")
    assert not out.ok and "outside the workspace" in out.text


async def test_list_dir_skips_build_dirs_and_secrets(ctx):
    out = await call(ctx, "list_dir")
    assert "pkg/" in out.text and "pkg/core.py" in out.text and "web.ts" in out.text
    assert "node_modules" not in out.text and ".env" not in out.text


async def test_virtual_environments_are_skipped_whatever_their_name(ctx):
    root = ctx.workspace.root
    lib = root / "analysis-env" / "lib" / "site-packages" / "bs4"
    lib.mkdir(parents=True)
    (root / "analysis-env" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (lib / "builder.py").write_text("class RubyParenthesisString: pass\n")
    for git in (False, True):                  # the walk, then git ls-files (the venv isn't gitignored)
        if git:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        out = await call(ctx, "list_dir", depth=5)
        assert "analysis-env" not in out.text and "pkg/core.py" in out.text
        out = await call(ctx, "search", pattern="Parenthesis")
        assert "No matches" in out.text
        out = await call(ctx, "list_dir", path="analysis-env", depth=5)    # asked for by name: listed
        assert "bs4/builder.py" in out.text


async def test_list_dir_respects_gitignore(ctx):
    root = ctx.workspace.root
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("notes.txt\n")
    out = await call(ctx, "list_dir")
    assert "notes.txt" not in out.text and "pkg/core.py" in out.text


async def test_caches_are_left_out_of_a_git_repo_without_gitignore(ctx):
    """H21: with no .gitignore, git lists the __pycache__ a test run made. Untracked files in the
    ignored folders are dropped; a tracked file in one (`build/` can hold real code) is kept."""
    root = ctx.workspace.root
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "build").mkdir()
    (root / "build" / "gen.py").write_text("def generate():\n    pass\n")
    subprocess.run(["git", "add", "build/gen.py"], cwd=root, check=True)
    cache = root / "pkg" / "__pycache__"
    cache.mkdir()
    (cache / "core.cpython-313.pyc").write_bytes(b"\0")
    (root / "build" / "out.txt").write_text("made by a build\n")
    for tool in ("list_dir", "repo_map"):
        out = await call(ctx, tool, **({"depth": 5} if tool == "list_dir" else {}))
        assert "__pycache__" not in out.text and ".pyc" not in out.text, tool
        assert "out.txt" not in out.text, tool
        assert "pkg/core.py" in out.text and "build/gen.py" in out.text, tool


async def test_search(ctx):
    out = await call(ctx, "search", pattern=r"def \w+\(", glob="*.py")
    assert "pkg/core.py:15: def helper(x, y=2):" in out.text
    assert "node_modules" not in (await call(ctx, "search", pattern="hidden")).text
    assert ".env" not in (await call(ctx, "search", pattern="TOKEN")).text
    bad = await call(ctx, "search", pattern="(")
    assert not bad.ok and "Invalid regex" in bad.text


async def test_repo_map(ctx):
    out = await call(ctx, "repo_map")
    assert "pkg/core.py\n  class Engine\n    def __init__(self, n)\n    def run(self, *args, **kw)" in out.text
    assert "_private" not in out.text
    assert "  def helper(x, y)" in out.text
    assert "export function render" in out.text and "export class Widget" in out.text


async def test_edit_and_write(ctx):
    out = await call(ctx, "edit_file", path="pkg/core.py", old_text="return x * y", new_text="return x * y + 1")
    assert out.ok and out.changed_files == ["pkg/core.py"] and "+    return x * y + 1" in out.text
    assert "x * y + 1" in (ctx.workspace.root / "pkg" / "core.py").read_text()

    miss = await call(ctx, "edit_file", path="pkg/core.py", old_text="return x / y", new_text="z")
    assert not miss.ok and "not found" in miss.text

    out = await call(ctx, "write_file", path="pkg/new/mod.py", content="X = 1\n")
    assert out.ok and "Created pkg/new/mod.py" in out.text
    assert (ctx.workspace.root / "pkg" / "new" / "mod.py").read_text() == "X = 1\n"

    no = await call(ctx, "write_file", path=".git/config", content="x")
    assert not no.ok


async def test_line_endings_are_kept_byte_for_byte(ctx):
    """Models write LF. A CRLF file (common on Windows, and in repos from there) must stay CRLF, with no
    \r\r\n and no loose match; an LF file must stay LF, even where text mode would translate."""
    root = ctx.workspace.root
    (root / "win.py").write_bytes(b"def f():\r\n    return 1\r\n\r\nx = f()\r\n")
    out = await call(ctx, "edit_file", path="win.py",
                     old_text="def f():\n    return 1\n", new_text="def f():\n    return 2\n")
    assert out.ok and "loosely" not in out.text and "\r" not in out.text, out.text
    assert (root / "win.py").read_bytes() == b"def f():\r\n    return 2\r\n\r\nx = f()\r\n"
    out = await call(ctx, "write_file", path="win.py", content="a = 1\nb = 2\n")
    assert out.ok and (root / "win.py").read_bytes() == b"a = 1\r\nb = 2\r\n"

    (root / "unix.py").write_bytes(b"a = 1\nb = 2\n")
    assert (await call(ctx, "edit_file", path="unix.py", old_text="b = 2", new_text="b = 3\nc = 4")).ok
    assert (root / "unix.py").read_bytes() == b"a = 1\nb = 3\nc = 4\n"
    assert (await call(ctx, "write_file", path="new.py", content="x\ny\n")).ok
    assert (root / "new.py").read_bytes() == b"x\ny\n"

    (root / "mixed.txt").write_bytes(b"one\r\ntwo\nthree\n")          # mixed: left as it is
    assert (await call(ctx, "edit_file", path="mixed.txt", old_text="two\n", new_text="2\n")).ok
    assert (root / "mixed.txt").read_bytes() == b"one\r\n2\nthree\n"
    preview = await REG.get("write_file").preview({"path": "win.py", "content": "a = 1\nb = 2\n"}, ctx)
    assert "\r" not in preview and "-a = 1" not in preview      # same text, other endings: no change shown


async def test_previews(ctx):
    edit = REG.get("edit_file")
    diff = await edit.preview({"path": "pkg/core.py", "old_text": "self.n = n", "new_text": "self.n = n * 2"}, ctx)
    assert "-        self.n = n" in diff and "+        self.n = n * 2" in diff
    assert "self.n = n\n" in (ctx.workspace.root / "pkg" / "core.py").read_text(), "preview must not write"
    cmd = REG.get("run_command")
    assert await cmd.preview({"command": "pytest -q"}, ctx) == "$ pytest -q"


async def test_run_command(ctx):
    out = await call(ctx, "run_command", command="echo hello && exit 1")
    assert not out.ok and out.text.startswith("exit code 1") and "hello" in out.text
    out = await call(ctx, "run_command", command="sleep 5", timeout_seconds=1)
    assert not out.ok and "Timed out" in out.text


async def test_a_cd_to_the_wrong_folder_is_refused_before_asking(ctx, tmp_path):
    from pumila.core.tools.builtin import ToolFailure
    cmd = REG.get("run_command")
    root = ctx.workspace.root
    (root / "sub").mkdir()
    for ok in (f"cd {root} && pytest -q", f"cd '{root}/sub'; ls", "cd sub && ls", "cd ../elsewhere && ls",
               "pytest -q", "echo cd /nowhere"):
        assert (await cmd.preview({"command": ok}, ctx)).startswith("$ ")
    for bad, why in ((f"cd {root.parent} && pytest -q", "is outside the project"),
                     (f"cd {root}-typo && ls", "doesn't exist"),
                     (f"cd '{root.parent.parent.as_posix()}'; ls", "is outside the project"),
                     (f"cd /d {root.parent} && dir", "is outside the project")):        # cmd's form
        with pytest.raises(ToolFailure, match=why) as e:
            await cmd.preview({"command": bad}, ctx)
        assert "leave out the cd" in str(e.value)


def _git_repo(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8")


async def test_deleting_a_file_git_ignores_and_undo_cant_restore_is_refused(tmp_path):
    """H29: qwen reproduced a missing-file crash with `rm notes.json` in every run, a data file outside git."""
    import os
    import time

    from pumila.core.tools.builtin import ToolFailure
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    (root / "build").mkdir()
    (root / "pkg" / "__pycache__").mkdir(parents=True)
    _git_repo(root, "init", "-q")
    (root / ".gitignore").write_text("notes.json\ndata/\nbuild/\n*.log\n")
    files = {"notes.json": "[1]", "data/a.csv": "x", "data/b.csv": "y", "build/out.bin": "z",
             "pkg/__pycache__/m.pyc": "c", "app.py": "print()", "draft.txt": "untracked, not ignored",
             "old.log": "log"}
    for name, text in files.items():
        (root / name).write_text(text)
    _git_repo(root, "add", ".gitignore", "app.py")
    past = time.time() - 60
    for name in files:
        os.utime(root / name, (past, past))
    ctx = ToolContext(Workspace(root), command_timeout=10)
    (root / "made-now.log").write_text("the agent's own file")          # newer than the session's start
    soon = ctx.workspace.started - 0.016                                 # how Windows stamped it in CI
    os.utime(root / "made-now.log", (soon, soon))
    cmd = REG.get("run_command")

    for ok in ("rm made-now.log", "rm -rf build pkg/__pycache__", "rm app.py", "rm -f draft.txt",
               "rm missing.json", "mv notes.json notes.json.bak && python app.py; mv notes.json.bak notes.json",
               "echo rm notes.json", "git rm --cached app.py", "grep -r 'rm notes.json' .", "rm 'unclosed"):
        assert (await cmd.preview({"command": ok}, ctx)).startswith("$ "), ok
    for bad in ("rm notes.json && python app.py", f"rm {root.as_posix()}/notes.json",
                f"cd {root} && rm -f notes.json", "python app.py; rm -- notes.json", "unlink notes.json",
                "rm -rf data", "rm *.json", "X=1 rm notes.json", "cd data && rm a.csv", "rm old.log made-now.log"):
        with pytest.raises(ToolFailure, match="ignored by git") as e:
            await cmd.preview({"command": bad}, ctx)
        assert "/undo can't" in str(e.value) and "mv " in str(e.value), bad
    with pytest.raises(ToolFailure, match="data/a.csv, data/b.csv are ignored"):
        await cmd.preview({"command": "rm -r data"}, ctx)
    assert (root / "notes.json").exists()


async def test_removals_outside_git_are_not_refused_yet(ctx):
    (ctx.workspace.root / "notes.json").write_text("[]")
    assert (await REG.get("run_command").preview({"command": "rm notes.json"}, ctx)).startswith("$ ")


@windows_only
async def test_a_git_bash_cd_is_understood(ctx):
    cmd = REG.get("run_command")
    drive, rest = ctx.workspace.root.as_posix().split(":", 1)
    assert (await cmd.preview({"command": f"cd /{drive.lower()}{rest} && ls"}, ctx)).startswith("$ ")
    with pytest.raises(Exception, match="doesn't exist"):
        await cmd.preview({"command": f"cd /{drive.lower()}{rest}-typo && ls"}, ctx)


def test_validation_messages_are_model_readable():
    err = REG.get("edit_file").validate({"path": "a.py", "old_text": "x"})
    assert "new_text" in err and "takes: path*, old_text*, new_text*, replace_all" in err
    assert "must be a JSON object" in REG.get("read_file").validate(None)
    assert REG.get("read_file").validate({"path": "a", "start_line": 0}) is not None
