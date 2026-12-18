"""The real-work suite's checks: each fails on the untouched project and passes with the real fix,
5 times in a row (a flaky check would measure luck).

Opt-in: a task is checked only once `pumila eval --tasks evals/realwork --fetch` has put its project
in the cache (it needs the network); unfetched tasks are skipped, so CI stays offline."""
from __future__ import annotations

from pathlib import Path

import pytest

from pumila import evals

ROOT = Path(__file__).resolve().parent.parent
TASKS = evals.load_tasks(ROOT / "evals" / "realwork")
PASSES = 5


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_check_fails_untouched_and_passes_with_the_fix(task, tmp_path):
    if not task.source.ready():
        pytest.skip("not fetched: pumila eval --tasks evals/realwork --fetch")
    answer = tmp_path / "answer.txt"
    answer.write_text("")
    work = tmp_path / "untouched"
    evals.prepare_workdir(task, work)
    ok, out = evals.run_check(task, work, answer, None)
    assert not ok, f"passes without the fix:\n{out}"
    work = tmp_path / "fixed"
    evals.prepare_workdir(task, work)
    evals.apply_solution(task, work)
    for i in range(PASSES):
        ok, out = evals.run_check(task, work, answer, None)
        assert ok, f"pass {i + 1} of {PASSES} failed with the fix:\n{out}"
