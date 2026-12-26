"""The optional tools in evals: `--tools`, and the web suite's tasks (evals/web). The tasks whose checks open
a browser are skipped where none can be started."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from pumila import evals
from pumila.cli.main import main
from pumila.core.config import Config
from pumila.core.llm import OllamaBackend
from pumila.core.models import ModelManager
from pumila.core.tools import Workspace, web
from pumila.core.tools import browser as browser_module
from pumila.core.tools.browser import BrowserSession
from pumila.core.tools.builtin import ToolFailure
from tests.helpers import requires_bash
from tests.test_evals import LIB, _sandbox_works, make_task, say, tc

TASKS = {t.id: t for t in evals.load_tasks(LIB.parent / "web")}
SPEC = "https://tidemark.example/docs/tdx"


async def need_browser(tmp_path) -> None:
    session = BrowserSession(Workspace(tmp_path))
    try:
        await session.ensure()
    except (ToolFailure, ImportError) as e:
        pytest.skip(f"no browser here: {e}")
    finally:
        await session.close()


@pytest.mark.parametrize("task", TASKS.values(), ids=list(TASKS))
async def test_check_fails_at_start_and_passes_with_solution(task, tmp_path):
    if task.check_browser:
        await need_browser(tmp_path)
    answer = tmp_path / "answer.txt"
    answer.write_text("")
    evals.prepare_workdir(task, tmp_path / "start")
    ok, out = evals.run_check(task, tmp_path / "start", answer, LIB)
    assert not ok and "FAIL" in out, out
    assert "no browser" not in out and "didn't start" not in out
    evals.prepare_workdir(task, tmp_path / "solved")
    evals.apply_solution(task, tmp_path / "solved")
    ok, out = evals.run_check(task, tmp_path / "solved", answer, LIB)
    assert ok, out


async def test_hiding_an_item_with_the_hidden_attribute_doesnt_pass(tmp_path):
    """`hidden` loses to the row's own `display: flex`: the page has to be looked at."""
    await need_browser(tmp_path)
    task = TASKS["packing-hide-packed"]
    work = tmp_path / "work"
    evals.prepare_workdir(task, work)
    evals.apply_solution(task, work)
    app = work / "static" / "app.js"
    old = 'list.classList.toggle("hide-packed", hidePacked.checked)'
    code = app.read_text(encoding="utf-8")
    assert old in code
    app.write_text(code.replace(old, '{ for (const r of list.querySelectorAll(".packed")) '
                                     'r.hidden = hidePacked.checked; }'), encoding="utf-8")
    (tmp_path / "answer.txt").write_text("")
    ok, out = evals.run_check(task, work, tmp_path / "answer.txt", LIB)
    assert not ok and "with packed items hidden" in out, out


async def run(host, task, tmp_path, **tools):
    backend = OllamaBackend(host)
    base = Config(mode="full-auto", seed=1, **tools)
    (tmp_path / "work").mkdir()
    return await evals.run_one(task, "qwen3.5:9b", 0, backend, ModelManager(backend), base, tmp_path / "work",
                               tmp_path / "out", LIB)


def outputs(tmp_path) -> list[str]:
    [f] = (tmp_path / "out" / "transcripts").glob("*.jsonl")
    events = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
    assert not [e for e in events if e["type"] == "approval_request"]
    return [e["output"] for e in events if e["type"] == "tool_result"]


async def test_read_web_finds_only_the_tasks_pages(mock_ollama_host, mock, tmp_path, monkeypatch):
    async def lookup(host, port):
        raise AssertionError(f"looked up {host}")
    monkeypatch.setattr(web, "_lookup", lookup)
    real = web._get
    mock.SCRIPT[:] = [tc("read_web", url=SPEC), tc("read_web", url=f"{SPEC}/v2"), tc("read_web", url=f"{SPEC}/v3"),
                      tc("read_web", url="https://github.com/wchawkins/pumila"), say("Done.")]
    res = await run(mock_ollama_host, TASKS["tide-format-docs"], tmp_path, read_web=True)
    index, v2, v3, github = outputs(tmp_path)
    assert "https://tidemark.example/docs/tdx/validation" in index
    assert "whole number of millimetres" in v2
    assert "HTTP 404" in v3 and "no website at github.com" in github
    assert res.optional_tools == {"read_web": [4, 2]} and not res.passed
    assert web._get is real


