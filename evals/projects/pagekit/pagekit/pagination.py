"""Splitting the post list into index pages: /, /page/2/, /page/3/, …"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Paginator:
    number: int
    total: int
    items: list
    url: str
    prev_url: str = ""
    next_url: str = ""


def page_url(number: int, first: str = "/") -> str:
    return first if number == 1 else f"{first}page/{number}/"


def paginate(items: list, per_page: int, first: str = "/") -> list[Paginator]:
    """Always at least one page, so an empty site still gets an index."""
    chunks = [items[i:i + per_page] for i in range(0, len(items), per_page)] or [[]]
    total = len(chunks)
    return [Paginator(number=n, total=total, items=chunk, url=page_url(n, first),
                      prev_url=page_url(n - 1, first) if n > 1 else "",
                      next_url=page_url(n + 1, first) if n < total else "")
            for n, chunk in enumerate(chunks, start=1)]
