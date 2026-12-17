"""Checkpoints so the user can undo what the agent changed.

Git workspaces: before the agent's first change in a turn, snapshot the
whole working tree (tracked and untracked, honouring .gitignore) into a
commit stored under refs/pumila/checkpoints/. A temporary index is used,
so the user's staging area, branch and stash are never touched. Undo
restores every file that differs from the snapshot, which also reverts
changes made by commands such as formatters.

The snapshots serve /undo, which only reaches this session's: when the session closes they're deleted
(`discard`, also at exit), so they don't pile up in the repo or show in `git log --all`.

Other workspaces: the original content of each file is saved before a
write tool changes it. Undo restores those files only; it can't revert
changes made by shell commands.
"""
from __future__ import annotations

import atexit
import contextlib
import difflib
import os
import secrets
import shutil
import subprocess
import tempfile
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path

from .gitsafe import safe_git_args

REF_PREFIX = "refs/pumila/checkpoints/"
# Snapshots and restores must be byte-exact: with autocrlf (Git for Windows' default) git would convert
# line endings on the way in or out, and safecrlf could refuse the snapshot outright.
_GIT_CONFIG = ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false"]
_GIT_ID = {"GIT_AUTHOR_NAME": "pumila", "GIT_AUTHOR_EMAIL": "pumila@localhost",
           "GIT_COMMITTER_NAME": "pumila", "GIT_COMMITTER_EMAIL": "pumila@localhost"}
# Caches a run leaves behind (`python -m pytest` writes __pycache__/ in a repo that doesn't ignore it).
# Undo restores them like any file, but they're left out of what it reports.
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def is_cache(rel: str) -> bool:
    path = Path(rel)
    return path.suffix in (".pyc", ".pyo") or any(part in CACHE_DIRS for part in path.parts)


# The same caches as git pathspecs, for diffs.
_NOT_CACHES = [*(f":(exclude,glob)**/{d}/**" for d in sorted(CACHE_DIRS)),
               ":(exclude,glob)**/*.pyc", ":(exclude,glob)**/*.pyo"]


@dataclass
class Changes:
    """What changed since a checkpoint: (path, lines added, lines removed) per file, None for a binary
    file, and the unified diff of the first files, as many as fit in about `patch_lines` lines
    (`patch_files` of them; at least one)."""
    files: list[tuple[str, int | None, int | None]]
    patch: str
    patch_files: int = 0
    git: bool = False               # from a git snapshot: every change is shown, not only the agent's writes
    since_git_init: bool = False    # a session diff that starts where the folder became a git repo


def _fit(files: list[tuple[str, int | None, int | None]], budget: int) -> list[str]:
    """The first files whose diffs fit in about `budget` lines (headers counted), at least one."""
    chosen: list[str] = []
    for path, added, removed in files:
        budget -= 5 + (added or 0) + (removed or 0)
        if chosen and budget < 0:
            break
        chosen.append(path)
    return chosen


class CheckpointError(Exception):
    pass


@dataclass
class _Checkpoint:
    id: str
    git_commit: str | None = None
    head: tuple[str | None, str | None] | None = None   # (branch, commit) checked out when it was taken
    journal: dict[str, bytes | None] = field(default_factory=dict)   # rel path -> original bytes (None = absent)


