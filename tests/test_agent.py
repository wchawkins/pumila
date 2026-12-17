"""The agent loop, driven by scripted model turns from the fake Ollama."""
from __future__ import annotations

import copy

import pytest

from pumila.core.agent import Agent, ApprovalRequest, Decision
from pumila.core.agent.loop import REPEAT_STOP, RepeatedLines, parse_text_tool_calls
from pumila.core.config import Config
from pumila.core.llm import OllamaBackend
from pumila.core.models import ModelManager
from pumila.core.tools import Workspace, default_registry


def tc(name, **args):
    """One scripted model turn that calls a tool."""
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


def say(text):
    return [{"content": text}]


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("def greet():\n    return 'hi'\n")
    return root


def make_agent(host, root, mode="ask", approver=None, **cfg):
    backend = OllamaBackend(host)
    config = Config(mode=mode, model=cfg.pop("model", "qwen3.5:9b"), **cfg)
    return Agent(backend, ModelManager(backend), Workspace(root), config, approver)


async def collect(agent, task):
    return [ev async for ev in agent.run(task)]


def types(events):
    return [e.type for e in events]


async def test_read_edit_then_answer(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [
        tc("read_file", path="app.py"),
        tc("edit_file", path="app.py", old_text="return 'hi'", new_text="return 'hello'"),
        say("Changed greet() to return 'hello'."),
    ]
    asked: list[ApprovalRequest] = []

    async def approve(req):
        asked.append(req)
        return Decision(allow=True)

    agent = make_agent(mock_ollama_host, proj, approver=approve)
    events = await collect(agent, "make greet say hello")

    assert types(events) == ["tool_call", "tool_result", "tool_call", "approval_request", "tool_result",
                             "content", "done"]
    assert events[-1].reason == "complete" and events[-1].steps == 3
    assert (proj / "app.py").read_text() == "def greet():\n    return 'hello'\n"
    assert len(asked) == 1 and "+    return 'hello'" in asked[0].preview and asked[0].summary == "Edit app.py"

    # What the model saw: system prompt, task, its own calls and the tool results.
    sent = mock.REQUESTS[-1]
    assert sent["messages"][0]["role"] == "system" and "pumila" in sent["messages"][0]["content"]
    assert sent["messages"][1] == {"role": "user", "content": "make greet say hello"}
    assert [m["role"] for m in sent["messages"][2:]] == ["assistant", "tool", "assistant", "tool"]
    assert {t["function"]["name"] for t in sent["tools"]} >= {"read_file", "edit_file", "run_command"}
    assert sent["options"]["num_ctx"] == 16384


async def test_done_carries_this_tasks_numbers_and_the_agent_keeps_the_totals(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    mock.SCRIPT[:] = [tc("read_file", path="app.py"), say("It greets.")]
    first = (await collect(agent, "what does app.py do?"))[-1]
    mock.SCRIPT[:] = [say("Nothing else.")]
    second = (await collect(agent, "anything else?"))[-1]
    assert (first.steps, first.stats["steps"], first.stats["eval_count"]) == (2, 2, 6)
    assert (second.steps, second.stats["steps"], second.stats["eval_count"]) == (1, 1, 3)
    assert second.stats["eval_seconds"] == 0.1
    assert (agent.stats["steps"], agent.stats["eval_count"]) == (3, 9)        # what the evals read


async def test_denied_edit_is_reported_to_model(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("write_file", path="x.py", content="x"), say("OK, I won't.")]

    async def deny(req):
        return Decision(allow=False, feedback="not that file")

    events = await collect(make_agent(mock_ollama_host, proj, approver=deny), "t")
    result = next(e for e in events if e.type == "tool_result")
    assert not result.ok and "declined" in result.output and "not that file" in result.output
    assert not (proj / "x.py").exists()
    assert events[-1].reason == "complete"


async def test_always_allow_skips_later_prompts(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("run_command", command="echo 1"), tc("run_command", command="echo 2"), say("done")]
    count = 0

    async def approve_always(req):
        nonlocal count
        count += 1
        return Decision(allow=True, always=True)

    events = await collect(make_agent(mock_ollama_host, proj, approver=approve_always), "t")
    assert count == 1
    assert [e.output.splitlines()[-1] for e in events if e.type == "tool_result"] == ["1", "2"]


async def test_read_only_mode_offers_only_read_tools_and_refuses_writes(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="hi", new_text="yo"), say("I can't edit.")]
    events = await collect(make_agent(mock_ollama_host, proj, mode="read-only"), "t")
    assert {t["function"]["name"] for t in mock.REQUESTS[0]["tools"]} == {"read_file", "list_dir", "search",
                                                                           "repo_map"}
    assert "read-only" in mock.REQUESTS[0]["messages"][0]["content"]
    result = next(e for e in events if e.type == "tool_result")
    assert not result.ok and "isn't allowed in read-only mode" in result.output
    assert "'hi'" in (proj / "app.py").read_text()


async def test_failed_preview_skips_approval(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="nope", new_text="x"), say("retrying later")]

    async def must_not_ask(req):
        raise AssertionError("should not ask when the edit can't apply")

    events = await collect(make_agent(mock_ollama_host, proj, approver=must_not_ask), "t")
    assert "approval_request" not in types(events)
    assert "not found" in next(e for e in events if e.type == "tool_result").output


