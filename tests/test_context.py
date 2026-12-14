"""Context trimming: what counts as out of date, what goes first, and how far it trims."""
from __future__ import annotations

from smolcoder.core.agent.context import (
    APPLIED,
    ELIDED,
    SUPERSEDED,
    message_tokens,
    superseded_results,
    tool_results,
    trim_tool_outputs,
)


def convo(*calls: tuple[str, dict, str]) -> list[dict]:
    """system + task, then one assistant call and its tool result per (name, args, output)."""
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "task"}]
    for name, args, out in calls:
        call = {"function": {"name": name, "arguments": args}}
        msgs.append({"role": "assistant", "content": "", "tool_calls": [call]})
        msgs.append({"role": "tool", "tool_name": name, "content": out})
    return msgs


BIG = "line\n" * 200          # 1000 characters


def test_tool_results_match_calls_in_order():
    msgs = convo(("read_file", {"path": "a.py"}, "x"))
    msgs.append({"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "search", "arguments": '{"pattern": "y"}'}},      # arguments as a JSON string
        {"function": {"name": "list_dir", "arguments": {}}}]})
    msgs += [{"role": "tool", "tool_name": "search", "content": "s"},
             {"role": "tool", "tool_name": "list_dir", "content": "l"}]
    assert tool_results(msgs) == [(3, "read_file", {"path": "a.py"}), (5, "search", {"pattern": "y"}),
                                  (6, "list_dir", {})]


def test_what_a_later_call_replaces():
    msgs = convo(("read_file", {"path": "a.py"}, BIG),                         # 3: read again later -> stale
                 ("read_file", {"path": "b.py"}, BIG),                         # 5: edited later -> stale
                 ("read_file", {"path": "a.py", "start_line": 1, "end_line": 9}, BIG),  # 7: other range, kept
                 ("run_command", {"command": "pytest -q"}, BIG),               # 9: run again -> stale
                 ("search", {"pattern": "x"}, BIG),                            # 11: other search later, kept
                 ("read_file", {"path": "./a.py"}, BIG),                       # 13: same file as 3
                 ("edit_file", {"path": "b.py", "old_text": "a", "new_text": "b"}, "Edited b.py"),
                 ("run_command", {"command": "pytest -q"}, BIG),
                 ("search", {"pattern": "z"}, BIG))
    assert superseded_results(msgs) == {3, 5, 9}


def test_trim_cuts_replaced_output_first_then_oldest_and_stops_at_the_limit():
    msgs = convo(("read_file", {"path": "old.py"}, BIG),     # 3: oldest
                 ("read_file", {"path": "a.py"}, BIG),       # 5: read again below -> replaced
                 ("read_file", {"path": "c.py"}, BIG),       # 7
                 ("read_file", {"path": "d.py"}, BIG),       # 9
                 ("read_file", {"path": "a.py"}, BIG),       # 11
                 ("read_file", {"path": "e.py"}, BIG))       # 13: newest
    full = message_tokens(msgs)
    assert trim_tool_outputs(msgs, limit=full - 100) == 1                    # one cut is enough: the replaced one
    assert msgs[5]["content"].endswith(SUPERSEDED) and msgs[3]["content"] == BIG
    assert trim_tool_outputs(msgs, limit=full - 400) == 1                    # then the oldest
    assert msgs[3]["content"].endswith(ELIDED) and msgs[3]["content"].startswith("line\n")


def test_trim_never_cuts_the_two_newest_and_scales_by_the_ratio():
    msgs = convo(*[("read_file", {"path": f"f{i}.py"}, BIG) for i in range(6)])
    assert trim_tool_outputs(msgs, limit=0) == 4                             # everything but the 2 newest
    assert msgs[-1]["content"] == BIG and msgs[-3]["content"] == BIG
    msgs = convo(*[("read_file", {"path": f"f{i}.py"}, BIG) for i in range(6)])
    est = message_tokens(msgs)
    assert trim_tool_outputs(msgs, limit=est) == 0                           # fits as estimated...
    assert trim_tool_outputs(msgs, limit=est, ratio=1.3) > 0                 # ...but not at real token counts
    assert trim_tool_outputs(msgs, limit=10**6) == 0 and trim_tool_outputs(convo(), limit=0) == 0


def test_trim_shortens_old_edits_after_outputs_but_not_the_newest_calls():
    edit = {"path": "a.py", "old_text": "def f():\n" + "    pass\n" * 100,
            "new_text": "def f():\n" + "    return 1\n" * 100}
    msgs = convo(("edit_file", dict(edit), "Edited a.py"),
                 *[("read_file", {"path": f"f{i}.py"}, "x" * 300) for i in range(4)])   # small outputs: nothing to cut
    assert trim_tool_outputs(msgs, limit=0) == 1
    args = msgs[2]["tool_calls"][0]["function"]["arguments"]
    assert args["path"] == "a.py" and args["old_text"].startswith("def f(): …") and args["new_text"].endswith(APPLIED)
    assert trim_tool_outputs(msgs, limit=0) == 0                                 # already short: no change
    recent = convo(("edit_file", dict(edit), "Edited a.py"))
    assert trim_tool_outputs(recent, limit=0) == 0                               # among the 4 newest calls: kept