@requires_bash
async def test_the_browser_tool_in_a_real_run(mock_ollama_host, mock, tmp_path):
    """The whole path: the server runs in the commands' sandbox (macOS), the browser outside it."""
    await need_browser(tmp_path)
    mock.SCRIPT[:] = [tc("run_command", command="PORT=8439 python3 server.py", background=True),
                      tc("browser", action="open", url="http://127.0.0.1:8439"),
                      tc("edit_file", path="server.py", old_text='    ".json"',
                         new_text='    ".mjs": "text/javascript",\n    ".json"'),
                      say("Fixed.")]
    opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host, tools=["browser"])
    [res] = await evals.run_suite([TASKS["reading-list-loading"]], opts, tmp_path / "out", LIB, lambda s: None,
                                  lambda r: None)
    page = outputs(tmp_path)[1]
    assert "Loading…" in page and "MIME type" in page       # the console says what the code doesn't
    assert res.passed, res.check_output
    assert res.optional_tools == {"browser": [1, 0]}
    if _sandbox_works():
        assert json.loads((tmp_path / "out" / "run.json").read_text())["isolation"] == "sandbox-exec"


async def test_tools_are_offered_only_when_asked_for(mock_ollama_host, mock, tmp_path):
    async def offered(name, tools):
        mock.REQUESTS.clear()
        mock.SCRIPT[:] = [say("Done.")]
        opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host, tools=tools)
        out = tmp_path / name
        [res] = await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
        assert json.loads((out / "run.json").read_text())["options"]["tools"] == tools
        chat = next(r for r in mock.REQUESTS if r.get("tools"))
        return [t["function"]["name"] for t in chat["tools"]], res.optional_tools
    task = make_task(tmp_path / "tasks")
    plain, unused = await offered("off", [])
    assert not set(plain) & set(evals.OPTIONAL_TOOLS) and unused == {}
    assert await offered("on", ["read_web"]) == ([*plain, "read_web"], {"read_web": [0, 0]})


@pytest.mark.parametrize("installed, says", [(False, "needs Playwright"), (True, "none could be started")])
async def test_a_run_that_needs_a_browser_stops_without_one(mock_ollama_host, mock, tmp_path, monkeypatch,
                                                            installed, says):
    async def no_browser(self):
        raise ToolFailure("no browser")
    monkeypatch.setattr(browser_module, "available", lambda: installed)
    monkeypatch.setattr(BrowserSession, "ensure", no_browser)
    out = tmp_path / "out"

    async def suite(task, tools):
        opts = evals.EvalOptions(models=["qwen3.5:9b"], ollama_host=mock_ollama_host, tools=tools)
        return await evals.run_suite([task], opts, out, LIB, lambda s: None, lambda r: None)
    with pytest.raises(evals.TaskError, match=f"--tools browser.*{says}"):
        await suite(make_task(tmp_path / "tasks"), ["browser"])
    with pytest.raises(evals.TaskError, match=f"packing-hide-packed's check.*{says}"):
        await suite(TASKS["packing-hide-packed"], [])
    assert not out.exists() and not mock.LOADS


def test_tools_option(capsys):
    assert evals.parse_tools(None) == [] and evals.parse_tools(" read_web, browser") == ["browser", "read_web"]
    assert main(["eval", "--tools", "brwoser"]) == 2
    assert "--tools takes browser and read_web, not brwoser" in capsys.readouterr().err


def test_the_report_and_compare_show_the_tools(tmp_path, capsys):
    def write(name, tools, uses):
        d = tmp_path / name
        d.mkdir()
        rs = [evals.EvalResult(f"t{i}", "debug", "m", 0, seed=1, passed=i > 0, optional_tools=u)
              for i, u in enumerate(uses)]
        (d / "results.jsonl").write_text("".join(json.dumps(asdict(r)) + "\n" for r in rs))
        (d / "run.json").write_text(json.dumps({"options": {"seed": 1, **tools}}))
        return str(d / "results.jsonl")
    before = write("before", {}, [{}, {}, {}])          # a run from before --tools
    after = write("after", {"tools": ["browser"]}, [{"browser": [0, 0]}, {"browser": [3, 1]}, {"browser": [2, 0]}])
    tasks = str(Path(tmp_path) / "none")
    assert main(["eval", "--tasks", tasks, "--report", after]) == 0
    assert "| m | browser | 2/3 | 2/2 | 5 | 1 |" in capsys.readouterr().out
    assert main(["eval", "--tasks", tasks, "--report", before]) == 0
    assert "Optional tools" not in capsys.readouterr().out
    assert main(["eval", "--tasks", tasks, "--report", after, "--compare", before]) == 0
    assert "Optional tools: none before, browser after." in capsys.readouterr().out
