"""The eval runner, driven by scripted turns from the fake Ollama."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from pumila import evals
from pumila.cli.main import main
from pumila.core.config import Config
from pumila.core.llm import OllamaBackend
from pumila.core.models import ModelManager
from tests.helpers import posix_only

LIB = Path(__file__).resolve().parent.parent / "evals" / "lib.sh"
BUGGY = "def add(a, b):\n    return a - b\n"
HIDDEN = ("import unittest\nfrom calc import add\n\n\nclass T(unittest.TestCase):\n"
          "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n")


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


def say(text):
    return [{"content": text}]


def make_task(root: Path, tid="fix-add", category="debug", check="restore tests\nhidden_tests",
              timeout=60, files=None, meta="") -> evals.EvalTask:
    d = root / tid
    (d / "repo" / "tests").mkdir(parents=True)
    (d / "hidden").mkdir()
    files = files or {"calc.py": BUGGY, "tests/__init__.py": "",
                      "tests/test_calc.py": HIDDEN.replace("class T", "class Visible")}
    for rel, text in files.items():
        (d / "repo" / rel).write_text(text)
    (d / "hidden" / "test_add.py").write_text(HIDDEN)
    (d / "task.md").write_text("add() is wrong; fix it.\n")
    (d / "meta.toml").write_text(f'category = "{category}"\ntimeout = {timeout}\n{meta}')
    (d / "check.sh").write_text(f'set -e\n. "$EVALS_LIB"\n{check}\n', newline="\n")   # sh can't read CRLF
    return evals.load_task(d)


async def run(host, task, tmp_path, model="qwen3.5:9b"):
    backend = OllamaBackend(host)
    base = Config(mode="full-auto", seed=1)
    out = tmp_path / "out"
    work = tmp_path / "work"
    work.mkdir(parents=True, exist_ok=True)
    return await evals.run_one(task, model, 0, backend, ModelManager(backend), base, work, out, LIB), out


async def test_fix_passes(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("read_file", path="calc.py"),
                      tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed: add() now adds.")]
    res, out = await run(mock_ollama_host, task, tmp_path)
    assert res.passed, res.check_output
    assert (res.reason, res.steps, res.tool_calls, res.changed) == ("complete", 3, 2, ["calc.py"])
    assert mock.REQUESTS[-1]["options"]["seed"] == 1           # trial 0 uses the base seed
    lines = [json.loads(x) for x in (out / "transcripts" / "fix-add--qwen3.5_9b--0.jsonl").read_text().splitlines()]
    assert [x["type"] for x in lines] == ["tool_call", "tool_result", "tool_call", "tool_result", "content", "done"]
    assert "Fixed" in (out / "answers" / "fix-add--qwen3.5_9b--0.txt").read_text()


async def test_editing_the_visible_test_does_not_pass(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("write_file", path="tests/test_calc.py", content="import unittest\n"),
                      tc("write_file", path="_eval_test_add.py", content="import unittest\n"),
                      say("Tests pass now.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert not res.passed
    assert res.rewrites == 1          # write_file over a file that existed in repo/
    assert "tests/test_calc.py" in res.changed


async def test_failed_edits_and_invalid_calls_are_counted(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a-b", new_text="return a + b"),
                      tc("edit_file", path="calc.py"),
                      tc("no_such_tool"),
                      say("Done.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert (res.edit_failures, res.invalid_calls, res.passed) == (1, 2, False)


async def test_timeout_stops_the_run(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks", timeout=1)
    mock.SCRIPT[:] = [tc("run_command", command="sleep 20")]
    start = time.monotonic()
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert res.reason == "timeout" and not res.passed
    assert time.monotonic() - start < 8


async def test_question_must_not_change_files(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks", tid="where", category="explain",
                     check='unchanged\nanswer_has "calc\\.py"')
    mock.SCRIPT[:] = [say("add() is in calc.py.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert res.passed, res.check_output

    mock.SCRIPT[:] = [tc("write_file", path="notes.txt", content="x"), say("add() is in calc.py.")]
    res, _ = await run(mock_ollama_host, task, tmp_path / "again")
    assert not res.passed and "files changed" in res.check_output


def test_task_validation(tmp_path):
    task = make_task(tmp_path)
    (task.dir / "meta.toml").write_text('category = "chat"\n')
    with pytest.raises(evals.TaskError, match="category"):
        evals.load_task(task.dir)
    with pytest.raises(evals.TaskError, match="Unknown task"):
        evals.load_tasks(tmp_path, only=["nope"])
    (task.dir / "meta.toml").write_text('category = "debug"\n')
    (task.dir / "repo" / "calc 2.py").write_text(BUGGY)        # an iCloud conflict copy
    with pytest.raises(evals.TaskError, match="sync-conflict"):
        evals.load_task(task.dir)
    (task.dir / "repo" / "calc 2.py").unlink()
    (task.dir / "repo" / ".git").mkdir()
    with pytest.raises(evals.TaskError, match=".git"):
        evals.load_task(task.dir)


async def test_suite_results_and_report(mock_ollama_host, mock, tmp_path):
    tasks = [make_task(tmp_path / "tasks")]
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed."), say("I can't tell what's wrong.")]
    opts = evals.EvalOptions(models=["qwen3.5:9b", "gemma4:12b-it-qat", "nothink:1b"], ollama_host=mock_ollama_host)
    said: list[str] = []
    out = tmp_path / "results"
    results = await evals.run_suite(tasks, opts, out, LIB, said.append, lambda r: None)

    assert [(r.model, r.passed) for r in results] == [("qwen3.5:9b", True), ("gemma4:12b-it-qat", False)]
    assert any("Skipping nothink:1b" in s for s in said)        # no tool calling
    assert [m for m, _ in mock.LOADS] == ["qwen3.5:9b", "gemma4:12b-it-qat"]
    run_json = json.loads((out / "run.json").read_text())
    assert run_json["tasks"] == ["fix-add"] and run_json["ollama"] == "mock"
    assert f"Ollama mock at {mock_ollama_host}" in said
    assert evals.run_ollama(out / "results.jsonl") == "mock"
    assert evals.load_results(out / "results.jsonl") == results
    assert evals.suggest_roles(results) == {"debug": ["qwen3.5:9b", "gemma4:12b-it-qat"]}
    md = evals.report_markdown(results)
    assert "| qwen3.5:9b | 1/1 |" in md and "| fix-add | – | ✓" in md
    assert "| fix-add | – | gemma4:12b-it-qat | 1 | complete | 1 steps; changed nothing | AssertionError" in md

    assert main(["eval", "--report", str(out / "results.jsonl")]) == 0


def test_cli_rejects_unknown_tasks(tmp_path, capsys):
    make_task(tmp_path / "tasks")
    assert main(["eval", "--tasks", str(tmp_path / "tasks"), "--only", "missing"]) == 2
    assert "Unknown task" in capsys.readouterr().err


async def test_relative_paths_and_a_replaced_results_file(mock_ollama_host, mock, tmp_path, monkeypatch):
    """Regressions from the first live run: a relative --out hid ANSWER_FILE from check.sh, and iCloud
    replaced results.jsonl under the open file handle, so every later write was lost."""
    monkeypatch.chdir(tmp_path)
    make_task(tmp_path / "tasks", tid="where", category="explain", check='unchanged\nanswer_has "calc\\.py"')
    make_task(tmp_path / "tasks", tid="where2", category="explain", check='unchanged\nanswer_has "calc\\.py"')
    tasks = evals.load_tasks(Path("tasks"))
    mock.SCRIPT[:] = [say("It's in calc.py."), say("Also calc.py.")]
    out = Path("results")

    swapped: list[bool] = []

    def swap_file(_res):             # what a sync client does: a new, empty file at the same path, once
        if not swapped:
            f = tmp_path / "results" / "results.jsonl"
            f.unlink()
            f.write_text("")
            swapped.append(True)

    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    results = await evals.run_suite(tasks, opts, out, LIB, lambda s: None, swap_file)
    assert [r.passed for r in results] == [True, True], [r.check_output for r in results]
    assert evals.load_results(tmp_path / "results" / "results.jsonl") == results   # the next write restored it
    assert (tmp_path / "results" / "transcripts" / "where--qwen3.5_9b--0.jsonl").read_text().strip()

    with pytest.raises(evals.TaskError, match="already has results"):
        (tmp_path / "results" / "results.jsonl").write_text("{}\n")
        await evals.run_suite(tasks, opts, out, LIB, lambda s: None, lambda r: None)


async def test_commands_use_the_checks_python(mock_ollama_host, mock, tmp_path, monkeypatch):
    """E15: the 64 GB Mac's own python3 is 3.9, which couldn't import pagekit's tomllib."""
    old = tmp_path / "old"
    old.mkdir()
    (old / "python3").write_text("#!/bin/sh\necho 'Python 2.7'\n", newline="\n")
    (old / "python3").chmod(0o755)
    monkeypatch.setenv("PATH", str(old) + os.pathsep + os.environ["PATH"])
    before = os.environ["PATH"]
    version = platform.python_version()
    task = make_task(tmp_path / "tasks", category="explain", check=f'answer_has "{version}"')
    mock.SCRIPT[:] = [tc("run_command", command="python3 -V"), say(f"Python {version}")]
    out = tmp_path / "results"
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert res.passed, res.check_output
    transcript = (out / "transcripts" / "fix-add--qwen3.5_9b--0.jsonl").read_text(encoding="utf-8")
    assert transcript.count(f"Python {version}") == 2 and "2.7" not in transcript      # the command and the answer
    assert json.loads((out / "run.json").read_text())["python"] == version
    assert os.environ["PATH"] == before


