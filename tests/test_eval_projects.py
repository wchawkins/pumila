"""Tasks that start from a real project ([source] in meta.toml): fetch, runs, checks, quality fields.

The "real project" is a git repo made here, fetched through a file:// URL: no network, no GPU."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pumila import evals
from pumila.core.config import Config
from pumila.core.llm import OllamaBackend
from pumila.core.models import ModelManager

LIB = Path(__file__).resolve().parent.parent / "evals" / "lib.sh"
BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
FIX_TEST = ("import unittest\n\nfrom pkg.mod import add\n\n\nclass T(unittest.TestCase):\n"
            "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n")
CHECK = ('set -e\nmkdir -p tests\ncp "$SOLUTION_DIR/tests/test_add.py" tests/test_add.py\n'
         '"$PYTHON" -m unittest -q tests.test_add\n')


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


def say(text):
    return [{"content": text}]


def git(cwd: Path, *args: str) -> str:
    return subprocess.run([*evals.GIT, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project with a bug (commit) and the commit that fixed it (fix), and a task that starts from it."""
    monkeypatch.setenv("PUMILA_EVAL_CACHE", str(tmp_path / "cache"))
    src = tmp_path / "upstream"
    for rel, text in {"pkg/__init__.py": "", "pkg/mod.py": BUGGY, "tests/__init__.py": "",
                      "README.md": "A project.\n", "old.txt": "going away\n"}.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text, newline="\n")
    git(src, "init", "-q")
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", "bug")
    commit = git(src, "rev-parse", "HEAD")
    (src / "pkg" / "mod.py").write_text(FIXED, newline="\n")
    (src / "tests" / "test_add.py").write_text(FIX_TEST, newline="\n")
    (src / "old.txt").unlink()
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", "fix")
    fix = git(src, "rev-parse", "HEAD")

    d = tmp_path / "tasks" / "real-add"
    d.mkdir(parents=True)
    (d / "task.md").write_text("add() subtracts. Fix it.\n")
    (d / "meta.toml").write_text(
        f'category = "debug"\ntier = 2\ntimeout = 60\n\n[source]\nurl = "{src.as_uri()}"\n'
        f'commit = "{commit}"\nfix = "{fix}"\ntests = ["tests/test_add.py"]\n')
    (d / "check.sh").write_text(CHECK, newline="\n")
    return evals.load_task(d), commit, fix


def test_fetch_exports_the_tree_and_the_fix(project):
    task, _commit, _fix = project
    assert evals.fetch_project(task, lambda _: None)
    src = task.source
    assert (src.tree / "pkg" / "mod.py").read_text() == BUGGY
    assert not (src.tree / ".git").exists() and not (src.cache / "clone").exists()
    assert (src.solution / "pkg" / "mod.py").read_text() == FIXED
    assert (src.solution / "tests" / "test_add.py").is_file()
    assert task.deleted_files() == ["old.txt"]
    assert task.solution_files() == ["old.txt", "pkg/mod.py"]     # the hidden test is the check's, not the agent's
    assert src.python.is_file() and src.ready()
    assert not evals.fetch_project(task, lambda _: None)            # already there: nothing to do


def test_a_run_needs_a_fetch_first(project, tmp_path):
    task, _, _ = project
    with pytest.raises(evals.TaskError, match="--fetch"):
        evals.prepare_workdir(task, tmp_path / "work")


def test_the_check_fails_untouched_and_passes_with_the_fix(project, tmp_path):
    task, _commit, fix = project
    evals.fetch_project(task, lambda _: None)
    work = tmp_path / "work"
    evals.prepare_workdir(task, work)
    # The working copy has one commit of its own; the fix is nowhere in its history.
    assert git(work, "rev-list", "--count", "HEAD") == "1"
    assert subprocess.run([*evals.GIT, "cat-file", "-e", f"{fix}^{{commit}}"], cwd=work,
                          capture_output=True).returncode != 0
    answer = tmp_path / "answer.txt"
    answer.write_text("")
    ok, out = evals.run_check(task, work, answer, LIB)
    assert not ok, out
    evals.apply_solution(task, work)
    assert not (work / "old.txt").exists()
    ok, out = evals.run_check(task, work, answer, LIB)
    assert ok, out


