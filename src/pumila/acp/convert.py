"""Pure mappings between pumila's agent events and ACP's shapes."""
from __future__ import annotations

import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..core.text import truncate_middle

# How much of a file the user attached to a prompt goes into the task. The context window is small.
ATTACHED_MAX_CHARS = 6000
ATTACHED_MAX_LINES = 200

TOOL_KINDS = {"read_file": "read", "list_dir": "read", "repo_map": "read", "search": "search",
              "edit_file": "edit", "write_file": "edit", "run_command": "execute", "browser": "execute",
              "read_web": "fetch"}

STOP_REASONS = {"complete": "end_turn", "denied": "end_turn", "error": "end_turn",
                "step_limit": "max_turn_requests", "stopped": "cancelled"}

MODE_INFO = {
    "read-only": ("Read only", "Reads and answers; no edits or commands"),
    "ask": ("Ask", "Asks before every edit and command"),
    "auto-edit": ("Auto-edit", "Edits files without asking; asks before commands"),
    "full-auto": ("Full auto", "Edits files and runs commands without asking"),
}


def tool_kind(name: str) -> str:
    return TOOL_KINDS.get(name, "other")


def stop_reason(done_reason: str) -> str:
    return STOP_REASONS.get(done_reason, "end_turn")


def text(t: str) -> dict[str, Any]:
    return {"type": "text", "text": t}


def text_content(t: str) -> dict[str, Any]:
    """A text block inside a tool call."""
    return {"type": "content", "content": text(t)}


def fenced(t: str, lang: str = "") -> str:
    fence = "```"
    while fence in t:
        fence += "`"
    return f"{fence}{lang}\n{t}\n{fence}"


def uri_to_path(uri: str) -> Path | None:
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme != "file":
        return None
    return Path(urllib.request.url2pathname(parsed.path))


def display_path(uri: str, root: Path) -> str:
    """A file the user mentioned, as the model should see it: relative to the root when inside it."""
    path = uri_to_path(uri)
    if path is None:
        return uri
    try:
        return path.resolve().relative_to(root).as_posix() or "."
    except ValueError:
        return path.as_posix()


def prompt_to_task(blocks: list[dict[str, Any]], root: Path) -> str:
    """The prompt's content blocks as one task. Mentions stay inline as paths; the text of attached
    files goes after the request, trimmed and labelled as data."""
    pieces: list[tuple[str, bool]] = []          # (text, is a mention)
    attached: list[str] = []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            pieces.append((str(block.get("text") or ""), False))
        elif kind == "resource_link":
            pieces.append((f"`{display_path(str(block.get('uri') or block.get('name') or ''), root)}`", True))
        elif kind == "resource":
            res = block.get("resource") or {}
            name = display_path(str(res.get("uri") or ""), root)
            pieces.append((f"`{name}`", True))
            if isinstance(res.get("text"), str):
                body = truncate_middle(res["text"], max_chars=ATTACHED_MAX_CHARS, max_lines=ATTACHED_MAX_LINES)
                attached.append(f"Contents of `{name}` (attached by the user):\n{fenced(body)}")
    out = ""
    prev_mention = False
    for piece, mention in pieces:
        # Keep a mention from running into the words around it.
        if out and piece and (mention or prev_mention) and not out[-1].isspace() and not piece[0].isspace():
            out += " "
        out += piece
        prev_mention = mention
    task = out.strip()
    if attached:
        task = "\n\n".join([task, *attached]).strip()
    return task
