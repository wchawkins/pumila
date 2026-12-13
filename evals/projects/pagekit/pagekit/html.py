"""Small HTML helpers."""
from __future__ import annotations

import html
import re

_TAG = re.compile(r"<[^>]+>")
_PARAGRAPH = re.compile(r"<p>(.*?)</p>", re.S)


def escape(text: str) -> str:
    return html.escape(str(text), quote=True)


def strip_tags(markup: str) -> str:
    return html.unescape(_TAG.sub("", markup))


def truncate_words(text: str, words: int) -> str:
    parts = text.split()
    return " ".join(parts) if len(parts) <= words else " ".join(parts[:words]) + "…"


def excerpt(markup: str, words: int) -> str:
    """The first paragraph of rendered HTML, as plain text, cut to a number of words."""
    m = _PARAGRAPH.search(markup)
    return truncate_words(strip_tags(m.group(1) if m else markup), words)
