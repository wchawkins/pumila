"""Running git in a folder smolcoder didn't create, without running the folder's own commands.

A repository's own config can name commands that git runs by itself: `core.fsmonitor` when it reads
the index, and filter drivers (`clean`, `smudge`, `process`, chosen by `.gitattributes` or
`.git/info/attributes`) when it adds or checks out files. A folder from a zip file or a shared drive
can carry such a config (a clone can't: `git clone` doesn't copy `.git/config`). smolcoder's own git
calls (undo checkpoints, file listings) must never run them: they'd run without approval, even in
read-only mode.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

# For calls that only read the index and the file list (ls-files): no filters run there.
NO_FSMONITOR = ("-c", "core.fsmonitor=false")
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
    """`-c` options that switch off fsmonitor and the filter drivers the repository's own config names,
    wherever its attributes pick them (`.gitattributes` or `.git/info/attributes`)."""
    args = list(NO_FSMONITOR)
    for driver in sorted(_repo_filter_drivers(root)):
        for key, value in (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")):
            args += ["-c", f"{driver}.{key}={value}"]
    return args
