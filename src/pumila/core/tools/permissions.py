"""Which tool calls need the user's approval.

Modes, from safest to least safe:
  read-only   only read tools; writes and commands are refused
  ask         reads run freely; every write and command asks first (default)
  auto-edit   writes run freely; commands ask first
  full-auto   nothing asks (use only in a throwaway checkout or container)

Only the user can choose the mode (CLI flag or user config). A project's
own .pumila/config.toml can never loosen it, because a cloned repo is
untrusted input.
"""
from __future__ import annotations

from typing import Literal

from .base import Risk

Mode = Literal["read-only", "ask", "auto-edit", "full-auto"]
MODES: tuple[Mode, ...] = ("read-only", "ask", "auto-edit", "full-auto")
Verdict = Literal["allow", "ask", "deny"]


class Permissions:
    def __init__(self, mode: Mode = "ask"):
        if mode not in MODES:
            raise ValueError(f"Unknown mode {mode!r}; choose one of {', '.join(MODES)}")
        self.mode: Mode = mode
        self.always_allowed: set[str] = set()   # tools (or "tool site") allowed for this session

    def check(self, tool_name: str, risk: Risk) -> Verdict:
        if risk == "read":
            return "allow"
        if self.mode == "read-only":
            return "deny"
        if self.mode == "full-auto" or tool_name in self.always_allowed:
            return "allow"
        if self.mode == "auto-edit" and risk == "write":
            return "allow"
        return "ask"

    def allow_always(self, tool_name: str) -> None:
        self.always_allowed.add(tool_name)
