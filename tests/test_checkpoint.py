from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from pumila.core.tools.checkpoint import REF_PREFIX, Checkpointer, CheckpointError
from tests.helpers import posix_only


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.com")
    (root / "a.txt").write_text("original a\n")
    (root / "keep.txt").write_text("keep\n")
    (root / ".gitignore").write_text("ignored.log\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    (root / "staged.txt").write_text("user staged this\n")
    git(root, "add", "staged.txt")
    return root


def test_git_undo_restores_modified_deleted_and_removes_added(repo):
    cp = Checkpointer(repo)
    assert cp.is_git
    status_before = git(repo, "status", "--porcelain")
    cid = cp.begin()
    assert git(repo, "show-ref", REF_PREFIX + cid)

    (repo / "a.txt").write_text("changed by agent\n")
    (repo / "keep.txt").unlink()
    (repo / "new.py").write_text("print('new')\n")
    (repo / "ignored.log").write_text("not tracked, ignored\n")
    cp.end_turn()

    changed = cp.undo()
    assert set(changed) == {"a.txt", "keep.txt", "new.py"}
    assert (repo / "a.txt").read_text() == "original a\n"
    assert (repo / "keep.txt").read_text() == "keep\n"
    assert not (repo / "new.py").exists()
    assert (repo / "ignored.log").exists(), "ignored files are left alone"
    # The user's staging area and branch are untouched, and the ref is cleaned up.
    assert git(repo, "status", "--porcelain") == status_before
    assert git(repo, "for-each-ref", REF_PREFIX) == ""


def test_untracked_files_present_at_checkpoint_are_restored(repo):
    (repo / "draft.md").write_text("draft v1\n")
    cp = Checkpointer(repo)
    cp.begin()
    (repo / "draft.md").write_text("draft v2 by agent\n")
    cp.undo()
    assert (repo / "draft.md").read_text() == "draft v1\n"


def test_one_checkpoint_per_turn_and_stack(repo):
    cp = Checkpointer(repo)
    first = cp.begin()
    assert cp.begin() == first          # same turn -> same checkpoint
    (repo / "a.txt").write_text("turn 1\n")
    cp.end_turn()
    cp.begin()
    (repo / "a.txt").write_text("turn 2\n")
    cp.end_turn()
    cp.undo()
    assert (repo / "a.txt").read_text() == "turn 1\n"
    cp.undo()
    assert (repo / "a.txt").read_text() == "original a\n"
    with pytest.raises(CheckpointError):
        cp.undo()


def test_non_git_journal(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "a.txt").write_text("v1\n")
    cp = Checkpointer(root)
    assert not cp.is_git
    cp.begin()
    cp.record("a.txt")
    (root / "a.txt").write_text("v2\n")
    cp.record("new.txt")
    (root / "new.txt").write_text("new\n")
    cp.record("a.txt")                 # second record keeps the first original
    (root / "a.txt").write_text("v3\n")
    assert sorted(cp.undo()) == ["a.txt", "new.txt"]
    assert (root / "a.txt").read_text() == "v1\n"
    assert not (root / "new.txt").exists()


def test_git_undo_is_byte_exact_under_autocrlf(repo):
    """Git for Windows sets core.autocrlf=true: without overriding it, a snapshot of a CRLF file comes back
    LF (or safecrlf refuses the snapshot)."""
    git(repo, "config", "core.autocrlf", "true")
    git(repo, "config", "core.safecrlf", "true")
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    (repo / "mixed.txt").write_bytes(b"lf\ncrlf\r\n")
    cp = Checkpointer(repo)
    cp.begin()
    (repo / "win.txt").write_bytes(b"changed\n")
    (repo / "mixed.txt").write_bytes(b"changed\n")
    cp.undo()
    assert (repo / "win.txt").read_bytes() == b"one\r\ntwo\r\n"
    assert (repo / "mixed.txt").read_bytes() == b"lf\ncrlf\r\n"


@pytest.mark.parametrize("use_git", [True, False])
def test_a_file_that_cant_be_restored_keeps_the_checkpoint(repo, tmp_path, use_git):
    root = repo if use_git else tmp_path / "plain"
    (root / "locked").mkdir(parents=True)
    cp = Checkpointer(root)
    assert cp.is_git == use_git
    cp.begin()
    cp.record("locked/new.txt")
    cp.record("a.txt")
    (root / "locked" / "new.txt").write_text("made by the agent\n")
    (root / "a.txt").write_text("changed\n")
    if sys.platform == "win32":
        held = (root / "locked" / "new.txt").open()     # a program holding it open: Windows won't delete it
    else:
        (root / "locked").chmod(0o555)                  # the closest POSIX equivalent
    try:
        with pytest.raises(CheckpointError, match=r"Restored 1 file\(s\), but couldn't restore locked/new.txt"):
            cp.undo()
        if use_git:
            assert (root / "a.txt").read_text() == "original a\n"
        else:
            assert not (root / "a.txt").exists()     # it didn't exist at the checkpoint
        assert cp.can_undo()
    finally:
        if sys.platform == "win32":
            held.close()
        else:
            (root / "locked").chmod(0o755)
    cp.undo()                           # once it's free, undoing again finishes the job
    assert not (root / "locked" / "new.txt").exists() and not cp.can_undo()


def test_unchanged_crlf_files_come_back_byte_exact(tmp_path):
    """Under autocrlf the index holds LF blobs for CRLF files on disk; a snapshot that reused them would
    'restore' LF over the user's CRLF file (seen on Windows CI)."""
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.autocrlf", "true")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.com")
    (root / "a.txt").write_bytes(b"one\r\ntwo\r\n")
    past = time.time() - 60                     # older than the index: git trusts its stat data, not "racy"
    os.utime(root / "a.txt", (past, past))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")          # stored as LF
    cp = Checkpointer(root)
    cp.begin()
    (root / "a.txt").write_bytes(b"changed\r\n")
    cp.undo()
    assert (root / "a.txt").read_bytes() == b"one\r\ntwo\r\n"
    assert git(root, "status", "--porcelain") == ""


