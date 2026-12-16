"""Running git in a folder smolcoder didn't create, without running the folder's own commands.

A repository can make git run commands by itself: hooks in `.git/hooks` (git runs
`post-index-change` when it writes an index and `reference-transaction` when it moves a ref, both of
which checkpoints do), `core.fsmonitor` when it reads the index, and filter drivers (`clean`, `smudge`,
`process`, chosen by `.gitattributes` or `.git/info/attributes`) when it adds or checks out files.
A folder from a zip file or a shared drive can carry them (a clone can't: `git clone` copies neither
`.git/config` nor hooks). Its config can also move the work tree elsewhere (`core.worktree`), and so
can a `.git` file pointing at another repository's: then checkpoints would snapshot, and undo would
write, another folder. Every call names the workspace as the work tree. smolcoder's own git
calls (undo checkpoints, file listings) must never run them: they'd run without approval, even in
read-only mode.
"""
from __future__ import annotations

import atexit
import contextlib
import functools
import os
import subprocess
import tempfile
from pathlib import Path


def _remove_dir(path: str) -> None:
    with contextlib.suppress(OSError):
        os.rmdir(path)


@functools.cache
def _no_hooks_dir() -> str:
    """An empty folder of our own (mode 0700), so `core.hooksPath` finds no hooks. Not a path the
    folder could fill: a relative hooksPath is read from the work tree."""
    path = tempfile.mkdtemp(prefix="smolcoder-nohooks-")
    atexit.register(_remove_dir, path)
    return Path(path).as_posix()


def base_git_args() -> list[str]:
    """For every git call in a user's folder, run with `cwd=root`: that folder as the work tree (`.`,
    since git may spell an absolute path differently: Windows short names like RUNNER~1), no hooks and
    no fsmonitor. Enough for calls that only read the index and the file list (ls-files), where no
    filter runs."""
    return ["--work-tree=.", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={_no_hooks_dir()}"]
# Where a repository's own settings live: what a folder from elsewhere can bring with it. Filters the
# user set up themselves (Git LFS, in the global config) keep working, and so do line-ending attributes.
REPO_SCOPES = {"local", "worktree"}


def _repo_filter_drivers(root: Path) -> set[str]:
    """`filter.<name>` drivers set in the repository's own config. Reading config runs nothing."""
    def config(*extra: str) -> subprocess.CompletedProcess[bytes] | None:
        try:
            return subprocess.run(["git", "config", *extra, "--null", "--name-only", "--get-regexp",  # noqa: S603,S607
                                   r"^filter\."], cwd=root, capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None

    res = config("--show-scope")
    if res is not None and res.returncode == 0:
        fields = res.stdout.decode(errors="surrogateescape").split("\0")
        names = [name for scope, name in zip(fields[0::2], fields[1::2], strict=False) if scope in REPO_SCOPES]
    else:                                     # git before 2.26 has no --show-scope: switch off every driver
        res = config()
        names = res.stdout.decode(errors="surrogateescape").split("\0") if res is not None else []
    return {name.rsplit(".", 1)[0] for name in names if name.count(".") >= 2}   # a name may contain dots


def safe_git_args(root: Path) -> list[str]:
    """`base_git_args()`, plus the filter drivers the repository's own config names switched off,
    wherever its attributes pick them (`.gitattributes` or `.git/info/attributes`)."""
    args = base_git_args()
    for driver in sorted(_repo_filter_drivers(root)):
        for key, value in (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")):
            args += ["-c", f"{driver}.{key}={value}"]
    return args