async def test_invalid_calls_get_feedback_then_give_up(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("read_file"), tc("no_such_tool"), tc("read_file", path=3)]
    events = await collect(make_agent(mock_ollama_host, proj), "t")
    outputs = [e.output for e in events if e.type == "tool_result"]
    assert "Invalid arguments" in outputs[0] and "'path' is a required property" in outputs[0]
    assert outputs[1].startswith("Unknown tool 'no_such_tool'. Available tools: read_file")
    assert events[-2].type == "error" and "invalid tool calls" in events[-2].message
    assert events[-1].reason == "error"


async def test_step_limit(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("list_dir")] * 5
    events = await collect(make_agent(mock_ollama_host, proj, max_steps=3), "t")
    assert events[-1].reason == "step_limit" and events[-1].steps == 3


async def test_no_approver_means_no_writes(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("run_command", command="touch made.txt"), say("ok")]
    events = await collect(make_agent(mock_ollama_host, proj, approver=None), "t")
    assert "not run" in next(e for e in events if e.type == "tool_result").output
    assert not (proj / "made.txt").exists()


async def test_model_without_tools_is_rejected(mock_ollama_host, proj):
    events = await collect(make_agent(mock_ollama_host, proj, model="nothink:1b"), "t")
    assert events[0].type == "error" and "doesn't support tool calling" in events[0].message


async def test_missing_model_suggests_pull(mock_ollama_host, proj):
    events = await collect(make_agent(mock_ollama_host, proj, model="ghost:7b"), "t")
    assert "ollama pull ghost:7b" in events[0].message


async def test_other_models_unloaded_before_run(mock_ollama_host, mock, proj):
    mock.LOADED["gemma4:12b-it-qat"] = {"context_length": 8192}
    mock.SCRIPT[:] = [say("hi")]
    await collect(make_agent(mock_ollama_host, proj), "t")
    assert list(mock.LOADED) == ["qwen3.5:9b"]


async def test_run_reloads_a_model_another_app_left_at_its_context(mock_ollama_host, mock, proj):
    # Our model expired while idle, then Zed's agent loaded it at 262K; the MLX runner would keep that.
    mock.STICKY_CONTEXT = True
    mock.LOADED["qwen3.5:9b"] = {"context_length": 262144}
    mock.SCRIPT[:] = [say("hi")]
    await collect(make_agent(mock_ollama_host, proj, num_ctx=16384), "t")
    assert mock.LOADED["qwen3.5:9b"]["context_length"] == 16384
    assert mock.LOADS == [("qwen3.5:9b", 16384)]


async def test_stop_mid_run_keeps_history_well_formed(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("run_command", command="echo hi"), say("next")]

    async def never(req):
        raise AssertionError("closed before approval")

    agent = make_agent(mock_ollama_host, proj, approver=never)
    gen = agent.run("t")
    async for ev in gen:
        if ev.type == "tool_call":
            break
    await gen.aclose()
    assert agent.messages[-1] == {"role": "tool", "tool_name": "run_command", "content": "Stopped by the user."}


