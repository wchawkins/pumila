from __future__ import annotations

import subprocess

import pytest

from smolcoder.core.tools.checkpoint import REF_PREFIX, Checkpointer, CheckpointError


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
