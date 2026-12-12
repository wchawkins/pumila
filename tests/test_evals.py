"""The eval runner, driven by scripted turns from the fake Ollama."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from smolcoder import evals
from smolcoder.cli.main import main
from smolcoder.core.config import Config
from smolcoder.core.llm import OllamaBackend
from smolcoder.core.models import ModelManager

LIB = Path(__file__).resolve().parent.parent / "evals" / "lib.sh"
BUGGY = "def add(a, b):\n    return a - b\n"
HIDDEN = ("import unittest\nfrom calc import add\n\n\nclass T(unittest.TestCase):\n"
          "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n")


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


def say(text):
    return [{"content": text}]


def make_task(root: Path, tid="fix-add", category="debug", check="restore tests\nhidden_tests",
              timeout=60, files=None) -> evals.EvalTask:
    d = root / tid
    (d / "repo" / "tests").mkdir(parents=True)
    (d / "hidden").mkdir()
    files = files or {"calc.py": BUGGY, "tests/__init__.py": "",
                      "tests/test_calc.py": HIDDEN.replace("class T", "class Visible")}
    for rel, text in files.items():
        (d / "repo" / rel).write_text(text)
    (d / "hidden" / "test_add.py").write_text(HIDDEN)
    (d / "task.md").write_text("add() is wrong; fix it.\n")
    (d / "meta.toml").write_text(f'category = "{category}"\ntimeout = {timeout}\n')
    (d / "check.sh").write_text(f'set -e\n. "$EVALS_LIB"\n{check}\n')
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
    assert json.loads((out / "run.json").read_text())["tasks"] == ["fix-add"]
    assert evals.load_results(out / "results.jsonl") == results
    assert evals.suggest_roles(results) == {"debug": ["qwen3.5:9b", "gemma4:12b-it-qat"]}
    md = evals.report_markdown(results)
    assert "| qwen3.5:9b | 1/1 |" in md and "| fix-add | ✓" in md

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
