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


def test_done_line_is_short_and_keeps_numbers_for_stats():
    console = Console(file=io.StringIO(), width=100, highlight=False)
    r = Renderer(console)
    r.start()
    r.event(Done("complete", 2, {"eval_count": 1200}))
    out = console.file.getvalue()
    assert "✓ Done in 0 s" in out and "tokens" not in out and "steps" not in out
    assert r.last_stats["eval_count"] == 1200 and r.last_stats["steps"] == 2


def test_no_done_line_after_a_question():
    out = render(Content("I found two timeouts. Which one should I raise?"), Done("complete", 1))
    assert "Done" not in out


def test_step_limit_says_how_to_continue():
    out = render(Done("step_limit", 30))
    assert "Stopped after 30 steps without finishing" in out and '"continue"' in out


def test_tool_calls_show_as_one_plain_line():
    out = render(ToolCall("c1", "read_file", {"path": "app.py"}),
                 ToolResult("c1", "read_file", True, "app.py (lines 1-2 of 2)\n    1| a\n    2| b"),
                 Done("complete", 1))
    assert "Read app.py (2 lines)" in out
    assert "read_file" not in out and "⎿" not in out and "●" not in out


ACTIVITY = [
    ("read_file", {"path": "a.py"}, True, "a.py (lines 1-250 of 360)\n...",
     "Read lines 1–250 of a.py (360 in all)"),
    ("read_file", {"path": "x.py"}, False, "x.py does not exist. Use list_dir or search.",
     "Couldn't read x.py (not found)"),
    ("list_dir", {}, True, "./ (1 files)\napp.py", "Looked in the project folder (1 file)"),
    ("search", {"pattern": "timeout"}, True, "a.py:1: x\na.py:5: y\nb.py:2: z",
     'Searched for "timeout": 3 matches in 2 files'),
    ("search", {"pattern": "nope"}, True, "No matches for /nope/.", 'Searched for "nope": nothing found'),
    ("edit_file", {"path": "a.py"}, True, "Edited a.py.\n--- a/a.py", "Edited a.py"),
    ("edit_file", {"path": "a.py"}, False, "old_text was not found in the file. Closest lines: …",
     "An edit to a.py didn't match the file, so it wasn't made"),
    ("edit_file", {"path": "b.py"}, False, "b.py does not exist. Use write_file to create a new file.",
     "Couldn't edit b.py: there's no such file"),
    ("edit_file", {"path": ".env"}, False, "'.env' looks like a secrets file; smolcoder won't open it.",
     "Couldn't edit .env: '.env' looks like a secrets file; smolcoder won't open it."),
    ("run_command", {"command": "make"}, False, "No one is available to approve this action, so it was not run.",
     "Didn't run make: it needed approval, and there was no one to ask"),
    ("write_file", {"path": "n.md"}, True, "Created n.md (3 lines).", "Created n.md (3 lines)"),
    ("run_command", {"command": "pytest -q"}, True, "exit code 0\n...\n3 passed in 0.02s",
     "Ran pytest -q: 3 passed in 0.02s"),
    ("run_command", {"command": "pytest -q"}, False, "exit code 1\n1 failed, 2 passed",
     "Ran pytest -q, which failed (exit code 1): 1 failed, 2 passed"),
    ("run_command", {"command": "sleep 999"}, False, "Timed out after 120s and was stopped.\n",
     "Ran sleep 999, but it took too long and was stopped"),
    ("edit_file", {}, False, "Invalid arguments: 'path' is a required property. edit_file takes: path* (* = required).",
     "The model made a malformed request and was asked to try again"),
    ("search", {"pattern": "("}, False, "Invalid regex: missing ). Escape special characters like ( ) [ ] . *",
     'Searched for "(", but the pattern was invalid'),
]


def test_a_malformed_call_from_the_real_validator_is_recognised():
    from smolcoder.cli.render import activity_line
    from smolcoder.core.tools import default_registry
    problem = default_registry().get("edit_file").validate({})
    assert activity_line("edit_file", {}, False, problem)[0].startswith("The model made a malformed request")


