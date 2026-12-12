"""Every eval task's check must fail on the untouched repo and pass with its reference solution.

This keeps the eval suite honest without a GPU: a check that passes with no
work done, or that rejects a correct fix, would make the model comparison meaningless.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from smolcoder import evals

TASKS_DIR = Path(__file__).resolve().parent.parent / "evals" / "tasks"
LIB = TASKS_DIR.parent / "lib.sh"
TASKS = evals.load_tasks(TASKS_DIR)


def test_suite_covers_every_router_category():
    assert {t.category for t in TASKS} == set(evals.CATEGORIES)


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