async def test_undo_after_agent_edit(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("write_file", path="app.py", content="broken\n"), say("done")]

    async def approve(req):
        return Decision(allow=True)

    agent = make_agent(mock_ollama_host, proj, approver=approve)
    await collect(agent, "t")
    assert (proj / "app.py").read_text() == "broken\n"
    assert agent.checkpoints.undo() == ["app.py"]
    assert (proj / "app.py").read_text() == "def greet():\n    return 'hi'\n"


async def test_the_model_is_told_about_an_undo_once(mock_ollama_host, mock, proj):
    """Seen in an editor: after /undo, the model "noticed" its changes were gone and made them again."""
    mock.SCRIPT[:] = [tc("write_file", path="app.py", content="broken\n"), say("done"), say("ok"), say("ok")]

    async def approve(req):
        return Decision(allow=True)

    agent = make_agent(mock_ollama_host, proj, approver=approve)
    await collect(agent, "t")
    assert agent.undo() == ["app.py"]
    await collect(agent, "next")
    assert mock.REQUESTS[-1]["messages"][-1]["content"] == (
        "[The user undid your last changes: app.py is back to how they were before. "
        "Don't make those changes again unless asked.]\n\nnext")
    await collect(agent, "again")
    assert mock.REQUESTS[-1]["messages"][-1]["content"] == "again"


async def test_undo_leaves_caches_out_of_its_report(mock_ollama_host, mock, proj):
    """Seen in Zed and VS Code: after the tests ran, /undo listed __pycache__/calc.cpython-313.pyc too."""
    mock.SCRIPT[:] = [tc("write_file", path="app.py", content="broken\n"),
                      tc("write_file", path="__pycache__/app.cpython-313.pyc", content="x"), say("done"),
                      tc("write_file", path=".pytest_cache/v", content="x"), say("done"), say("ok")]

    async def approve(req):
        return Decision(allow=True)

    agent = make_agent(mock_ollama_host, proj, approver=approve)
    await collect(agent, "t")
    assert agent.undo() == ["app.py"]
    assert not (proj / "__pycache__" / "app.cpython-313.pyc").exists()     # still restored, just not reported
    await collect(agent, "t2")
    assert agent.undo() == [".pytest_cache/v"]          # nothing else changed: say what did
    await collect(agent, "next")
    assert "app.py" not in mock.REQUESTS[-1]["messages"][-1]["content"]
    assert ".pytest_cache/v is back" in mock.REQUESTS[-1]["messages"][-1]["content"]


async def test_no_undo_note_after_clear(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("write_file", path="app.py", content="broken\n"), say("done"), say("ok")]

    async def approve(req):
        return Decision(allow=True)

    agent = make_agent(mock_ollama_host, proj, approver=approve)
    await collect(agent, "t")
    agent.reset()
    agent.undo()
    await collect(agent, "fresh")
    assert mock.REQUESTS[-1]["messages"][-1]["content"] == "fresh"


async def test_project_instructions_and_family_rules_in_prompt(mock_ollama_host, mock, proj):
    (proj / "AGENTS.md").write_text("Always run `make check` before finishing.")
    mock.SCRIPT[:] = [say("ok")]
    await collect(make_agent(mock_ollama_host, proj, model="gemma4:12b-it-qat", test_command="make check"), "t")
    system = mock.REQUESTS[0]["messages"][0]["content"]
    assert "Project instructions (from AGENTS.md)" in system and "make check" in system
    assert "act on it first" in system          # gemma family note
    assert "this project: `make check`" in system


def test_text_tool_call_fallback():
    reg = default_registry()
    assert parse_text_tool_calls('<tool_call>{"name": "read_file", "arguments": {"path": "a"}}</tool_call>', reg) == [
        {"function": {"name": "read_file", "arguments": {"path": "a"}}}]
    assert parse_text_tool_calls('```json\n{"name": "list_dir", "parameters": {}}\n```', reg)[0]["function"][
        "name"] == "list_dir"
    assert parse_text_tool_calls('{"name": "rm_rf", "arguments": {}}', reg) == []
    assert parse_text_tool_calls("Use read_file to look at it.", reg) == []