@pytest.mark.parametrize("name,args,ok,output,expected", ACTIVITY)
def test_activity_lines(name, args, ok, output, expected):
    from smolcoder.cli.render import activity_line
    assert activity_line(name, args, ok, output)[0] == expected


class FakeApprover(TerminalApprover):
    """The real approver with the menu and the follow-up question scripted."""

    def __init__(self, pick, feedback=""):
        self.pick, self.feedback, self.shown, self.echoed = pick, feedback, [], []

    async def _choose(self, question, options):
        self.shown.append((question, options))
        return self.pick

    def _echo(self, question, answer):
        self.echoed.append(f"{question} {answer}")

    async def _feedback(self):
        return self.feedback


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


async def test_stray_enter_does_not_answer_the_next_question():
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from smolcoder.cli.render import approval_options, choose
    with create_pipe_input() as inp:
        inp.send_text("y\r")                 # the old habit: y, then Enter
        assert await choose("Make this change?", approval_options(RUN_LS), tty_in=inp, tty_out=DummyOutput()) == "yes"
        inp.send_text("n")                   # the next question is answered by a key pressed after it appeared
        assert await choose("Run this command?", approval_options(RUN_LS), tty_in=inp, tty_out=DummyOutput()) == "no"


async def test_lines_from_the_real_tools(tmp_path):
    """activity_line reads the tools' own wording: run the real tools so a change there shows up here."""
    from smolcoder.cli.render import activity_line
    from smolcoder.core.tools import Workspace, default_registry, run_tool
    from smolcoder.core.tools.base import ToolContext
    (tmp_path / "app.py").write_text("def greet():\n    return 'hi'\n")
    ctx, reg = ToolContext(Workspace(tmp_path), command_timeout=10), default_registry()

    async def line(name, **args):
        out = await run_tool(reg.get(name), args, ctx)
        return activity_line(name, args, out.ok, out.text)[0]

    assert await line("read_file", path="app.py") == "Read app.py (2 lines)"
    assert await line("read_file", path="nope.py") == "Couldn't read nope.py (not found)"
    assert await line("list_dir") == "Looked in the project folder (1 file)"
    assert await line("search", pattern="greet") == 'Searched for "greet": 1 match in 1 file'
    assert await line("search", pattern="zzz") == 'Searched for "zzz": nothing found'
    assert await line("search", pattern="(") == 'Searched for "(", but the pattern was invalid'
    assert await line("edit_file", path="app.py", old_text="'hi'", new_text="'hello'") == "Edited app.py"
    assert await line("edit_file", path="app.py", old_text="'nope'", new_text="'x'") == \
        "An edit to app.py didn't match the file, so it wasn't made"
    assert await line("write_file", path="notes.md", content="a\nb\n") == "Created notes.md (2 lines)"
    assert await line("run_command", command="echo hi; echo done") == "Ran echo hi; echo done: done"
    assert await line("run_command", command="echo oops; exit 3") == \
        "Ran echo oops; exit 3, which failed (exit code 3): oops"
    assert await line("run_command", command="echo ' * Running on http://127.0.0.1:8765'; sleep 30",
                      background=True) == \
        "Started echo ' * Running on http://127.0.0.1:8765'; sleep 30 in the background: http://127.0.0.1:8765"
    assert await line("run_command", command="echo 'Address already in use'; exit 1", background=True) == \
        "Couldn't start echo 'Address already in use'; exit 1: Address already in use"
    await ctx.workspace.stop_all_jobs()


def test_starting_in_the_background_says_it_keeps_running():
    from smolcoder.cli.render import approval_question, working_label
    req = ApprovalRequest("c1", "run_command", {"command": "python3 app.py", "background": True}, "Run: python3 app.py")
    assert approval_question(req) == "Start this in the background? It keeps running until you stop it or quit."
    assert working_label("run_command", {"command": "python3 app.py", "background": True}) == "Starting python3 app.py"
