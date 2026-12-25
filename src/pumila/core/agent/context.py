"""Keeping the conversation inside a small context window.

Two stages, cheapest first:
1. Cut tool outputs (file contents, command output): first those a later call
   replaced, then the oldest, down to well below the budget, so it happens
   seldom (each trim makes Ollama process the whole prompt again).
2. If still over budget, ask the model to summarise the older turns
   (prompts/compact.md) and replace them with that summary.
"""
from __future__ import annotations

import json

from ..text import estimate_tokens

ELIDED = "[output removed to save context; call the tool again if you need it]"


def message_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        total += 4 + estimate_tokens(m.get("content") or "")
        for call in m.get("tool_calls") or []:
            total += estimate_tokens(str(call.get("function", {}).get("arguments", "")))
    return total


def budget_for(num_ctx: int, tools_tokens: int) -> int:
    """Tokens available for the conversation: leave room for tool schemas and the reply."""
    reply_reserve = min(4096, num_ctx // 4)
    return max(1024, num_ctx - reply_reserve - tools_tokens)


SUPERSEDED = "[output removed: a later call replaced it]"
TRIM_TARGET = 0.5   # trim to half the budget: each trim makes Ollama process the whole prompt again


def tool_results(messages: list[dict]) -> list[tuple[int, str, dict]]:
    """(message index, tool name, call arguments) for each tool result, matched to its call in order."""
    out: list[tuple[int, str, dict]] = []
    pending: list[dict] = []
    for i, m in enumerate(messages):
        if m.get("role") == "assistant":
            pending = [c.get("function") or {} for c in m.get("tool_calls") or []]
        elif m.get("role") == "tool":
            fn = pending.pop(0) if pending else {}
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            out.append((i, m.get("tool_name") or fn.get("name") or "", args if isinstance(args, dict) else {}))
    return out


def _path(args: dict) -> str:
    return str(args.get("path") or ".").removeprefix("./")


def _call_key(name: str, args: dict) -> tuple | None:
    """Calls with the same key return the same thing, so only the latest result matters."""
    if name == "read_file":
        return ("read", _path(args), args.get("start_line"), args.get("end_line"))
    if name == "run_command":
        return ("run", args.get("command"), bool(args.get("background")))
    if name in ("search", "list_dir", "repo_map", "read_web"):
        return (name, json.dumps(args, sort_keys=True))
    if name == "browser":
        return (name,)                   # one page is open at a time: only its latest state is current
    return None


def superseded_results(messages: list[dict]) -> set[int]:
    """Tool results a later call made out of date: the same read, command, search or listing again,
    or a file read that was later edited or rewritten."""
    results = tool_results(messages)
    stale: set[int] = set()
    for n, (i, name, args) in enumerate(results):
        key = _call_key(name, args)
        for _, later, later_args in results[n + 1:]:
            if (key and _call_key(later, later_args) == key) or (
                    name == "read_file" and later in ("edit_file", "write_file") and _path(later_args) == _path(args)):
                stale.add(i)
                break
    return stale


EDIT_ARGS = {"edit_file": ("old_text", "new_text"), "write_file": ("content",)}
APPLIED = "… [text removed to save context; the change is in the file]"
# Parts of the notes above; a model may copy them from its history into a new edit or file.
TRIM_MARKERS = ("[text removed to save context", "[output removed")


def _shorten_call(call: dict, min_chars: int) -> bool:
    """Shorten the text arguments of a past edit_file/write_file call. Returns whether it changed."""
    fn = call.get("function") or {}
    args = fn.get("arguments")
    keys = EDIT_ARGS.get(fn.get("name") or "")
    if not keys or not isinstance(args, dict):
        return False
    if sum(len(str(args.get(k) or "")) for k in keys) < min_chars or str(args.get(keys[-1]) or "").endswith(APPLIED):
        return False
    short = {**args}
    for k in keys:
        text = str(args.get(k) or "")
        short[k] = (text.splitlines()[0][:80] + " " if text.strip() else "") + APPLIED
    call["function"] = {**fn, "arguments": short}
    return True


def trim_tool_outputs(messages: list[dict], limit: int, ratio: float = 1.0, keep_recent: int = 4,
                      min_keep: int = 2, min_chars: int = 400) -> int:
    """Cut large tool outputs, and the text of past edits, until the conversation's tokens
    (estimate x `ratio`) fit `limit`.

    Ollama reuses the prompt only when a request extends the previous one, so every trim costs a
    full re-read of the prompt: trim seldom, and well below the budget (the caller's `limit`).
    Order: outputs a later call replaced (any age); then the oldest outputs outside the
    `keep_recent` newest; then the text of edit_file/write_file calls outside the `keep_recent`
    newest calls (the change is already in the file); then the older of the newest outputs.
    The `min_keep` newest outputs are never cut. Returns how many items were cut.
    """
    def fits() -> bool:
        return message_tokens(messages) * ratio <= limit

    results = [i for i, _, _ in tool_results(messages)]
    calls = [(i, c) for i, m in enumerate(messages) if m.get("role") == "assistant"
             for c in m.get("tool_calls") or []]
    if fits():
        return 0
    stale = superseded_results(messages)
    protected = set(results[-min_keep:]) if min_keep else set()
    recent = set(results[-keep_recent:]) if keep_recent else set()
    old_calls = calls[:-keep_recent] if keep_recent else calls
    order: list[tuple[str, object]] = (
        [("out", i) for i in results if i in stale]
        + [("out", i) for i in results if i not in stale and i not in recent]
        + [("call", c) for _, c in old_calls]
        + [("out", i) for i in results if i not in stale and i in recent])
    cut = 0
    for kind, item in order:
        if fits():
            break
        if kind == "call":
            cut += _shorten_call(item, min_chars)  # type: ignore[arg-type]
            continue
        i = item  # type: ignore[assignment]
        content = messages[i].get("content") or ""
        if (i in protected and i not in stale) or len(content) < min_chars or content.endswith((ELIDED, SUPERSEDED)):
            continue
        first_line = content.splitlines()[0][:120] if content else ""
        messages[i] = {**messages[i], "content": f"{first_line}\n{SUPERSEDED if i in stale else ELIDED}"}
        cut += 1
    return cut


def split_for_summary(messages: list[dict], keep_last: int = 6) -> tuple[list[dict], list[dict], list[dict]]:
    """Split into (head, middle, tail): head = system + first user message, tail = recent turns.

    The tail starts at a user or assistant message so tool results are never
    separated from the call that produced them.
    """
    head_end = 1
    while head_end < len(messages) and messages[head_end].get("role") != "user":
        head_end += 1
    head_end = min(head_end + 1, len(messages))
    start = max(head_end, len(messages) - keep_last)
    while start < len(messages) and messages[start].get("role") == "tool":
        start += 1
    return messages[:head_end], messages[head_end:start], messages[start:]


def render_for_summary(messages: list[dict], max_chars: int = 24000) -> str:
    lines = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            lines.append(f"[tool {m.get('tool_name', '')} result] {(m.get('content') or '')[:600]}")
        elif m.get("tool_calls"):
            calls = ", ".join(f"{c['function']['name']}({c['function'].get('arguments')})"[:300]
                              for c in m["tool_calls"])
            text = (m.get("content") or "").strip()
            lines.append(f"[assistant] {text} -> calls: {calls}")
        else:
            lines.append(f"[{role}] {(m.get('content') or '')[:1500]}")
    text = "\n".join(lines)
    return text[-max_chars:]
