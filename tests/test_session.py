"""Slash commands of the interactive session (no terminal needed)."""
from __future__ import annotations

import io

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from smolcoder.cli.session import COMMANDS, HELP, Session, SlashCompleter, input_hint
from smolcoder.core.agent.events import ApprovalRequest, Decision
from smolcoder.core.config import Config
from tests.helpers import needs_symlink


@pytest.fixture
def session(tmp_path, mock_ollama_host):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.txt").write_text("v1\n")
    console = Console(file=io.StringIO(), width=200, highlight=False)
    return Session(Config(ollama_host=mock_ollama_host), root, console, interactive=False)


def output(session) -> str:
    return session.console.file.getvalue()


async def test_mode_command(session):
    await session.command("/mode read-only")
    assert session.agent.mode == "read-only"
    await session.command("/mode yolo")
    assert "Unknown mode" in output(session)


async def test_model_command_switches_and_loads(session, mock):
    await session.command("/model gemma4:12b-it-qat")
    assert session.agent.model == "gemma4:12b-it-qat"
    assert list(mock.LOADED) == ["gemma4:12b-it-qat"]
    await session.command("/model ghost:1b")
    assert session.agent.model == "gemma4:12b-it-qat"
    assert "ollama pull ghost:1b" in output(session)
    await session.command("/model")
    assert "Installed: gemma4:12b-it-qat, nothink:1b, qwen3.5:9b" in output(session)


async def test_undo_think_context_clear_exit(session):
    await session.command("/undo")
    assert "Nothing to undo" in output(session)
    session.agent.checkpoints.begin()
    session.agent.checkpoints.record("a.txt")
    (session.workspace.root / "a.txt").write_text("v2\n")
    session.agent.checkpoints.end_turn()
    await session.command("/undo")
    assert (session.workspace.root / "a.txt").read_text() == "v1\n"

    await session.command("/think")
    assert session.agent.config.think is True
    await session.command("/context")
    assert "Context ≈" in output(session)
    session.agent.messages.append({"role": "user", "content": "x"})
    await session.command("/clear")
    assert session.agent.messages == []
    assert await session.command("/exit") == "exit"
    await session.command("/nope")
    assert "Unknown command" in output(session)


async def test_model_auto(session, mock):
    await session.command("/model auto")
    assert session.agent.auto and "router picks" in output(session)
    assert mock.LOADED == {}          # choosing auto doesn't load anything by itself
    await session.command("/model")
    assert "auto, last pick qwen3.5:9b" in output(session)


async def test_preflight_ok(session):
    assert await session.preflight() is True
    assert output(session) == ""


async def test_preflight_missing_model_says_how_to_fix(tmp_path, mock_ollama_host):
    console = Console(file=io.StringIO(), width=200, highlight=False)
    s = Session(Config(ollama_host=mock_ollama_host, model="ghost:1b"), tmp_path, console, interactive=False)
    assert await s.preflight() is False
    out = output(s)
    assert "ghost:1b isn't installed" in out and "ollama pull ghost:1b" in out and "qwen3.5:9b" in out


async def test_preflight_model_without_tools(tmp_path, mock_ollama_host):
    console = Console(file=io.StringIO(), width=200, highlight=False)
    s = Session(Config(ollama_host=mock_ollama_host, model="nothink:1b"), tmp_path, console, interactive=False)
    assert await s.preflight() is False
    assert "doesn't support tool calling" in output(s)


async def test_preflight_ollama_not_running(tmp_path):
    console = Console(file=io.StringIO(), width=200, highlight=False)
    s = Session(Config(ollama_host="http://127.0.0.1:9"), tmp_path, console, interactive=False)
    assert await s.preflight() is False
    assert "Can't reach Ollama" in output(s) and "ollama serve" in output(s)


def completions(completer, text):
    return [c.text for c in completer.get_completions(Document(text), None)]


def test_slash_shows_every_command_with_a_description():
    c = SlashCompleter()
    assert completions(c, "/") == list(COMMANDS)
    assert all(c_.display_meta_text for c_ in c.get_completions(Document("/"), None))
    assert completions(c, "/mo") == ["/model", "/mode"]
    assert completions(c, "fix the bug") == []
    shown = Console(file=io.StringIO(), width=100)
    shown.print(HELP)
    assert "/model [name]" in shown.file.getvalue()      # rich markup didn't swallow the placeholder


def test_arguments_are_suggested_too():
    c = SlashCompleter(["gemma4:12b-it-qat", "qwen3.5:9b"])
    assert completions(c, "/mode a") == ["ask", "auto-edit"]
    assert completions(c, "/model ") == ["auto", "gemma4:12b-it-qat", "qwen3.5:9b"]
    assert completions(c, "/model q") == ["qwen3.5:9b"]


async def test_preflight_fills_in_the_installed_models(session):
    session.completer = SlashCompleter()
    await session.preflight()
    assert "qwen3.5:9b" in session.completer.models


