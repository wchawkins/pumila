"""Every session's checks must be fair, request by request, as test_eval_tasks.py requires of tasks.

Request n's check must fail once requests 1 to n-1 are done (with their reference solutions) and
pass once request n is: otherwise it passes with no work done, or rejects a correct change. The same
holds for its own tests alone (the runner checks them apart when the project's tests fail). The final
check.sh must fail on the untouched project and pass with solution/, which must be where the
requests' solutions lead.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from pumila import evals

SESSIONS_DIR = Path(__file__).resolve().parent.parent / "evals" / "sessions"
LIB = SESSIONS_DIR.parent / "lib.sh"
SESSIONS = evals.load_tasks(SESSIONS_DIR)


def test_sessions_have_several_requests():
    assert SESSIONS and all(len(s.turns) >= 2 for s in SESSIONS)


@pytest.mark.parametrize("session", SESSIONS, ids=[s.id for s in SESSIONS])
def test_each_request_check_fails_before_it_and_passes_after(session, tmp_path):
    work = tmp_path / "work"
    evals.prepare_workdir(session, work)
    for turn in session.turns:
        answer = tmp_path / f"answer-{turn.n}.txt"
        answer.write_text("")
        check = tmp_path / f"check-{turn.n}"
        evals.shutil.copytree(work, check)
        ok, out = evals.run_check(session, check, answer, LIB, turn)
        assert not ok, f"{session.id}: request {turn.n}'s check passes before request {turn.n} is done:\n{out}"
        ok, out = evals.run_check(session, check, answer, LIB, turn, own_tests_only=True)
        assert not ok, f"{session.id}: request {turn.n}'s own tests pass before request {turn.n} is done:\n{out}"
        answer.write_text(evals.apply_solution(session, work, turn.solution))
        check = tmp_path / f"check-{turn.n}-done"
        evals.shutil.copytree(work, check)
        ok, out = evals.run_check(session, check, answer, LIB, turn)
        assert ok, f"{session.id}: request {turn.n}'s check rejects its reference solution:\n{out}"
        ok, out = evals.run_check(session, check, answer, LIB, turn, own_tests_only=True)
        assert ok, f"{session.id}: request {turn.n}'s own tests reject its reference solution:\n{out}"

    fresh = tmp_path / "fresh"
    evals.prepare_workdir(session, fresh)
    evals.apply_solution(session, fresh)
    assert evals.changed_files(fresh) == evals.changed_files(work), \
        f"{session.id}: solution/ isn't where the requests' solutions lead"
    for rel in evals.changed_files(work):
        assert (fresh / rel).read_bytes() == (work / rel).read_bytes(), f"{session.id}: solution/{rel} differs"
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    ok, out = evals.run_check(session, work, empty, LIB)
    assert ok, f"{session.id}: the final check rejects the reference solutions:\n{out}"


@pytest.mark.parametrize("session", SESSIONS, ids=[s.id for s in SESSIONS])
def test_final_check_fails_on_the_untouched_project(session, tmp_path):
    start = tmp_path / "start"
    evals.prepare_workdir(session, start)
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    ok, out = evals.run_check(session, start, empty, LIB)
    assert not ok, f"{session.id}: the final check passes with no work done:\n{out}"