async def test_approval_request_is_shown_before_waiting(mock_ollama_host, mock, proj):
    """Interfaces must receive the ApprovalRequest (with its diff) before the loop waits for a decision."""
    mock.SCRIPT[:] = [tc("write_file", path="x.py", content="x = 1\n"), say("ok")]
    seen: list[str] = []

    async def approve(req):
        assert "approval_request" in seen, "approver called before the request was yielded"
        return Decision(allow=True)

    async for ev in make_agent(mock_ollama_host, proj, approver=approve).run("t"):
        seen.append(ev.type)
    assert (proj / "x.py").exists()


PARSE_ERROR = ('invalid arguments in call to tool "list_dir": invalid character \'p\' looking for beginning '
               "of object key string\nrepair failed to produce valid JSON arguments")


XML_ERROR = "XML syntax error on line 6: element <function> closed by </parameter>"


@pytest.mark.parametrize("error", [PARSE_ERROR, XML_ERROR])
async def test_unparseable_tool_call_is_retried(mock_ollama_host, mock, proj, error):
    """Seen in the evals: Ollama rejects a tool call whose arguments aren't JSON. The model should retry.
    The XML one ended a web session's task (H25): qwen3.5 writes its calls as XML."""
    mock.SCRIPT[:] = [[{"error": error}], tc("list_dir", path="."), say("Done.")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    events = await collect(agent, "list the files")
    assert types(events) == ["notice", "tool_call", "tool_result", "content", "done"]
    assert events[-1].reason == "complete" and agent.stats["invalid_calls"] == 1
    retry_prompt = mock.REQUESTS[1]["messages"][-1]
    assert retry_prompt["role"] == "user" and "could not be parsed" in retry_prompt["content"]


async def test_repeated_unparseable_tool_calls_stop_the_run(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [[{"error": PARSE_ERROR}]] * 3
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    events = await collect(agent, "list the files")
    assert types(events) == ["notice", "notice", "error", "done"] and events[-1].reason == "error"


async def test_other_stream_errors_still_end_the_run(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [[{"error": "model runner has unexpectedly stopped"}]]
    events = await collect(make_agent(mock_ollama_host, proj, mode="read-only"), "list the files")
    assert types(events) == ["error", "done"] and "unexpectedly stopped" in events[0].message


# ---------------------------------------------------------------- loops (seen in the evals)

LOOP_LINE = "Wait, I'll check if the regex needs escaping. Yes.\n"


async def test_same_call_same_result_gets_a_nudge_then_stops(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("read_file", path="app.py")] * REPEAT_STOP + [say("never reached")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    events = await collect(agent, "read app.py")
    results = [e for e in events if e.type == "tool_result"]
    assert len(results) == REPEAT_STOP
    assert ["times in a row" in r.output for r in results] == [False, False, True, True, True]
    assert types(events)[-2:] == ["error", "done"] and events[-1].reason == "error"
    assert sum(e.type == "notice" for e in events) == 1
    # The model saw the note in the tool result itself.
    tool_msg = mock.REQUESTS[3]["messages"][-1]
    assert tool_msg["role"] == "tool" and "3 times in a row" in tool_msg["content"]
    assert agent.stats["repeats"] == 3


async def test_a_different_call_resets_the_repeat_count(mock_ollama_host, mock, proj):
    read = tc("read_file", path="app.py")
    mock.SCRIPT[:] = [read, read, tc("list_dir", path="."), read, read, say("Done.")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    events = await collect(agent, "read app.py")
    assert events[-1].reason == "complete" and agent.stats["repeats"] == 0
    assert not any("times in a row" in e.output for e in events if e.type == "tool_result")


async def test_edits_that_change_nothing_escalate_per_file(mock_ollama_host, mock, proj):
    same = tc("edit_file", path="app.py", old_text="def f", new_text="def f")
    other = tc("edit_file", path="util.py", old_text="x", new_text="x")
    # Different calls in between, so the same-call guard never sees a repeat.
    mock.SCRIPT[:] = [same, tc("list_dir", path="."), other, same, tc("read_file", path="app.py"), same,
                      say("Done.")]
    (proj / "util.py").write_text("x = 1\n")
    agent = make_agent(mock_ollama_host, proj, mode="full-auto")
    events = await collect(agent, "fix app.py")
    edits = [e.output for e in events if e.type == "tool_result" and "identical" in e.output]
    assert len(edits) == 4 and all("isn't in this text" in e for e in edits)
    assert ["changed nothing" in e for e in edits] == [False, False, True, True]
    assert "2 edits to app.py that changed nothing" in edits[2] and "3 edits to app.py" in edits[3]
    assert events[-1].reason == "complete"


async def test_looping_reply_is_cut_off_and_the_model_asked_to_act(mock_ollama_host, mock, proj):
    looping = [{"content": "I'll update the regex.\n"}] + [{"content": LOOP_LINE}] * 6
    mock.SCRIPT[:] = [looping, tc("list_dir", path="."), say("Done.")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    events = await collect(agent, "fix the regex")
    assert "notice" in types(events) and events[-1].reason == "complete"
    assert sum(e.type == "content" and e.text == LOOP_LINE for e in events) == 3   # stopped reading at the 3rd
    retry = mock.REQUESTS[1]["messages"]
    # History keeps the reply up to where the loop began, then asks the model to act.
    assert retry[-2] == {"role": "assistant", "content": "I'll update the regex.\n" + LOOP_LINE}
    assert retry[-1]["role"] == "user" and "repeating" in retry[-1]["content"]
    assert agent.stats["loops"] == 1


async def test_cutting_off_a_reply_closes_the_stream(mock_ollama_host, mock, proj):
    """Leaving the stream open would let Ollama keep generating the runaway reply."""
    class Tracking(OllamaBackend):
        closed = 0

        def chat_stream(self, *args, **kwargs):
            inner = super().chat_stream(*args, **kwargs)

            async def wrapped():
                try:
                    async for chunk in inner:
                        yield chunk
                finally:
                    Tracking.closed += 1
            return wrapped()

    mock.SCRIPT[:] = [[{"content": LOOP_LINE}] * 6, say("Done.")]
    backend = Tracking(mock_ollama_host)
    agent = Agent(backend, ModelManager(backend), Workspace(proj), Config(mode="read-only", model="qwen3.5:9b"))
    async for ev in agent.run("fix the regex"):
        if ev.type == "notice":
            assert Tracking.closed == 1
            break


async def test_repeated_looping_replies_stop_the_run(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [[{"content": LOOP_LINE}] * 4] * 3
    events = await collect(make_agent(mock_ollama_host, proj, mode="read-only"), "fix the regex")
    assert [t for t in types(events) if t != "content"] == ["notice", "notice", "error", "done"]


def test_repeated_lines_ignore_code_and_short_lines():
    r = RepeatedLines()
    code = "```python\n" + "    total = add_item(total, price)\n" * 4 + "```\n"
    assert not r.feed(code + "Yes.\n" * 5 + "Ran the tests: all passed.\n")
    assert not r.feed("A line long enough to count, said again.\n" * 2 + "A line long enough")
    assert not r.looping       # two copies, and the third isn't finished yet
    assert r.feed(" to count, said again.\n") and r.looping


async def test_trim_goes_by_ollamas_real_token_count(mock_ollama_host, mock, proj):
    (proj / "big.py").write_text("x = 1\n" * 900)                       # ~5,400 characters
    mock.SCRIPT[:] = [tc("read_file", path="big.py"), tc("read_file", path="app.py"),
                      tc("read_file", path="app.py", start_line=1), say("done")]
    agent = make_agent(mock_ollama_host, proj, num_ctx=8192)
    events = await collect(agent, "t")
    assert agent._token_ratio == 1.0 and "notice" not in types(events)   # fits by the estimate

    mock.PROMPT_TOKENS = 10**6                       # Ollama says the prompts are much bigger: ratio capped at 2
    mock.SCRIPT[:] = [tc("read_file", path="big.py"), tc("read_file", path="app.py"), say("done")]
    events = await collect(agent, "again")
    assert agent._token_ratio == 2.0
    assert any(e.type == "notice" and e.text.startswith("Trimmed") for e in events)


async def test_trim_placeholders_are_never_written(mock_ollama_host, mock, proj):
    async def approve(req):
        raise AssertionError("must not reach the user")

    mock.SCRIPT[:] = [tc("write_file", path="app.py", content="def greet(): … [text removed to save context; x]"),
                      tc("edit_file", path="app.py", old_text="[output removed: a later call replaced it]",
                         new_text="x"),
                      say("ok")]
    events = await collect(make_agent(mock_ollama_host, proj, approver=approve), "t")
    results = [e for e in events if e.type == "tool_result"]
    assert len(results) == 2 and all(not r.ok and "placeholder" in r.output for r in results)
    assert (proj / "app.py").read_text() == "def greet():\n    return 'hi'\n"


# ---------------------------------------------------------------- /btw

async def test_a_side_question_leaves_the_conversation_alone(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj, mode="auto-edit")
    mock.SCRIPT[:] = [tc("read_file", path="app.py"), say("It returns 'hi'."),
                      say("Because greet is tiny."),                       # the side answer
                      tc("write_file", path="new.py", content="x\n"),      # a side answer that tries to act
                      say("You're welcome.")]
    await collect(agent, "what does greet return?")
    history, stats, last = copy.deepcopy(agent.messages), dict(agent.stats), mock.REQUESTS[-1]
    agent.tell("[a queued note]")

    events = [ev async for ev in agent.side_question("why so short?", notes=["[shared output]"])]
    assert types(events) == ["content"] and events[0].text == "Because greet is tiny."
    side = mock.REQUESTS[-1]
    assert side["messages"][:-1] == history                      # the next task's prefix, word for word
    ask = side["messages"][-1]
    assert ask["role"] == "user" and ask["content"].startswith("[a queued note]\n\n[shared output]\n\n[A side")
    assert ask["content"].endswith("why so short?")
    assert (side["tools"], side["options"], side.get("think")) == (last["tools"], last["options"], last.get("think"))
    assert agent.messages == history and agent.stats == stats and agent._notes == ["[a queued note]"]

    events = [ev async for ev in agent.side_question("make a file")]
    assert types(events) == ["notice"] and "write_file" in events[0].text
    assert not (proj / "new.py").exists() and agent.messages == history

    await collect(agent, "thanks")
    sent = mock.REQUESTS[-1]["messages"]
    assert sent[:len(history)] == history and "why so short" not in str(sent) and "[a queued note]" in str(sent)


async def test_a_side_question_before_any_task(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    mock.SCRIPT[:] = [say("No task yet.")]
    assert types([ev async for ev in agent.side_question("what now?")]) == ["content"]
    system, ask = mock.REQUESTS[-1]["messages"]
    assert system["role"] == "system" and proj.resolve().as_posix() in system["content"] and ask["role"] == "user"
    assert agent.messages == []


async def test_a_side_question_needs_room(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    agent.messages[:] = [{"role": "system", "content": "s"}, {"role": "user", "content": "x " * 40_000}]
    events = [ev async for ev in agent.side_question("anything?")]
    assert types(events) == ["error"] and "/compact" in events[0].message and not mock.REQUESTS


async def test_an_empty_reply_is_asked_to_carry_on_once(mock_ollama_host, mock, proj):
    # Seen with thinking on (E11): the next reads were planned in the thinking, and the reply itself was
    # empty, which ended the task as done with nothing changed.
    agent = make_agent(mock_ollama_host, proj)
    mock.SCRIPT[:] = [[{"thinking": "I should read app.py first."}], tc("read_file", path="app.py"),
                      say("It greets.")]
    events = await collect(agent, "what does app.py do?")
    assert [e.text for e in events if e.type == "notice"] == ["The model's reply was empty; asked it to carry on."]
    assert events[-1].reason == "complete" and events[-1].steps == 3
    assert "no tool call and no answer" in mock.REQUESTS[-2]["messages"][-1]["content"]
    assert agent.stats["invalid_calls"] == 0 and agent.stats["loops"] == 0


async def test_a_second_empty_reply_ends_the_task(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    mock.SCRIPT[:] = [say(""), say("  ")]
    events = await collect(agent, "hi")
    assert types(events).count("notice") == 1
    assert events[-1].reason == "complete" and events[-1].steps == 2
