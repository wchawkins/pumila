"""Typed events produced by the agent loop.

Every interface (CLI, web UI, IDE adapters) renders the same stream of
events, so this module is the contract between the engine and its
front-ends. Each event serialises to a flat dict with a `type` field;
the web UI receives these as NDJSON lines.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass
class Event:
    type: str = field(init=False)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Thinking(Event):
    text: str
    type: str = field(default="thinking", init=False)


@dataclass
class Content(Event):
    text: str
    type: str = field(default="content", init=False)


@dataclass
class ToolCall(Event):
    id: str
    name: str
    args: dict[str, Any]
    type: str = field(default="tool_call", init=False)


@dataclass
class ApprovalRequest(Event):
    """The loop is waiting for the user to allow or deny a tool call."""

    id: str
    name: str
    args: dict[str, Any]
    summary: str          # one line, e.g. "Edit src/app.py" or "Run: pytest -q"
    preview: str = ""     # unified diff for edits, the command for run_command
    always_for: str = ""  # "always allow" covers only this (a website), not every call of the tool
    type: str = field(default="approval_request", init=False)


@dataclass
class ToolResult(Event):
    id: str
    name: str
    ok: bool
    output: str           # what the model sees (already truncated)
    type: str = field(default="tool_result", init=False)


@dataclass
class Notice(Event):
    text: str
    type: str = field(default="notice", init=False)


@dataclass
class Route(Event):
    """Which model handles this task, and why (from the router or a manual choice)."""

    model: str
    reason: str
    type: str = field(default="route", init=False)


@dataclass
class Error(Event):
    message: str
    type: str = field(default="error", init=False)


DoneReason = Literal["complete", "step_limit", "stopped", "error", "denied"]


@dataclass
class Done(Event):
    reason: DoneReason
    steps: int = 0
    stats: dict[str, Any] = field(default_factory=dict)
    type: str = field(default="done", init=False)


@dataclass
class Decision:
    """The user's answer to an ApprovalRequest."""

    allow: bool
    always: bool = False          # allow this tool for the rest of the session
    feedback: str = ""            # optional note passed to the model when denying
