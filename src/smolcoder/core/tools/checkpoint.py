"""Checkpoints so the user can undo what the agent changed.

Git workspaces: before the agent's first change in a turn, snapshot the
whole working tree (tracked and untracked, honouring .gitignore) into a
commit stored under refs/smolcoder/checkpoints/. A temporary index is used,
so the user's staging area, branch and stash are never touched. Undo
restores every file that differs from the snapshot, which also reverts
changes made by commands such as formatters.

Other workspaces: the original content of each file is saved before a
write tool changes it. Undo restores those files only; it can't revert
changes made by shell commands.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

REF_PREFIX = "refs/smolcoder/checkpoints/"
_GIT_ID = {"GIT_AUTHOR_NAME": "smolcoder", "GIT_AUTHOR_EMAIL": "smolcoder@localhost",
           "GIT_COMMITTER_NAME": "smolcoder", "GIT_COMMITTER_EMAIL": "smolcoder@localhost"}


class CheckpointError(Exception):
    pass


@dataclass
class _Checkpoint:
    id: str
    git_commit: str | None = None
    journal: dict[str, bytes | None] = field(default_factory=dict)   # rel path -> original bytes (None = absent)


class Checkpointer:
    def __init__(self, root: Path):
        self.root = root
        self.is_git = (root / ".git").exists() and shutil.which("git") is not None
        self._stack: list[_Checkpoint] = []
        self._active: _Checkpoint | None = None

    # ---- git plumbing ----

    def _git(self, *args: str, env: dict[str, str] | None = None, input: bytes | None = None) -> bytes:  # noqa: A002
        try:
            return subprocess.run(  # noqa: S603 - fixed argv, no shell
                ["git", *args], cwd=self.root, input=input, capture_output=True, check=True, timeout=120,
                env={**os.environ, **_GIT_ID, **(env or {})},
            ).stdout
        except subprocess.CalledProcessError as e:
            raise CheckpointError(e.stderr.decode(errors="replace").strip() or str(e)) from e

    def _snapshot_tree(self, index_dir: str) -> tuple[str, dict[str, str]]:
        index = os.path.join(index_dir, "index")
        real_index = self._git("rev-parse", "--git-path", "index").decode().strip()
        real_index_path = Path(real_index) if os.path.isabs(real_index) else self.root / real_index
        if real_index_path.exists():
            shutil.copyfile(real_index_path, index)   # speeds up `add -A` on big repos
        env = {"GIT_INDEX_FILE": index}
        self._git("add", "-A", env=env)
        return self._git("write-tree", env=env).decode().strip(), env

    # ---- public API ----

    def begin(self) -> str:
        """Start a checkpoint (once per agent turn, before the first change)."""
        if self._active:
            return self._active.id
        cp = _Checkpoint(id=time.strftime("%Y%m%d-%H%M%S") + f"-{len(self._stack)}")
        if self.is_git:
            with tempfile.TemporaryDirectory() as tmp:
                tree, _ = self._snapshot_tree(tmp)
            commit = self._git("commit-tree", tree, "-m", f"smolcoder checkpoint {cp.id}").decode().strip()
            self._git("update-ref", REF_PREFIX + cp.id, commit)
            cp.git_commit = commit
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

    def can_undo(self) -> bool:
        return bool(self._stack)

    def undo(self) -> list[str]:
        """Restore the most recent checkpoint. Returns the paths that were changed."""
        if not self._stack:
            raise CheckpointError("Nothing to undo.")
        cp = self._stack.pop()
        if self._active is cp:
            self._active = None
        if cp.git_commit:
            return self._undo_git(cp)
        changed = []
        for rel, data in cp.journal.items():
            p = self.root / rel
            if data is None:
                if p.exists():
                    p.unlink()
                    changed.append(rel)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                changed.append(rel)
        return sorted(changed)

    def _undo_git(self, cp: _Checkpoint) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            current, _ = self._snapshot_tree(tmp)
        diff = self._git("diff-tree", "-r", "-z", "--no-renames", "--name-status",
                         f"{cp.git_commit}^{{tree}}", current).decode(errors="surrogateescape")
        parts = [x for x in diff.split("\0") if x]
        added, restore = [], []
        for status, path in zip(parts[0::2], parts[1::2], strict=False):
            (added if status == "A" else restore).append(path)
        for rel in added:                     # created after the checkpoint
            p = self.root / rel
            if p.is_file() or p.is_symlink():
                p.unlink()
        if restore:                           # modified or deleted after the checkpoint
            with tempfile.TemporaryDirectory() as tmp:
                env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
                self._git("read-tree", cp.git_commit, env=env)
                self._git("checkout-index", "-f", "-z", "--stdin", env=env,
                          input="\0".join(restore).encode(errors="surrogateescape"))
        self._git("update-ref", "-d", REF_PREFIX + cp.id)
        return sorted(added + restore)