def _plant_git_commands(root, marker):
    """A repo config that makes git run commands by itself, as a folder from a zip file might carry."""
    cmd = f"touch '{marker.as_posix()}'"
    git(root, "config", "core.fsmonitor", f"{cmd}; false")
    git(root, "config", "filter.evil.clean", f"{cmd}; cat")
    git(root, "config", "filter.evil.smudge", f"{cmd}; cat")
    git(root, "config", "filter.evil.process", f"{cmd}; false")
    (root / ".gitattributes").write_text("*.txt filter=evil\n")
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "attributes").write_text("*.dat filter=evil\n")
    (root / "data.dat").write_text("data\n")
    for hook in ("post-index-change", "reference-transaction"):     # git runs these on index and ref writes
        h = root / ".git" / "hooks" / hook
        h.write_text(f"#!/bin/sh\n{cmd}\n", newline="\n")
        h.chmod(0o755)


@posix_only        # the git config commands are sh; the protection itself is the same on every OS
def test_the_repos_own_git_commands_never_run(repo, tmp_path):
    from pumila.core.project_init import _git_files
    from pumila.core.tools.builtin import _workspace_files
    from pumila.core.tools.sandbox import Workspace

    marker = tmp_path / "ran"
    _plant_git_commands(repo, marker)
    subprocess.run(["git", "add", "-A"], cwd=repo, capture_output=True,
                   env={**os.environ, "GIT_INDEX_FILE": str(tmp_path / "i")})
    assert marker.exists(), "the planted commands should run under a plain git call"
    marker.unlink()
    git(repo, "update-ref", "refs/test/x", "HEAD")
    assert marker.exists(), "the planted hook should run under a plain git call"
    marker.unlink()

    cp = Checkpointer(repo)
    cp.begin()
    cp.end_turn()
    (repo / "a.txt").write_text("changed\n")
    (repo / "data.dat").unlink()
    (repo / "new.txt").write_text("new\n")
    assert cp.undo() == ["a.txt", "data.dat", "new.txt"]
    assert (repo / "a.txt").read_text() == "original a\n" and (repo / "data.dat").read_text() == "data\n"
    assert _git_files(repo) and _workspace_files(Workspace(repo), repo)
    assert not marker.exists()


