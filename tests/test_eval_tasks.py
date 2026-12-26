"""Every eval task's check must fail on the untouched repo and pass with its reference solution.

This keeps the eval suite honest without a GPU: a check that passes with no
work done, or that rejects a correct fix, would make the model comparison meaningless.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pumila import evals

TASKS_DIR = Path(__file__).resolve().parent.parent / "evals" / "tasks"
LIB = TASKS_DIR.parent / "lib.sh"
TASKS = evals.load_tasks(TASKS_DIR)


def test_suite_covers_every_router_category():
    assert {t.category for t in TASKS} == set(evals.CATEGORIES)


def test_every_fixture_file_is_in_git():
    """A fixture's own .gitignore also applies to this repo, so a file it lists (a local
    data file, say) is silently left out of commits, and every checkout but this one lacks it."""
    root = TASKS_DIR.parent.parent
    if not (root / ".git").exists():
        pytest.skip("not a git checkout")
    cmd = ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "evals/tasks", "evals/projects",
           "evals/sessions", "evals/web"]
    out = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    junk = ("__pycache__/", ".pyc", ".pytest_cache/")
    assert [f for f in out.splitlines() if not any(j in f for j in junk)] == []


def test_every_task_has_a_tier():
    assert [t.id for t in TASKS if not 1 <= t.tier <= 5] == []
    assert {t.tier for t in TASKS} == {1, 2, 3, 4, 5}


@pytest.mark.parametrize("project", sorted(p.name for p in (TASKS_DIR.parent / "projects").iterdir() if p.is_dir()))
def test_shared_projects_pass_their_own_tests(project, tmp_path):
    """A base project must be healthy: each task adds its own bug or feature on top."""
    work = tmp_path / project
    shutil.copytree(TASKS_DIR.parent / "projects" / project, work)
    p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=work,
                       capture_output=True, text=True, timeout=120, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_check_fails_at_start_and_passes_with_solution(task, tmp_path):
    start = tmp_path / "start"
    evals.prepare_workdir(task, start)
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    ok, out = evals.run_check(task, start, empty, LIB)
    assert not ok, f"{task.id}: the check passes with no work done:\n{out}"

    solved = tmp_path / "solved"
    evals.prepare_workdir(task, solved)
    answer = tmp_path / "answer.txt"
    answer.write_text(evals.apply_solution(task, solved))
    ok, out = evals.run_check(task, solved, answer, LIB)
    assert ok, f"{task.id}: the check rejects the reference solution:\n{out}"