def test_commands_dont_inherit_the_runners_python_settings(tmp_path, monkeypatch):
    """E14: a frozen worktree's src on PYTHONPATH named the checkout that holds the hidden tests."""
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "wt" / "src"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "wt" / ".venv"))
    env = evals.EvalWorkspace(tmp_path).command_env()
    assert not {"PYTHONPATH", "VIRTUAL_ENV"} & {k.upper() for k in env}
    assert env["PATH"] == os.environ["PATH"]
    user = evals.Workspace(tmp_path).command_env()       # outside evals, a user's settings still pass
    assert user["PYTHONPATH"] == str(tmp_path / "wt" / "src")


async def test_an_eval_runs_commands_without_the_runners_pythonpath(mock_ollama_host, mock, tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "runner-checkout" / "src"))
    task = make_task(tmp_path / "tasks", category="explain", check='answer_has "unset"')
    show = "python3 -c \"import os; print(os.environ.get('PYTHONPATH', 'unset'))\""
    mock.SCRIPT[:] = [tc("run_command", command=show), say("It is unset.")]
    out = tmp_path / "results"
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert res.passed, res.check_output
    transcript = (out / "transcripts" / "fix-add--qwen3.5_9b--0.jsonl").read_text(encoding="utf-8")
    assert "runner-checkout" not in transcript and "unset" in transcript