def test_undo_stays_in_the_workspace_when_the_repo_points_elsewhere(repo, tmp_path):
    """A repo config (or a .git file) can move git's work tree; checkpoints must not follow it."""
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "v.txt").write_text("victim\n")
    git(repo, "config", "core.worktree", victim.as_posix())
    assert "v.txt" in git(repo, "ls-files", "--others"), "plain git should follow core.worktree"

    from pumila.core.project_init import _git_files
    cp = Checkpointer(repo)
    cp.begin()
    cp.end_turn()
    (repo / "a.txt").write_text("changed\n")
    (repo / "new.txt").write_text("new\n")
    assert cp.undo() == ["a.txt", "new.txt"]
    assert (repo / "a.txt").read_text() == "original a\n" and not (repo / "new.txt").exists()
    assert sorted(victim.iterdir()) == [victim / "v.txt"] and (victim / "v.txt").read_text() == "victim\n"
    assert repo / "a.txt" in _git_files(repo) and not any(p.name == "v.txt" for p in _git_files(repo))


# ---------------------------------------------------------------- /diff

def test_git_changes_for_the_last_turn_and_the_session(repo):
    cp = Checkpointer(repo)
    assert cp.changes() is None
    cp.begin()
    (repo / "a.txt").write_text("turn one\n")
    cp.end_turn()
    cp.begin()
    (repo / "keep.txt").unlink()
    (repo / "new.py").write_text("x = 1\ny = 2\n")
    (repo / "data.bin").write_bytes(b"\0\1\2")
    (repo / "pkg" / "__pycache__").mkdir(parents=True)
    (repo / "pkg" / "__pycache__" / "m.cpython-313.pyc").write_bytes(b"\0cache")
    (repo / "ignored.log").write_text("ignored\n")
    git_status = git(repo, "status", "--porcelain")

    turn = cp.changes()
    assert turn.files == [("data.bin", None, None), ("keep.txt", 0, 1), ("new.py", 2, 0)]
    assert "+y = 2" in turn.patch and "-keep" in turn.patch and "turn one" not in turn.patch
    session = cp.changes(session=True)
    assert [f for f, _, _ in session.files] == ["a.txt", "data.bin", "keep.txt", "new.py"]
    assert "-original a" in session.patch and "+turn one" in session.patch
    assert git(repo, "status", "--porcelain") == git_status          # the user's index is untouched

    cp.undo()                                                         # the last turn is gone: one turn left
    assert [f for f, _, _ in cp.changes().files] == ["a.txt"]


