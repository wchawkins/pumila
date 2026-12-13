"""A small Markdown renderer: the parts of Markdown that posts on this site use.

Blocks: paragraphs, # headings (with ids), ``` code fences, > quotes, - and 1. lists, --- rules.
Inline: `code`, **bold**, *italic* or _italic_, [links](url) and ![images](src).
All text is HTML-escaped first, so raw HTML in a post is shown, not run.
"""
from __future__ import annotations

import re

from .html import escape
from .slugs import slugify

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_CODE_SPAN = re.compile(r"`([^`]+)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])[*_](?![\s*_])(.+?)(?<![\s*_])[*_](?![\w*])")
_SAFE_URL = re.compile(r"^(https?://|/|#|mailto:|[\w.-]+(/|$))", re.I)


def _url(raw: str) -> str:
    return raw if _SAFE_URL.match(raw) else "#"


def inline(text: str) -> str:
    """Render inline Markdown in one line or paragraph of text."""
    spans: list[str] = []

    def keep(m: re.Match) -> str:
        spans.append(f"<code>{escape(m.group(1))}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = _CODE_SPAN.sub(keep, text)       # code spans are literal: set them aside first
    text = escape(text)
    text = _IMAGE.sub(lambda m: f'<img src="{_url(m.group(2))}" alt="{m.group(1)}">', text)
    text = _LINK.sub(lambda m: f'<a href="{_url(m.group(2))}">{m.group(1)}</a>', text)
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    text = _ITALIC.sub(r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)


def _starts_block(line: str) -> bool:
    return bool(line.startswith(("```", ">")) or _HEADING.match(line) or _RULE.match(line)
                or _BULLET.match(line) or _NUMBER.match(line))


def render(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("```"):
            lang = line[3:].strip()
            code = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1                                   # the closing fence (or the end)
            cls = f' class="language-{escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{escape(chr(10).join(code))}</code></pre>")
        elif m := _HEADING.match(line):
            level, title = len(m.group(1)), m.group(2)
            out.append(f'<h{level} id="{slugify(title)}">{inline(title)}</h{level}>')
            i += 1
        elif _RULE.match(line):
            out.append("<hr>")
            i += 1
        elif line.startswith(">"):
            quoted = []
            while i < len(lines) and lines[i].startswith(">"):
                quoted.append(lines[i][1:].removeprefix(" "))
                i += 1
            out.append(f"<blockquote>\n{render(chr(10).join(quoted))}\n</blockquote>")
        elif _BULLET.match(line) or _NUMBER.match(line):
            pattern, tag = (_BULLET, "ul") if _BULLET.match(line) else (_NUMBER, "ol")
            items = []
            while i < len(lines) and (m := pattern.match(lines[i])):
                items.append(m.group(1))
                i += 1
                while i < len(lines) and lines[i].startswith("  ") and lines[i].strip():   # wrapped item
                    items[-1] += " " + lines[i].strip()
                    i += 1
            out.append(f"<{tag}>\n" + "\n".join(f"<li>{inline(x)}</li>" for x in items) + f"\n</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not (para and _starts_block(lines[i])):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{inline(' '.join(para))}</p>")
    return "\n".join(out)

