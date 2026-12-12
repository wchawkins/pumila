"""Keeping the conversation inside a small context window.

Two stages, cheapest first:
1. Elide old tool outputs (file contents, command output) that the model has
   already acted on. This usually frees most of the space and costs nothing.
2. If still over budget, ask the model to summarise the older turns
   (prompts/compact.md) and replace them with that summary.
"""
from __future__ import annotations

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


def elide_old_tool_outputs(messages: list[dict], keep_recent: int = 4, min_chars: int = 400) -> int:
    """Replace the content of old, large tool results. Returns how many were elided.

    The most recent `keep_recent` tool results stay intact, since the model is
    still working with them.
    """
    tool_idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    elided = 0
    for i in tool_idx[:-keep_recent] if keep_recent else tool_idx:
        content = messages[i].get("content") or ""
        if len(content) >= min_chars and content != ELIDED:
            first_line = content.splitlines()[0][:120] if content else ""
            messages[i] = {**messages[i], "content": f"{first_line}\n{ELIDED}"}
            elided += 1
    return elided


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
