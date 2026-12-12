"""Terminal rendering: markdown replies, the summary line, and the approval prompt."""
from __future__ import annotations

import io

import pytest
from rich.console import Console

from smolcoder.cli.render import (
    MarkdownBlocks,
    Renderer,
    StopRun,
    TerminalApprover,
    Working,
    working_label,
)
from smolcoder.core.agent.events import ApprovalRequest, Content, Done, ToolCall, ToolResult


def render(*events, markdown=True) -> str:
    console = Console(file=io.StringIO(), width=100, highlight=False)
    r = Renderer(console, markdown=markdown)
    for ev in events:
        r.event(ev)
    return console.file.getvalue()


def test_markdown_blocks_wait_for_whole_code_fences():
    md = MarkdownBlocks()
    assert md.feed("Intro.\n\n```py\nx = 1\n\ny = 2\n") == [("Intro.", False)]   # blank line inside a fence
    assert md.feed("```\n\nAfter.") == [("```py\nx = 1\n\ny = 2\n```", False)]
    assert md.flush() == ("After.", False)


def test_a_long_paragraph_is_shown_before_it_ends():
    md = MarkdownBlocks()
    line = "Wait, I'll check the regex once more before editing it.\n"
    pieces = md.feed(line * 8)                           # about 450 characters, no blank line yet
    assert len(pieces) == 1 and pieces[0][1] is False and pieces[0][0].count("\n") == 7
    assert md.feed(line * 2 + "\nNext.") == [((line * 2).rstrip("\n"), True)]   # the rest of that block continues it
    assert md.flush() == ("Next.", False)


def test_long_code_fences_are_never_split():
    md = MarkdownBlocks()
    assert md.feed("```py\n" + "x = compute_value(x)\n" * 40) == []


def test_replies_render_as_markdown_in_a_terminal():
    out = render(Content("Added **farewell()** in "), Content("`app.py`.\n\n- one\n- two"), Done("complete"))
    assert "Added farewell() in app.py." in out and "**" not in out and "`" not in out
    assert "• one" in out


def test_plain_text_when_output_is_piped():
    out = render(Content("Added **farewell()**."), Done("complete"), markdown=False)
    assert "Added **farewell()**." in out


def test_summary_line():
    r_out = render(ToolCall("call_1", "list_dir", {}), Done("complete", 1, {"eval_count": 1200}))
    assert "1 step ·" in r_out and "1,200 tokens" in r_out
    assert "0 steps" not in render(Done("error"))


def test_summary_line_shows_elapsed_time():
    console = Console(file=io.StringIO(), width=100, highlight=False)
    r = Renderer(console)
    r.start()
    r.event(Done("complete", 2, {}))
    assert "✓ done · 0 s · 2 steps" in console.file.getvalue()


class FakeApprover(TerminalApprover):
    """The real approver with the menu and the follow-up question scripted."""

    def __init__(self, pick, feedback=""):
        self.pick, self.feedback, self.shown, self.echoed = pick, feedback, [], []

    async def _choose(self, question, options):
        self.shown.append((question, options))
        return self.pick

    def _echo(self, question, answer):
        self.echoed.append(f"{question} {answer}")

    @property
    def session(self):
        outer = self

        class Prompt:
            async def prompt_async(self, message):
                return outer.feedback
        return Prompt()


RUN_LS = ApprovalRequest("call_1", "run_command", {"command": "ls"}, "Run: ls")


async def test_approval_reads_like_a_question():
    a = FakeApprover("always")
    decision = await a(RUN_LS)
    assert decision.allow and decision.always
    question, options = a.shown[0]
    assert question == "Run this command?"
    assert [label for _, label in options] == ["Yes", "Yes, and don't ask again for commands this session",
                                                "No, and tell it what to do instead", "Stop the task"]
    assert a.echoed == ["Run this command? Yes, and don't ask again"]
    edit = ApprovalRequest("call_2", "edit_file", {"path": "app.py"}, "Edit app.py")
    b = FakeApprover("yes")
    await b(edit)
    assert b.shown[0][0] == "Make this change to app.py?" and "for edits" in b.shown[0][1][1][1]


async def test_no_asks_what_to_do_instead():
    decision = await FakeApprover("no", feedback="use pytest -x instead")(RUN_LS)
    assert not decision.allow and decision.feedback == "use pytest -x instead"
    decision = await FakeApprover("no")(RUN_LS)
    assert not decision.allow and decision.feedback == ""


async def test_stop_ends_the_run():
    with pytest.raises(StopRun):
        await FakeApprover("stop")(RUN_LS)


@pytest.mark.parametrize("keys,expected", [("1", "yes"), ("2", "always"), ("a", "always"), ("n", "no"),
                                           ("s", "stop"), ("\r", "yes"), ("\x1b[B\x1b[B\r", "no"),
                                           ("\x1b[A\r", "stop")])
async def test_menu_keys(keys, expected):
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from smolcoder.cli.render import approval_options, choose
    with create_pipe_input() as inp:
        inp.send_text(keys)
        assert await choose("Run this command?", approval_options(RUN_LS), tty_in=inp,
                            tty_out=DummyOutput()) == expected


def test_one_blank_line_between_blocks():
    out = render(Content("Intro:\n\n1. first\n2. second\n\nEnd."), Done("complete"))
    lines = [line.rstrip() for line in out.splitlines()]
    assert lines[:6] == ["Intro:", "", " 1 first", " 2 second", "", "End."]


def test_working_labels_say_what_is_happening():
    assert working_label("run_command", {"command": "pytest -q"}) == "Running pytest -q"
    assert working_label("read_file", {"path": "app.py"}) == "Reading app.py"
    assert working_label("edit_file", {"path": "app.py"}) == "Editing app.py"
    assert working_label("run_command", {"command": "x" * 80}).endswith("…")


def test_working_shows_elapsed_seconds_after_a_moment():
    w = Working("Thinking")
    console = Console(file=io.StringIO(), width=100)
    console.print(w)
    assert "Thinking…" in console.file.getvalue() and "Ctrl+C to stop" in console.file.getvalue()
    assert " s " not in console.file.getvalue()          # no counter in the first seconds
    w.since -= 12
    console.print(w)
    assert "Thinking… 12 s · Ctrl+C to stop" in console.file.getvalue()


def test_spinner_runs_while_waiting_and_stops_for_prompts():
    console = Console(file=io.StringIO(), width=100, force_terminal=True)
    r = Renderer(console, spinner=True)
    r.start()
    assert r._working.label == "Thinking"
    r.event(ToolCall("call_1", "run_command", {"command": "pytest -q"}))
    assert r._working.label == "Running pytest -q"
    r.event(ApprovalRequest("call_1", "run_command", {"command": "pytest -q"}, "Run: pytest -q", "$ pytest -q"))
    assert r._live is None                               # the approval prompt gets the terminal
    r.working("Running pytest -q")                       # what the session does after "y"
    r.event(ToolResult("call_1", "run_command", True, "exit code 0"))
    assert r._working.label == "Thinking"
    r.event(Done("complete", 1, {}))
    assert r._live is None


def test_no_spinner_when_output_is_piped():
    r = Renderer(Console(file=io.StringIO(), width=100))
    r.start()
    assert r._live is None


def test_a_declined_call_shows_a_short_line():
    console = Console(file=io.StringIO(), width=100)
    r = Renderer(console)
    r.declined("call_1")
    r.event(ToolResult("call_1", "run_command", False, "The user declined this run_command call."))
    out = console.file.getvalue()
    assert "Skipped" in out and "declined" not in out