async def test_commands_use_the_project_venv_and_import_the_working_copy(project, tmp_path):
    task, _, _ = project
    evals.fetch_project(task, lambda _: None)
    work = tmp_path / "work"
    evals.prepare_workdir(task, work)
    space = evals.ProjectWorkspace(work, task.source)
    res = await space.run('python -c "import sys, pkg.mod; print(sys.prefix); print(pkg.mod.__file__)"')
    prefix, module = res.output.strip().splitlines()[-2:]
    assert Path(prefix).resolve() == task.source.venv.resolve()
    assert Path(module).resolve().is_relative_to(work.resolve())


async def test_a_run_records_quality_fields(project, tmp_path, mock_ollama_host, mock, monkeypatch):
    task, _, _ = project
    evals.fetch_project(task, lambda _: None)
    monkeypatch.setattr(mock, "PROMPT_TOKENS", 1234)
    mock.SCRIPT[:] = [tc("edit_file", path="pkg/mod.py", old_text="return a - b", new_text="return a + b"),
                      tc("run_command", command="python -m unittest discover -s tests"),
                      say("Fixed.")]
    backend = OllamaBackend(mock_ollama_host)
    work_root = tmp_path / "runs"
    work_root.mkdir()
    res = await evals.run_one(task, "qwen3.5:9b", 0, backend, ModelManager(backend),
                              Config(mode="full-auto", seed=1), work_root, tmp_path / "out", LIB)
    assert res.passed, res.check_output
    assert (res.lines_changed, res.reference_lines) == (2, 3)      # the fix also deletes old.txt's one line
    assert res.missed == ["old.txt"] and res.extra_files == [] and res.tests_edited == []
    assert res.ran_tests and res.largest_prompt == 1234


def test_quality_fields_on_a_ladder_task(tmp_path):
    d = tmp_path / "fix-add"
    for rel, text in {"repo/calc.py": BUGGY, "repo/tests/test_calc.py": "import unittest\n",
                      "solution/calc.py": FIXED, "task.md": "Fix add().\n", "meta.toml": 'category = "debug"\n',
                      "check.sh": "exit 0\n"}.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    task = evals.load_task(d)
    work = tmp_path / "work"
    evals.prepare_workdir(task, work)
    (work / "calc.py").write_text(FIXED)
    (work / "tests" / "test_calc.py").write_text("")
    (work / "notes.md").write_text("one\ntwo\n")
    res = evals.EvalResult(task.id, "debug", "m", 0)
    res.changed = evals.changed_files(work)
    evals.measure_changes(task, work, res)
    assert res.lines_changed == 2 + 1 + 2 and res.reference_lines == 2
    assert res.extra_files == ["notes.md", "tests/test_calc.py"]
    assert res.tests_edited == ["tests/test_calc.py"]


@pytest.mark.parametrize("source, error", [
    ('url = "x"\ncommit = "abc"\nfix = "abc"\ntests = ["t.py"]', "40-character"),
    ('url = "x"\ncommit = "' + "a" * 40 + '"\nfix = "' + "b" * 40 + '"\ntests = []', "tests must list"),
    ('commit = "' + "a" * 40 + '"\nfix = "' + "b" * 40 + '"\ntests = ["t.py"]', "needs url"),
])
def test_source_validation(tmp_path, source, error):
    d = tmp_path / "bad"
    d.mkdir()
    (d / "task.md").write_text("x\n")
    (d / "check.sh").write_text("exit 0\n")
    (d / "meta.toml").write_text(f'category = "debug"\n\n[source]\n{source}\n')
    with pytest.raises(evals.TaskError, match=error):
        evals.load_task(d)


def test_results_from_before_quality_fields_still_load(tmp_path):
    f = tmp_path / "results.jsonl"
    f.write_text(json.dumps({"task": "t", "category": "debug", "model": "m", "trial": 0, "passed": True}) + "\n")
    [r] = evals.load_results(f)
    assert (r.lines_changed, r.extra_files, r.ran_tests, r.largest_prompt) == (0, [], False, 0)
    assert "Change size" not in evals.report_markdown([r])     # no section for results that can't fill it
    r.largest_prompt = 5000
    assert "5,000 tokens" in evals.report_markdown([r])