class Checkpointer:
    def __init__(self, root: Path):
        self.root = root
        self._is_git = False
        # In each snapshot's name, so two sessions in one repo never share one (the time is to the second).
        self._tag = secrets.token_hex(3)
        self._stack: list[_Checkpoint] = []
        self._active: _Checkpoint | None = None
        self._autocrlf_on: bool | None = None
        # Set by undo: what it didn't put back, when the branch or HEAD moved since that checkpoint (H23).
        self.head_note: str | None = None
        _LIVE.add(self)

    @property
    def is_git(self) -> bool:
        """Whether the workspace is a git repo. Checked again until it is: the agent may run `git init`
        during a session. Checkpoints taken before that keep their saved copies of files."""
        if not self._is_git:
            self._is_git = (self.root / ".git").exists() and shutil.which("git") is not None
        return self._is_git

    # ---- git plumbing ----

    def _git(self, *args: str, env: dict[str, str] | None = None, input: bytes | None = None) -> bytes:  # noqa: A002
        try:
            return subprocess.run(  # noqa: S603 - fixed argv, no shell
                ["git", *_GIT_CONFIG, *safe_git_args(self.root), *args], cwd=self.root, input=input,
                capture_output=True, check=True, timeout=120,
                env={**os.environ, **_GIT_ID, **(env or {})},
            ).stdout
        except subprocess.CalledProcessError as e:
            raise CheckpointError(e.stderr.decode(errors="replace").strip() or str(e)) from e

    def _autocrlf(self) -> bool:
        """Whether the repo's own config converts line endings (our git calls override it)."""
        if self._autocrlf_on is None:
            try:
                value = subprocess.run(["git", "config", "--get", "core.autocrlf"],  # noqa: S603
                                       cwd=self.root, capture_output=True, timeout=20).stdout
            except (OSError, subprocess.SubprocessError):
                value = b""
            self._autocrlf_on = value.strip().lower() in (b"true", b"input")
        return self._autocrlf_on

    def _snapshot_tree(self, index_dir: str) -> tuple[str, dict[str, str]]:
        index = os.path.join(index_dir, "index")
        real_index = self._git("rev-parse", "--git-path", "index").decode().strip()
        real_index_path = Path(real_index) if os.path.isabs(real_index) else self.root / real_index
        # Starting from the real index speeds up `add -A` on big repos: files whose stat data matches keep
        # their index entry. Under core.autocrlf those entries are the converted (LF) blobs, not the bytes
        # on disk, and undo must restore the bytes: then every file is hashed afresh.
        if real_index_path.exists() and not self._autocrlf():
            shutil.copy2(real_index_path, index)   # keeps its mtime, which git uses to spot racily clean entries
        env = {"GIT_INDEX_FILE": index}
        self._git("add", "-A", env=env)
        return self._git("write-tree", env=env).decode().strip(), env

    # ---- public API ----

    def begin(self) -> str:
        """Start a checkpoint (once per agent turn, before the first change)."""
        if self._active:
            return self._active.id
        cp = _Checkpoint(id=time.strftime("%Y%m%d-%H%M%S") + f"-{self._tag}-{len(self._stack)}")
        if self.is_git:
            with tempfile.TemporaryDirectory() as tmp:
                tree, _ = self._snapshot_tree(tmp)
            commit = self._git("commit-tree", tree, "-m", f"pumila checkpoint {cp.id}").decode().strip()
            self._git("update-ref", REF_PREFIX + cp.id, commit)
            cp.git_commit = commit
            cp.head = self._head()
        self._active = cp
        self._stack.append(cp)
        return cp.id

    def record(self, rel_path: str) -> None:
        """Save a file's content before a write tool changes it (non-git workspaces)."""
        cp = self._active
        if cp is None or cp.git_commit or rel_path in cp.journal:
            return
        p = self.root / rel_path
        cp.journal[rel_path] = p.read_bytes() if p.is_file() else None

    def end_turn(self) -> None:
        self._active = None

    def discard(self) -> None:
        """End of the session: delete this session's snapshots (only its own: another session may be
        working in the same repo). Undo has nothing left to go back to. Never raises."""
        refs = [REF_PREFIX + cp.id for cp in self._stack if cp.git_commit]
        self._stack.clear()
        self._active = None
        if refs:
            with contextlib.suppress(CheckpointError, OSError, subprocess.SubprocessError):
                self._git("update-ref", "--stdin", input="".join(f"delete {r}\n" for r in refs).encode())

    def can_undo(self) -> bool:
        return bool(self._stack)

    @property
    def depth(self) -> int:
        """How many checkpoints there are: /undo goes back to before the newest."""
        return len(self._stack)

    def would_restore(self, paths: list[str]) -> list[str]:
        """Which of these changed paths the next undo would put back: in git, every file git doesn't
        ignore; otherwise only the files the agent wrote."""
        if not self._stack:
            return []
        top = self._stack[-1]
        return list(paths) if top.git_commit else [p for p in paths if p in top.journal]

    def changes(self, session: bool = False, patch_lines: int = 400) -> Changes | None:
        """What changed since the newest checkpoint was taken (before the agent's latest turn of changes),
        or since the first one with `session`. None when there's no checkpoint. In git this is every file
        git doesn't ignore, whoever changed it; otherwise only the files the agent wrote. Caches are left out.
        Blocking: run it in a thread."""
        if not self._stack:
            return None
        base = self._stack[0] if session else self._stack[-1]
        first_git = next((cp for cp in self._stack if cp.git_commit), None)
        if session and not base.git_commit and first_git:
            # The folder became a git repo during the session: the journal doesn't cover what came after.
            changes = self._changes_git(first_git.git_commit, patch_lines)
            changes.since_git_init = True
            return changes
        if base.git_commit:
            return self._changes_git(base.git_commit, patch_lines)
        return self._changes_journal(self._stack if session else self._stack[-1:], patch_lines)

    def _changes_git(self, commit: str, patch_lines: int) -> Changes:
        with tempfile.TemporaryDirectory() as tmp:
            current, _ = self._snapshot_tree(tmp)
        # Plumbing, and no external diff or textconv: the repo's config never runs a program of its own.
        args = ["-r", "--no-renames", "--no-ext-diff", "--no-textconv", f"{commit}^{{tree}}", current]
        stat = self._git("diff-tree", "--numstat", "-z", *args, "--", *_NOT_CACHES)
        files: list[tuple[str, int | None, int | None]] = []
        for entry in filter(None, stat.decode("utf-8", errors="surrogateescape").split("\0")):
            added, removed, path = entry.split("\t", 2)
            files.append((path, None, None) if added == "-" else (path, int(added), int(removed)))
        # Only the files that will be shown: a turn that made a virtualenv has thousands.
        shown = _fit(files, patch_lines)
        patch = self._git("diff-tree", "-p", *args, "--", *(f":(literal){p}" for p in shown)) if shown else b""
        files = [(p.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="replace"), a, r)
                 for p, a, r in files]
        return Changes(files, patch.decode("utf-8", errors="replace"), len(shown), git=True)

    def _changes_journal(self, checkpoints: list[_Checkpoint], patch_lines: int) -> Changes:
        before: dict[str, bytes | None] = {}
        for cp in checkpoints:                # the oldest saved copy of each file is its state back then
            for rel, data in cp.journal.items():
                before.setdefault(rel, data)
        files: list[tuple[str, int | None, int | None]] = []
        patch: list[str] = []
        shown, budget = 0, patch_lines
        for rel in sorted(before):
            p = self.root / rel
            old, new = before[rel], (p.read_bytes() if p.is_file() else None)
            if old == new or is_cache(rel):
                continue
            a, b = (f"a/{rel}" if old is not None else "/dev/null"), (f"b/{rel}" if new is not None else "/dev/null")
            try:
                old_lines = (old or b"").decode("utf-8").splitlines()
                new_lines = (new or b"").decode("utf-8").splitlines()
                if b"\0" in (old or b"") + (new or b""):
                    raise UnicodeDecodeError("utf-8", b"", 0, 1, "binary")
            except UnicodeDecodeError:
                lines = [f"Binary files {a} and {b} differ"]
                files.append((rel, None, None))
            else:
                lines = list(difflib.unified_diff(old_lines, new_lines, a, b, lineterm=""))
                body = lines[2:]
                files.append((rel, sum(x.startswith("+") for x in body), sum(x.startswith("-") for x in body)))
            if shown == len(files) - 1 and (not shown or len(lines) <= budget):   # still in order and fits
                patch.extend(lines)
                shown, budget = shown + 1, budget - len(lines)
        return Changes(files, "\n".join(patch) + ("\n" if patch else ""), shown)

    def undo(self) -> list[str]:
        """Restore the most recent checkpoint. Returns the paths that were changed. Only files are put
        back: commits and the checked-out branch stay, and `head_note` then says so."""
        self.head_note = None
        if not self._stack:
            raise CheckpointError("Nothing to undo.")
        cp = self._stack.pop()
        if self._active is cp:
            self._active = None
        try:
            if cp.git_commit:
                restored = self._undo_git(cp)
                self.head_note = self._head_note(cp)
                return restored
            return self._undo_journal(cp)
        except _PartlyRestored as e:
            self._stack.append(cp)            # undoing again, once the files are free, finishes the job
            raise CheckpointError(str(e)) from None

    def _undo_journal(self, cp: _Checkpoint) -> list[str]:
        changed, failed = [], []
        for rel, data in cp.journal.items():
            p = self.root / rel
            try:
                if data is None:
                    if p.exists():
                        p.unlink()
                        changed.append(rel)
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(data)
                    changed.append(rel)
            except OSError:
                failed.append(rel)
        return _report(changed, failed)

    def _undo_git(self, cp: _Checkpoint) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            current, _ = self._snapshot_tree(tmp)
        diff = self._git("diff-tree", "-r", "-z", "--no-renames", "--name-status",
                         f"{cp.git_commit}^{{tree}}", current).decode(errors="surrogateescape")
        parts = [x for x in diff.split("\0") if x]
        added, restore = [], []
        for status, path in zip(parts[0::2], parts[1::2], strict=False):
            (added if status == "A" else restore).append(path)
        changed, failed = [], []
        for rel in added:                     # created after the checkpoint
            p = self.root / rel
            try:
                if p.is_file() or p.is_symlink():
                    p.unlink()
                changed.append(rel)
            except OSError:                   # e.g. held open by a running program, on Windows
                failed.append(rel)
        if restore:                           # modified or deleted after the checkpoint
            with tempfile.TemporaryDirectory() as tmp:
                env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
                self._git("read-tree", cp.git_commit, env=env)
                try:
                    self._checkout(restore, env)
                    changed += restore
                except CheckpointError:       # find which files, and restore the rest
                    for rel in restore:
                        try:
                            self._checkout([rel], env)
                            changed.append(rel)
                        except CheckpointError:
                            failed.append(rel)
        result = _report(changed, failed)
        self._git("update-ref", "-d", REF_PREFIX + cp.id)
        return result

    def _head(self) -> tuple[str | None, str | None]:
        """(branch, commit) checked out now: no branch when HEAD is detached (as during a rebase), no
        commit in a repo without any."""
        def ask(*args: str) -> str | None:
            try:
                return self._git(*args).decode().strip() or None
            except CheckpointError:
                return None
        return ask("symbolic-ref", "-q", "--short", "HEAD"), ask("rev-parse", "-q", "--verify", "HEAD")

    def _head_note(self, cp: _Checkpoint) -> str | None:
        """What undo left as it was, when commits were made or the checkout changed since `cp` (H23).
        Undo restores files only: moving a branch could lose work, so it's left to the user."""
        if cp.head is None:
            return None
        (was_branch, was), (branch, now) = cp.head, self._head()
        if (was_branch, was) == (branch, now):
            return None
        if was_branch and branch == was_branch and was and now:
            try:
                self._git("merge-base", "--is-ancestor", was, now)
                count = int(self._git("rev-list", "--count", f"{was}..{now}").decode())
            except (CheckpointError, ValueError):
                count = 0
            if count:
                what = "a commit" if count == 1 else f"{count} commits"
                return (f"Since then {branch} gained {what} ({now[:7]}). Undo put the files back but not "
                        f"the {'commit' if count == 1 else 'commits'}, so git now shows the reverse as "
                        f"uncommitted changes. To drop {'it' if count == 1 else 'them'} too: "
                        f"git reset {was[:12]}")
            return (f"Since then {branch} moved from {was[:7]} to {now[:7]}. Undo put the files back, "
                    "not the branch: check git status before going on.")

        def where(b: str | None, c: str | None) -> str:
            return b or (f"a detached HEAD at {c[:7]}" if c else "no commit")
        return (f"Since then the checkout changed from {where(was_branch, was)} to {where(branch, now)}. "
                "Undo put the files back, not the checkout: check git status before going on.")

    def _checkout(self, paths: list[str], env: dict[str, str]) -> None:
        self._git("checkout-index", "-f", "-z", "--stdin", env=env,
                  input="\0".join(paths).encode(errors="surrogateescape"))


# Every Checkpointer, so their snapshots are deleted when the process ends without closing its sessions.
_LIVE: weakref.WeakSet[Checkpointer] = weakref.WeakSet()


def discard_all() -> None:
    for cp in list(_LIVE):
        cp.discard()


atexit.register(discard_all)


class _PartlyRestored(Exception):
    pass


def _report(changed: list[str], failed: list[str]) -> list[str]:
    """The restored paths, or an error naming the files that couldn't be restored."""
    if failed:
        done = f"Restored {len(changed)} file(s), but couldn't" if changed else "Couldn't"
        raise _PartlyRestored(f"{done} restore {', '.join(sorted(failed))}: another program may have it open "
                              "(a running server or an editor). Close it, then undo again.")
    return sorted(changed)