async def test_spinner_comes_back_after_an_approval(session):
    class Yes:
        async def __call__(self, req):
            return Decision(allow=True)
    session.approver = Yes()
    session.renderer.spinner = True
    await session._approve(ApprovalRequest("call_1", "run_command", {"command": "ls"}, "Run: ls"))
    assert session.renderer._working.label == "Running ls"
    session.renderer.idle()


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


async def test_context_shows_where_the_space_goes(session, mock):
    (session.workspace.root / "AGENTS.md").write_text("# AGENTS.md\n\nA tiny project.\n")
    (session.workspace.root / "big.py").write_text("x = 1  # a line of code\n" * 300)
    mock.SCRIPT[:] = [tc("read_file", path="big.py"), [{"content": "It sets x."}]]
    await session.run_task("What does big.py do?")
    rep = await session.agent.context_report()
    assert rep.project_file == "AGENTS.md" and rep.project > 0
    assert rep.tool_results > 1000 and rep.user > 0 and rep.replies > 0
    assert rep.items[0][0].startswith("read_file result: big.py")
    assert rep.used + rep.reserve < rep.num_ctx
    await session.command("/context")
    out = output(session)
    for label in ("AGENTS.md", "Tool results", "Free", "Kept for the reply", "Largest items"):
        assert label in out


async def test_context_before_any_task(session):
    rep = await session.agent.context_report()
    assert rep.instructions > 300 and rep.tools > 0 and rep.user == 0


async def test_compact_summarises_the_middle(session, mock):
    mock.SCRIPT[:] = [tc("read_file", path="a.txt"), tc("search", pattern="v1"), [{"content": "a.txt holds v1."}]]
    await session.run_task("What is in a.txt?")
    mock.SCRIPT[:] = [[{"content": "Task: read a.txt. Findings: it holds v1."}]]
    await session.command("/compact keep the file name")
    msgs = session.agent.messages
    assert msgs[1]["content"] == "What is in a.txt?"
    assert msgs[2]["content"].startswith("[Summary of earlier work]") and "holds v1" in msgs[2]["content"]
    assert msgs[-1]["content"] == "a.txt holds v1."
    assert "keep the file name" in mock.REQUESTS[-1]["messages"][-1]["content"]
    assert "Compacted:" in output(session)


async def test_compact_with_nothing_to_summarise(session):
    await session.command("/compact")
    assert "Nothing to compact yet" in output(session)


async def test_compact_failure_leaves_the_conversation_alone(session, mock):
    mock.SCRIPT[:] = [tc("read_file", path="a.txt"), tc("search", pattern="v1"), [{"content": "Done."}]]
    await session.run_task("What is in a.txt?")
    before = list(session.agent.messages)
    mock.SCRIPT[:] = [[{"error": "model crashed"}]]
    await session.command("/compact")
    assert session.agent.messages == before
    assert "nothing was changed" in output(session)


async def test_init_drafts_agents_md(session, mock, monkeypatch):
    root = session.workspace.root
    (root / "pyproject.toml").write_text('[project]\nname = "demo"\n[tool.pytest.ini_options]\n[tool.ruff]\n')
    (root / "src").mkdir()
    (root / "src" / "demo.py").write_text("print('hi')\n")
    mock.SCRIPT[:] = [[{"content": "Demo prints a greeting. Its code is in src/."}]]
    asked = []

    async def yes(question):
        asked.append(question)
        return True
    monkeypatch.setattr(session, "_confirm", yes)
    await session.command("/init")
    text = (root / "AGENTS.md").read_text()
    assert asked and text.startswith("# AGENTS.md")
    assert "Demo prints a greeting." in text and "`python -m pytest`" in text and "`ruff check .`" in text
    assert "`src/`" in text
    await session.command("/init")
    assert "AGENTS.md already exists" in output(session)


async def test_init_writes_nothing_unless_confirmed(session, mock):
    mock.SCRIPT[:] = [[{"content": "An overview."}]]
    await session.command("/init")                 # non-interactive: no one to confirm
    assert not (session.workspace.root / "AGENTS.md").exists()
    assert "Not written." in output(session)


@needs_symlink
async def test_init_never_writes_through_a_symlink(session, mock, monkeypatch, tmp_path):
    outside = tmp_path / "outside.md"                    # doesn't exist: a dangling link passes .exists()
    (session.workspace.root / "AGENTS.md").symlink_to(outside)

    async def yes(question):
        return True
    monkeypatch.setattr(session, "_confirm", yes)
    mock.SCRIPT[:] = [[{"content": "An overview."}]]
    await session.command("/init")
    assert not outside.exists()
    assert "AGENTS.md already exists" in output(session)


@pytest.mark.parametrize(("text", "says"), [
    ("init", "Did you mean /init?"), ("Help", "Did you mean /help?"), ("exit", "Did you mean /exit?"),
    ("quit", "Did you mean /quit?"),
    ("smolcoder --version", "terminal command"), ("-- version", "terminal command"),
    ("~/.local/bin/smolcoder-refresh.", "run ~/.local/bin/smolcoder-refresh"),
    ("ls", "list the files"), ("ls -la", "list the files"), ("pwd", "list the files"),
    ("How do I update smolcoder?", "uv tool upgrade smolcoder"),
    ("what version of smolcoder is this", "This is smolcoder"),
])
def test_terminal_habits_get_a_hint_instead_of_a_model_run(text, says):
    assert says in input_hint(text)