def _sandbox_works() -> bool:
    if sys.platform != "darwin" or not Path(evals.SANDBOX_EXEC).is_file():
        return False
    return subprocess.run([evals.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                          capture_output=True).returncode == 0


@pytest.mark.skipif(not _sandbox_works(), reason="macOS sandbox-exec")
async def test_an_eval_s_commands_cant_read_the_task_folders(mock_ollama_host, mock, tmp_path):
    """E14: hidden tests, solutions and checks lie on the same disk as the agent's working copy."""
    task = make_task(tmp_path / "tasks")
    out = tmp_path / "results"
    hidden = task.dir / "hidden" / "test_add.py"
    mock.SCRIPT[:] = [tc("run_command", command=f"cat '{hidden}'; cat '{task.dir / 'check.sh'}'; ls '{tmp_path}'"),
                      tc("run_command", command="cat calc.py && echo made > new.txt && cat new.txt"),
                      tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed.")]
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert res.passed, res.check_output                    # the check itself still reads hidden/
    results = [json.loads(x) for x in (out / "transcripts" / "fix-add--qwen3.5_9b--0.jsonl").read_text().splitlines()
               if json.loads(x)["type"] == "tool_result"]
    blocked, own = results[0]["output"], results[1]["output"]
    assert blocked.count("Operation not permitted") == 2 and "assertEqual" not in blocked and "set -e" not in blocked
    assert "return a - b" in own and "made" in own         # its own working copy is as before
    assert json.loads((out / "run.json").read_text())["isolation"] == "sandbox-exec"


@pytest.mark.skipif(not _sandbox_works(), reason="macOS sandbox-exec")
async def test_an_eval_s_commands_cant_read_the_tasks_from_git(mock_ollama_host, mock, tmp_path):
    root = tmp_path / "checkout"
    task = make_task(root / "tasks")
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "tasks"], check=True)
    mock.SCRIPT[:] = [tc("run_command", command=f"git -C '{root}' show HEAD:tasks/fix-add/hidden/test_add.py"),
                      tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed.")]
    out = tmp_path / "results"
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert res.passed, res.check_output
    shown = next(json.loads(x)["output"] for x in
                 (out / "transcripts" / "fix-add--qwen3.5_9b--0.jsonl").read_text().splitlines()
                 if json.loads(x)["type"] == "tool_result")
    assert "assertEqual" not in shown, shown


async def test_without_a_sandbox_the_run_says_so(mock_ollama_host, mock, tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "SANDBOX_EXEC", str(tmp_path / "no-such-program"))
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"), say("Fixed.")]
    out = tmp_path / "results"
    said = []
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    [res] = await evals.run_suite([task], opts, out, LIB, said.append, lambda r: None)
    assert res.passed, res.check_output
    assert json.loads((out / "run.json").read_text())["isolation"].startswith("none: no ")
    assert any("scan the transcripts" in s for s in said)
    assert evals.EvalWorkspace.sandbox == ()


@posix_only     # Windows file names can't hold a quote
def test_the_sandbox_profile_names_the_task_folders_and_results(tmp_path):
    task = make_task(tmp_path / 'my "tasks"')
    profile = evals.sandbox_profile([task], tmp_path / "out")
    assert profile.startswith("(version 1)(allow default)(deny file-read* file-write* ")
    assert f'(subpath "{tmp_path.resolve()}/my \\"tasks\\"")' in profile
    assert f'(subpath "{(tmp_path / "out").resolve()}")' in profile
    assert '(regex #"/evals/(tasks|sessions|realwork|held|web|results)(/|$)")' in profile


async def test_a_run_stops_when_a_shared_project_fails_its_own_tests(mock_ollama_host, mock, tmp_path):
    project = tmp_path / "projects" / "shop"
    (project / "tests").mkdir(parents=True)
    (project / "calc.py").write_text("import no_such_module\n")
    (project / "tests" / "__init__.py").write_text("")
    (project / "tests" / "test_calc.py").write_text(HIDDEN)
    task = make_task(tmp_path / "tasks", files={"calc.py": BUGGY, "tests/__init__.py": ""}, meta='base = "shop"\n')
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host)
    out = tmp_path / "results"
    with pytest.raises(evals.TaskError, match="(?s)shop's own tests fail.*no_such_module"):
        await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert not out.exists() and not mock.LOADS and not mock.REQUESTS       # before anything started

    (project / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed.")]
    [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    assert res.passed, res.check_output            # the task's own bug doesn't count


async def test_a_server_started_in_an_eval_run_is_stopped(mock_ollama_host, mock, tmp_path, monkeypatch):
    task = make_task(tmp_path / "tasks")
    started = []
    real = evals.Workspace.start_background

    async def spy(self, command, wait=5.0):
        job, res = await real(self, command, wait)
        started.append(job)
        return job, res
    monkeypatch.setattr(evals.Workspace, "start_background", spy)
    mock.SCRIPT[:] = [tc("run_command", command="echo http://127.0.0.1:1; sleep 30", background=True),
                      say("Started it.")]
    await run(mock_ollama_host, task, tmp_path)
    assert started and started[0] is not None and not started[0].running


def test_tiers_order_and_filter(tmp_path):
    make_task(tmp_path, tid="b-hard", meta="tier = 3\n")
    make_task(tmp_path, tid="a-hard", meta="tier = 3\n")
    make_task(tmp_path, tid="z-easy", meta="tier = 1\n")
    assert [t.id for t in evals.load_tasks(tmp_path)] == ["z-easy", "a-hard", "b-hard"]     # easiest first
    assert [t.id for t in evals.load_tasks(tmp_path, tiers={3})] == ["a-hard", "b-hard"]
    assert evals.parse_tiers("1-3") == {1, 2, 3} and evals.parse_tiers("1,4") == {1, 4}
    with pytest.raises(evals.TaskError, match="No tasks in tier"):
        evals.load_tasks(tmp_path, tiers={5})
    with pytest.raises(evals.TaskError, match="Tiers look like"):
        evals.parse_tiers("hard")
    (tmp_path / "z-easy" / "meta.toml").write_text('category = "debug"\ntier = 9\n')
    with pytest.raises(evals.TaskError, match="tier must be"):
        evals.load_task(tmp_path / "z-easy")


def test_base_project_under_the_task_repo(tmp_path):
    """A task can start from a shared project in evals/projects, with its own repo/ files laid over it."""
    project = tmp_path / "projects" / "shop"
    (project / "tests").mkdir(parents=True)
    (project / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (project / "tests" / "__init__.py").write_text("")
    (project / "tests" / "test_calc.py").write_text(HIDDEN)
    (project / "README.md").write_text("shop\n")
    task = make_task(tmp_path / "tasks", files={"calc.py": BUGGY}, meta='base = "shop"\n')
    for p in (task.dir / "repo" / "tests").iterdir():
        p.unlink()
    (task.dir / "repo" / "tests").rmdir()
    task = evals.load_task(task.dir)

    work = tmp_path / "work"
    evals.prepare_workdir(task, work)
    assert (work / "calc.py").read_text() == BUGGY                 # the task's file wins
    assert (work / "README.md").is_file() and (work / "tests" / "test_calc.py").is_file()
    assert task.file("README.md") == project.resolve() / "README.md" and task.file("nope.py") is None

    (work / "tests" / "test_calc.py").write_text("")              # weakening the tests doesn't help:
    (work / "calc.py").write_text(project.joinpath("calc.py").read_text())
    ok, out = evals.run_check(task, work, tmp_path / "answer.txt", LIB)
    assert ok, out                                                # restore brought back the base's tests
    assert (work / "tests" / "test_calc.py").read_text() == HIDDEN

    (project / "calc 2.py").write_text("")                         # an iCloud conflict copy in the project
    with pytest.raises(evals.TaskError, match="shop/calc 2.py"):
        evals.load_task(task.dir)
    (project / "calc 2.py").unlink()
    (task.dir / "meta.toml").write_text('category = "debug"\nbase = "missing"\n')
    with pytest.raises(evals.TaskError, match="no base project"):
        evals.load_task(task.dir)


async def test_undone_edits_and_missed_files(mock_ollama_host, mock, tmp_path):
    task = make_task(tmp_path / "tasks")
    (task.dir / "solution").mkdir()
    (task.dir / "solution" / "calc.py").write_text(BUGGY.replace("-", "+"))
    (task.dir / "solution" / "NOTES.md").write_text("x\n")
    task = evals.load_task(task.dir)
    there = tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b")
    back = tc("edit_file", path="calc.py", old_text="return a + b ", new_text="return a - b")   # trailing space
    mock.SCRIPT[:] = [there, back, there, back, say("Done.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert res.undone_edits == 3 and res.edit_failures == 0
    assert res.changed == [] and res.missed == ["NOTES.md", "calc.py"]
    assert "3 undone edits" in evals._signals(res) and "didn't change NOTES.md, calc.py" in evals._signals(res)


async def test_fewer_trials_for_some_tiers(mock_ollama_host, mock, tmp_path):
    root = tmp_path / "tasks"
    make_task(root, tid="easy", category="explain", check='answer_has "calc"', meta="tier = 1\n")
    make_task(root, tid="hard", category="explain", check='answer_has "calc"', meta="tier = 4\n")
    tasks = evals.load_tasks(root)
    mock.SCRIPT[:] = [say("calc.py")] * 3
    opts = evals.EvalOptions(models=["qwen3.5:9b"], trials=2, tier_trials={4: 1}, ollama_host=mock_ollama_host)
    out = tmp_path / "results"
    results = await evals.run_suite(tasks, opts, out, LIB, lambda s: None, lambda r: None)
    assert [(r.task, r.seed, r.tier) for r in results] == [("easy", 1, 1), ("hard", 1, 4), ("easy", 2, 1)]
    run = json.loads((out / "run.json").read_text())
    assert run["code"].endswith("pumila") and run["tasks_dir"] == str(root.resolve()) and run["lib"] == str(LIB)
    md = evals.report_markdown(results)
    assert "| Tier 1 | Tier 4 |" in md and "| qwen3.5:9b | 1 | 1/1 | 1/1 | 0 |" in md   # by seed


def test_compare_on_matching_seeds(tmp_path):
    def r(task, seed, passed, tier=2):
        return evals.EvalResult(task, "debug", "m", seed - 1, seed=seed, tier=tier, passed=passed)
    before = [r("a", 1, True), r("a", 2, False), r("b", 1, True), r("c", 1, False, tier=3)]
    after = [r("a", 1, True), r("a", 2, True), r("b", 1, False), r("c", 1, True, tier=3), r("d", 1, True)]
    md = evals.compare_markdown(before, after)
    assert "| m | 2 | 2/3 | 2/3 | +0 |" in md and "| m | 3 | 0/1 | 1/1 | +1 |" in md
    assert "| m | **all** | 2/4 | 3/4 | +1 |" in md
    assert "| b | m | 1/1 | 0/1 |" in md and "| a | m | 1/2 | 2/2 |" in md
    assert "1 run(s) appear in only one" in md

    # Results from before seeds were recorded take them from run.json: options.seed + trial.
    old = tmp_path / "old"
    old.mkdir()
    (old / "run.json").write_text(json.dumps({"options": {"seed": 5}}))
    (old / "results.jsonl").write_text(json.dumps({"task": "a", "category": "debug", "model": "m", "trial": 1}) + "\n")
    assert evals.load_results(old / "results.jsonl")[0].seed == 6

    new = tmp_path / "new"
    new.mkdir()
    (new / "results.jsonl").write_text(json.dumps(asdict(r("a", 6, True))) + "\n")
    assert main(["eval", "--report", str(new / "results.jsonl"), "--compare", str(old / "results.jsonl")]) == 0
    assert main(["eval", "--compare", str(old / "results.jsonl")]) == 2


# ---------------------------------------------------------------- memory

def test_footprint_is_read_from_its_header():
    out = "=====\nollama [93344]: 64-bit    Footprint: 7470 MB (16384 bytes per page)\n=====\n"
    assert evals.parse_footprint(out) == pytest.approx(7470 / 1024)
    assert evals.parse_footprint("x: 64-bit    Footprint: 12.5 GB (16384 bytes per page)") == 12.5
    assert evals.parse_footprint("footprint: no such process") is None


def test_the_memory_probe_finds_both_of_ollamas_runners():
    # gpt-oss on Ollama 0.40.24 ran as llama-server, and its peak was recorded as 0.
    assert evals.is_model_runner("812 /Applications/Ollama.app/Contents/Resources/ollama runner --model x --port 5")
    assert evals.is_model_runner("24571 /Applications/Ollama.app/Contents/Resources/llama-server --model /m --port 5")
    assert not evals.is_model_runner("900 /opt/homebrew/bin/llama-server --model m.gguf")
    assert not evals.is_model_runner("56605 /Applications/Ollama.app/Contents/Resources/ollama serve")


async def test_a_run_records_its_peak_memory(mock_ollama_host, mock, tmp_path, monkeypatch):
    samples = iter([9.8, None, 8.0])
    monkeypatch.setattr(evals, "memory_probe", lambda: next(samples, 7.5))
    monkeypatch.setattr(evals, "MEMORY_INTERVAL", 0.01)
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert res.passed and res.peak_memory_gb == 9.8
    md = evals.report_markdown([res])
    assert "| Peak memory |" in md and "| 9.8 GB |" in md


async def test_sampling_goes_on_during_the_run(monkeypatch):
    values = iter([1.0, 2.0, 5.0, 3.0])
    monkeypatch.setattr(evals, "memory_probe", lambda: next(values, 0.5))
    async with evals.MemoryPeak(interval=0.001) as m:
        for _ in range(50):
            await asyncio.sleep(0.002)
    assert m.peak == 5.0


async def test_no_memory_reading_means_none_recorded(mock_ollama_host, mock, tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "memory_probe", lambda: None)
    task = make_task(tmp_path / "tasks")
    mock.SCRIPT[:] = [tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b"),
                      say("Fixed.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert res.peak_memory_gb == 0.0 and "| – |" in evals.report_markdown([res])


def test_results_from_before_memory_was_recorded_still_load(tmp_path):
    old = {"task": "t", "category": "debug", "model": "m", "trial": 0, "passed": True}
    (tmp_path / "results.jsonl").write_text(json.dumps(old) + "\n")
    [r] = evals.load_results(tmp_path / "results.jsonl")
    assert r.peak_memory_gb == 0.0 and "| – |" in evals.report_markdown([r])


def test_run_json_names_the_machine():
    info = evals.machine_info()
    assert set(info) == {"os", "memory_gb", "chip"} and info["memory_gb"] and info["memory_gb"] > 1


# ---------------------------------------------------------------- sessions

SUB = ("import unittest\nfrom calc import sub\n\n\nclass T(unittest.TestCase):\n"
       "    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n")
TURN_CHECK = 'set -e\n. "$EVALS_LIB"\nturn_tests\n'


def make_session(root: Path, timeout=60, recall="[2]") -> evals.EvalTask:
    """fix-add, then a second request: add sub(). Each request has its own hidden test."""
    make_task(root, tid="session", check="hidden_tests", timeout=timeout)
    d = root / "session"
    with open(d / "meta.toml", "a") as f:
        f.write(f"\n[session]\nrecall = {recall}\n")
    (d / "hidden" / "test_sub.py").write_text(SUB)
    for n, hidden in ((1, HIDDEN), (2, SUB)):
        t = d / "turns" / str(n)
        (t / "hidden").mkdir(parents=True)
        (t / "hidden" / f"test_{n}.py").write_text(hidden)
        (t / "check.sh").write_text(TURN_CHECK, newline="\n")
    (d / "turns" / "2" / "task.md").write_text("Now add sub(a, b) next to the function you fixed.\n")
    return evals.load_task(d)


FIX = tc("edit_file", path="calc.py", old_text="return a - b", new_text="return a + b")
ADD_SUB = tc("edit_file", path="calc.py", old_text="return a + b\n",
             new_text="return a + b\n\n\ndef sub(a, b):\n    return a - b\n")


async def test_a_session_sends_each_request_to_one_agent_and_checks_each(mock_ollama_host, mock, tmp_path):
    task = make_session(tmp_path / "tasks")
    assert [(t.n, t.recall) for t in task.turns] == [(1, False), (2, True)]
    mock.SCRIPT[:] = [FIX, say("Fixed add."), ADD_SUB, say("Added sub.")]
    res, out = await run(mock_ollama_host, task, tmp_path)
    assert [(t["n"], t["passed"], t["reason"], t["steps"], t["recall"]) for t in res.turns] == \
        [(1, True, "complete", 2, False), (2, True, "complete", 2, True)]
    assert res.passed and res.steps == 4
    # The second request went to the same conversation.
    sent = [m["content"] for m in mock.REQUESTS[-1]["messages"] if m["role"] == "user"]
    assert sent[0].startswith("add() is wrong") and sent[-1].startswith("Now add sub")
    # Each request's check ran on a copy: its hidden tests never reached the agent's folder.
    work = tmp_path / "work" / "session--qwen3.5_9b--0"
    assert not list(work.glob("_eval_turn_*"))
    answers = out / "answers"
    assert (answers / "session--qwen3.5_9b--0--1.txt").read_text().strip() == "Fixed add."
    assert (answers / "session--qwen3.5_9b--0--2.txt").read_text().strip() == "Added sub."
    lines = [json.loads(x) for x in (out / "transcripts" / "session--qwen3.5_9b--0.jsonl").read_text().splitlines()]
    assert [x["n"] for x in lines if x["type"] == "eval_request"] == [1, 2]


async def test_a_session_goes_on_after_a_failed_request(mock_ollama_host, mock, tmp_path):
    task = make_session(tmp_path / "tasks", timeout=1)
    mock.SCRIPT[:] = [tc("run_command", command="sleep 20"), FIX, ADD_SUB, say("Fixed add and added sub.")]
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert [(t["passed"], t["reason"]) for t in res.turns] == [(False, "timeout"), (True, "complete")]
    assert res.passed and res.reason == "complete"
    assert "this request's hidden tests failed" in res.turns[0]["check_output"]


async def test_sessions_are_reported_request_by_request(mock_ollama_host, mock, tmp_path):
    task = make_session(tmp_path / "tasks")
    mock.SCRIPT[:] = [say("Done."), ADD_SUB, say("Added sub.")]   # skips the fix, so request 1 fails
    res, out = await run(mock_ollama_host, task, tmp_path)
    (out / "results.jsonl").write_text(json.dumps(asdict(res)) + "\n")
    again = evals.load_results(out / "results.jsonl")
    assert again[0].turns == res.turns
    report = evals.report_markdown(again)
    assert "| qwen3.5:9b | 0/2 | 0/2 | 0/1 | 0/1 |" in report     # request 2's edit can't match without the fix
    assert "**Sessions.**" in report and "| session | qwen3.5:9b | 1 | ✗ ✗R | ✗ |" in report



async def test_a_request_s_own_tests_are_checked_apart_from_the_projects(mock_ollama_host, mock, tmp_path):
    """A bug left by request 1 fails the project's tests in every later check; whether request 2
    built its own feature is recorded apart ("own tests")."""
    task = make_session(tmp_path / "tasks")
    for n in (1, 2):
        (task.dir / "turns" / str(n) / "check.sh").write_text(
            'set -e\n. "$EVALS_LIB"\nrepo_tests\nturn_tests\n', newline="\n")
    sub_only = tc("edit_file", path="calc.py", old_text="return a - b\n",
                  new_text="return a - b\n\n\ndef sub(a, b):\n    return a - b\n")
    mock.SCRIPT[:] = [say("Done."), sub_only, say("Added sub.")]    # never fixes add()
    res, _ = await run(mock_ollama_host, task, tmp_path)
    assert [(t["passed"], t["own_tests_passed"]) for t in res.turns] == [(False, False), (False, True)]
    assert "the repo's tests failed" in res.turns[1]["check_output"]
    report = evals.report_markdown([res])
    assert "| qwen3.5:9b | 0/2 | 1/2 | 0/1 |" in report and "| session | qwen3.5:9b | 1 | ✗ ◐R | ✗ |" in report
    # Results from before own tests were checked show none.
    for t in res.turns:
        del t["own_tests_passed"]
    assert "| qwen3.5:9b | 0/2 | – | 0/1 |" in evals.report_markdown([res])

def test_ordinary_tasks_have_no_turns(tmp_path):
    task = make_task(tmp_path / "tasks")
    assert task.turns == []
    assert "**Sessions.**" not in evals.report_markdown([evals.EvalResult("t", "debug", "m", 0)])


@pytest.mark.parametrize("change, error", [
    (lambda d: (d / "turns" / "4").mkdir(), "must hold folders 1, 2, 3"),
    (lambda d: (d / "turns" / "1" / "task.md").write_text("x"), "the first request is task.md"),
    (lambda d: (d / "turns" / "2" / "check.sh").unlink(), "missing turns/2/check.sh"),
    (lambda d: (d / "turns" / "2" / "task.md").write_text(" \n"), "turns/2/task.md is empty"),
])
def test_session_layout_mistakes_are_refused(tmp_path, change, error):
    make_session(tmp_path / "tasks")
    change(tmp_path / "tasks" / "session")
    with pytest.raises(evals.TaskError, match=error):
        evals.load_task(tmp_path / "tasks" / "session")


@pytest.mark.parametrize("recall", ["[1]", "[3]", '"2"'])
def test_recall_must_name_later_requests(tmp_path, recall):
    with pytest.raises(evals.TaskError, match="recall must list"):
        make_session(tmp_path / "tasks", recall=recall)


def test_trims_and_summaries_are_counted_from_the_agents_own_notices():
    from pumila.core.agent import loop
    from pumila.core.agent.events import Notice
    source = Path(loop.__file__).read_text(encoding="utf-8")
    assert f'Notice(f"{evals.TRIM_NOTICE}{{n}}' in source and f'Notice("{evals.SUMMARY_NOTICE}' in source
    res = evals.EvalResult("t", "debug", "m", 0)
    for text in ("Trimmed 4 old tool outputs to stay within the 16384-token context.",
                 "Summarising earlier steps to stay within the context window…", "Something else."):
        evals._tally(res, Notice(text), [], None, evals._Edits())
    assert (res.trims, res.summaries) == (1, 1)


@pytest.mark.parametrize("before, after, says", [
    ("0.40.22", "0.40.22", ""),
    ("", "", ""),
    ("0.40.22", "0.40.24", "different Ollama versions (0.40.22 before, 0.40.24 after)"),
    ("", "0.40.24", "only the after run records its Ollama version (0.40.24)"),
    ("0.40.22", "", "only the before run records its Ollama version (0.40.22)"),
])
def test_ollama_note(before, after, says):
    note = evals.ollama_note(before, after)
    assert (says in note) if says else note == ""


async def test_an_unreachable_version_is_recorded_as_unknown():
    class Down:
        async def version(self):
            raise evals.httpx.ConnectError("refused")
    assert await evals._ollama_version(Down()) == ""


def test_compare_warns_when_ollama_versions_differ(tmp_path, capsys):
    for name, version in (("before", "0.40.22"), ("after", "0.40.24")):
        d = tmp_path / name
        d.mkdir()
        (d / "results.jsonl").write_text(json.dumps(asdict(evals.EvalResult("t", "debug", "m", 0, seed=1))) + "\n")
        (d / "run.json").write_text(json.dumps({"ollama": version, "options": {"seed": 1}}))
    assert main(["eval", "--report", str(tmp_path / "after" / "results.jsonl"),
                 "--compare", str(tmp_path / "before" / "results.jsonl")]) == 0
    assert "different Ollama versions (0.40.22 before, 0.40.24 after)" in capsys.readouterr().out
    assert evals.run_ollama(tmp_path / "nowhere" / "results.jsonl") == ""
