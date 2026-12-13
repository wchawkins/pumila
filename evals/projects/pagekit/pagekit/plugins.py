"""Hooks for extending a build without changing pagekit.

    from pagekit import plugins

    @plugins.hook("page_loaded")
    def shout(page, config):
        page.title = page.title.upper()

Events: page_loaded(page, config), page_rendered(page, html) -> html or None, build_done(site, report).
"""
from __future__ import annotations

from collections.abc import Callable

EVENTS = ("page_loaded", "page_rendered", "build_done")
_hooks: dict[str, list[Callable]] = {event: [] for event in EVENTS}


def hook(event: str):
    if event not in _hooks:
        raise ValueError(f"unknown event {event!r}; events: {', '.join(EVENTS)}")

    def register(fn: Callable) -> Callable:
        _hooks[event].append(fn)
        return fn
    return register


def run(event: str, *args):
    """Call every hook for an event; returns the last non-None result."""
    result = None
    for fn in _hooks[event]:
        out = fn(*args)
        if out is not None:
            result = out
    return result


def clear() -> None:
    for hooks in _hooks.values():
        hooks.clear()