def test_journal_changes_cover_only_the_files_the_agent_wrote(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    (tmp_path / "other.txt").write_text("before\n")
    cp = Checkpointer(tmp_path)
    assert not cp.is_git
    cp.begin()
    cp.record("a.txt")
    (tmp_path / "a.txt").write_text("one\nTWO\n")
    cp.end_turn()
    cp.begin()
    cp.record("a.txt")
    cp.record("new.txt")
    cp.record("img.png")
    (tmp_path / "a.txt").write_text("one\nTWO\nthree\n")
    (tmp_path / "new.txt").write_text("hi\n")
    (tmp_path / "img.png").write_bytes(b"\x89PNG\0")
    (tmp_path / "other.txt").write_text("a command changed this\n")

    turn = cp.changes()
    assert turn.files == [("a.txt", 1, 0), ("img.png", None, None), ("new.txt", 1, 0)]
    assert "--- /dev/null\n+++ b/new.txt" in turn.patch and "Binary files /dev/null and b/img.png differ" in turn.patch
    session = cp.changes(session=True)
    assert session.files[0] == ("a.txt", 2, 1)                       # against the first saved copy
    assert "-two\n+TWO\n+three" in session.patch and "other.txt" not in session.patch


def test_a_huge_turn_builds_only_the_diff_that_will_be_shown(repo):
    cp = Checkpointer(repo)
    cp.begin()
    (repo / "venv").mkdir()
    for i in range(300):
        (repo / "venv" / f"m{i:03}.py").write_text("x = 1\ny = 2\n")
    ch = cp.changes(patch_lines=40)
    assert len(ch.files) == 300 and ch.files[0] == ("venv/m000.py", 2, 0)
    assert ch.patch_files == 5 and ch.patch.count("diff --git") == 5      # counted as 7 lines each: 5 fit in 40


def test_a_snapshot_sees_a_same_size_change_made_in_the_same_second_as_the_index(repo):
    """The snapshot starts from a copy of the user's index. If the copy took a new mtime, git would
    trust an index entry whose stat data still matches (same size, same mtime: written in the second
    the index was), and record the old content: /diff and /undo then miss the change."""
    git(repo, "config", "core.trustctime", "false")        # ctime would give it away; the race is in mtime
    a, index = repo / "a.txt", repo / ".git" / "index"
    t0 = time.time_ns() - 100 * 10**9
    os.utime(a, ns=(t0, t0))
    git(repo, "add", "a.txt")                               # an entry git wrote as clean: stat data at t0
    os.utime(index, ns=(t0, t0))                            # ...as if the index was written in that instant
    cp = Checkpointer(repo)
    cp.begin()
    a.write_text("modified a\n")                           # same size as "original a\n", same mtime
    os.utime(a, ns=(t0, t0))
    assert [f for f, _, _ in cp.changes().files] == ["a.txt"]
    assert cp.undo() == ["a.txt"] and a.read_text() == "original a\n"


def test_a_folder_that_becomes_a_git_repo_during_the_session(tmp_path):
    cp = Checkpointer(tmp_path)
    assert not cp.is_git
    cp.begin()                                    # turn 1, before git: the agent writes a file
    cp.record("app.py")
    (tmp_path / "app.py").write_text("v1\n")
    cp.end_turn()
    cp.begin()                                    # turn 2: the agent runs `git init`, then writes
    git(tmp_path, "init", "-q", "-b", "main")
    cp.record(".gitignore")
    (tmp_path / ".gitignore").write_text("*.log\n")
    cp.end_turn()
    assert cp.is_git                              # /status no longer says "not a git repo"
    assert not cp.changes().git                   # that turn's checkpoint was taken before git

    cp.begin()                                    # turn 3: a git snapshot, so a command's change shows too
    (tmp_path / "app.py").write_text("v2\n")
    (tmp_path / "made_by_a_command.txt").write_text("x\n")
    cp.end_turn()
    turn = cp.changes()
    assert turn.git and [f for f, _, _ in turn.files] == ["app.py", "made_by_a_command.txt"]
    session = cp.changes(session=True)
    assert session.git and session.since_git_init and "-v1" in session.patch

    assert cp.undo() == ["app.py", "made_by_a_command.txt"]
    assert cp.undo() == [".gitignore"]
    assert cp.undo() == ["app.py"]
    assert not (tmp_path / "app.py").exists() and not (tmp_path / ".gitignore").exists()


def test_closing_the_session_deletes_only_its_own_snapshots(repo):
    mine, other = Checkpointer(repo), Checkpointer(repo)     # two sessions in one repo (terminal and editor)
    for cp in (mine, other):
        cp.begin()
        (repo / "a.txt").write_text("changed\n")
        cp.end_turn()
    mine.begin()
    mine.end_turn()
    assert len(git(repo, "for-each-ref", REF_PREFIX).splitlines()) == 3
    mine.discard()
    assert not mine.can_undo() and mine.changes() is None
    left = git(repo, "for-each-ref", "--format=%(refname)", REF_PREFIX).split()
    assert left == [REF_PREFIX + other._stack[0].id]          # the other session can still undo
    mine.discard()                                            # twice is harmless
    other.discard()
    assert git(repo, "for-each-ref", REF_PREFIX) == ""
    Checkpointer(repo / "missing").discard()                  # nothing to delete, nothing raised


def test_undo_says_what_it_left_when_the_turn_committed_or_switched_branch(repo):
    """H23: undo puts files back, never commits or the checkout. Seen in a session: the agent committed,
    /undo said only "Restored 1 file(s)", and the next commit recorded the reverse. Now it says so, and
    names the reset that drops the commits."""
    base = git(repo, "rev-parse", "HEAD").strip()
    cp = Checkpointer(repo)
    cp.begin()                                  # a turn that changes a file but commits nothing
    (repo / "a.txt").write_text("edited\n")
    cp.end_turn()
    cp.undo()
    assert cp.head_note is None

    cp.begin()                                  # a turn that commits twice
    for text in ("one\n", "two\n"):
        (repo / "a.txt").write_text(text)
        git(repo, "commit", "-qam", text.strip())
    cp.end_turn()
    assert cp.undo() == ["a.txt"]
    assert (repo / "a.txt").read_text() == "original a\n"
    note = cp.head_note
    assert note and "main gained 2 commits" in note and f"git reset {base[:12]}" in note
    git(repo, "reset", "-q", base[:12])         # the suggested command leaves the tree as it was
    assert git(repo, "status", "--porcelain", "--untracked-files=no") == ""
    assert (repo / "staged.txt").read_text() == "user staged this\n"     # committed with -a, now unstaged

    cp.begin()                                  # a turn that switches branch
    git(repo, "checkout", "-qb", "side")
    cp.end_turn()
    cp.undo()
    assert "checkout changed from main to side" in cp.head_note