@pytest.mark.parametrize("text", [
    "clear the cache in app.py", "init the database in setup.py", "ls the src folder and tell me what's there",
    "update the version in pyproject.toml", "bump smolcoder's version to 0.4.0", "What does this app do?",
    "fix the failing test", "list the files", "src/app.py has a bug",
])
def test_tasks_still_go_to_the_agent(text):
    assert input_hint(text) is None


async def test_the_repl_answers_a_hint_without_calling_the_model(session, mock, monkeypatch):
    typed = iter(["init", "smolcoder --version"])

    class Prompt:
        async def prompt_async(self, _):
            try:
                return next(typed)
            except StopIteration:
                raise EOFError from None

    async def no_preflight():
        return False

    session.prompt = Prompt()
    monkeypatch.setattr(session, "preflight", no_preflight)
    assert await session.repl() == 0
    out = output(session)
    assert "Did you mean /init?" in out and "That's a terminal command" in out
    assert not [r for r in mock.REQUESTS if "messages" in r]          # no chat request reached Ollama


def test_help_says_which_version_and_how_to_update():
    assert "uv tool upgrade smolcoder" in HELP and "smolcoder 0." in HELP


async def test_status_shows_the_live_settings_and_where_they_came_from(session, mock):
    mock.LOADED["qwen3.5:9b"] = {"context_length": 16384}
    await session.command("/status")
    out = output(session)
    assert "smolcoder 0." in out and "not a git repo" in out and "in memory at 16,384 tokens" in out
    assert "ask [default]" in out and "off [default]" in out and "none (no AGENTS.md" in out

    await session.command("/think")
    await session.command("/mode auto-edit")
    (session.workspace.root / "AGENTS.md").write_text("Run make test.\n")
    session.console.file.truncate(0)
    session.console.file.seek(0)
    await session.command("/status")
    out = output(session)
    assert "auto-edit [changed this session]" in out and "on [changed this session]" in out
    assert "AGENTS.md, sent with every request" in out
    assert not mock.REQUESTS                                          # no model run


async def test_status_works_without_ollama(tmp_path):
    console = Console(file=io.StringIO(), width=200, highlight=False)
    s = Session(Config(ollama_host="http://127.0.0.1:9"), tmp_path, console, interactive=False)
    await s.command("/status")
    assert "not reachable" in output(s) and "not in memory yet" in output(s)


async def test_stats_show_the_last_tasks_numbers(session, mock):
    await session.command("/stats")
    assert "No task yet" in output(session)
    mock.SCRIPT[:] = [tc("read_file", path="a.txt"), [{"content": "It says v1."}]]
    await session.run_task("What is in a.txt?")
    await session.command("/stats")
    out = output(session)
    assert "Last task: finished" in out and "2 model steps" in out and "Wrote 6 tokens" in out

    mock.SCRIPT[:] = [[{"content": "Still v1."}]]           # the next task's own numbers, not the session's
    await session.run_task("And now?")
    session.console.file.truncate(0)
    session.console.file.seek(0)
    await session.command("/stats")
    out = output(session)
    assert "1 model step" in out and "model steps" not in out and "Wrote 3 tokens" in out


async def test_an_action_no_one_could_approve_says_so(session, mock):
    mock.SCRIPT[:] = [tc("edit_file", path="a.txt", old_text="v1", new_text="v2"), [{"content": "Couldn't edit."}]]
    await session.run_task("Change v1 to v2.")
    assert "Didn't edit a.txt: it needed approval, and there was no one to ask" in output(session)


SERVER = "echo ' * Running on http://127.0.0.1:8765'; sleep 30"


async def test_jobs_lists_and_stops_background_commands(session, mock):
    await session.command("/mode full-auto")
    mock.SCRIPT[:] = [tc("run_command", command=SERVER, background=True), [{"content": "It's running."}]]
    await session.run_task("Start the dev server.")
    assert "Started" in output(session) and "http://127.0.0.1:8765" in output(session)
    await session.command("/jobs")
    assert "1. echo" in output(session) and "running for" in output(session)
    await session.command("/jobs stop 1")
    assert "Stopped echo" in output(session) and not session.workspace.jobs
    await session.command("/jobs")
    assert "Nothing is running in the background." in output(session)


async def test_closing_the_session_stops_background_commands(session, mock):
    await session.command("/mode full-auto")
    mock.SCRIPT[:] = [tc("run_command", command=SERVER, background=True), [{"content": "It's running."}]]
    await session.run_task("Start the dev server.")
    job = next(iter(session.workspace.jobs.values()))
    await session.close()
    assert not job.running and "(background job 1)" in output(session)
