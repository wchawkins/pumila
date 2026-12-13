"""Front matter: a block of `key: value` lines between two `---` lines at the top of a file.

    ---
    title: "Hello: world"
    date: 2024-05-02
    tags: [python, web]
    draft: false
    ---
    The body, in Markdown.

Values may be quoted strings, [lists], true/false, or whole numbers; anything else is a string.
"""
from __future__ import annotations

import re

from .errors import FrontMatterError

_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def split(text: str, name: str = "<text>") -> tuple[dict, str]:
    """Returns (metadata, body). Text without front matter has empty metadata."""
    if not text.startswith("---\n"):
        return {}, text
    lines = text.split("\n")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise FrontMatterError(f"{name}: the front matter has no closing ---") from None
    meta: dict = {}
    for number, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or not _KEY.match(key):
            raise FrontMatterError(f"{name}, line {number}: expected 'key: value', got {line!r}")
        meta[key] = parse_value(value.strip())
    return meta, "\n".join(lines[end + 1:]).lstrip("\n")


def parse_value(value: str):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1].replace("\\" + value[0], value[0])
    if value.startswith("[") and value.endswith("]"):
        return [parse_value(item.strip()) for item in _split_list(value[1:-1]) if item.strip()]
    if value in ("true", "false"):
        return value == "true"
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def _split_list(inner: str) -> list[str]:
    """Split on commas that aren't inside quotes."""
    items, current, quote = [], [], ""
    for ch in inner:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ",":
            items.append("".join(current))
            current = []
            continue
        current.append(ch)
    items.append("".join(current))
    return items
