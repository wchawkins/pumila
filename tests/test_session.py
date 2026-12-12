"""Slash commands of the interactive session (no terminal needed)."""
from __future__ import annotations

import io

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from smolcoder.cli.session import COMMANDS, HELP, Session, SlashCompleter
from smolcoder.core.agent.events import ApprovalRequest, Decision
from smolcoder.core.config import Config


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
    assert "Context: ~" in output(session)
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
