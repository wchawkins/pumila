"""Tool definitions: schema, risk level, execution and approval preview."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import jsonschema

from .sandbox import Workspace

Risk = Literal["read", "write", "exec"]


@dataclass
class ToolOutput:
    ok: bool
    text: str
    changed_files: list[str] = field(default_factory=list)


@dataclass
class ToolContext:
    workspace: Workspace
    command_timeout: float = 120.0


RunFn = Callable[[dict[str, Any], ToolContext], Awaitable[ToolOutput]]
PreviewFn = Callable[[dict[str, Any], ToolContext], Awaitable[str]]
SummaryFn = Callable[[dict[str, Any]], str]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]    # JSON Schema for the arguments
    risk: Risk
    run: RunFn
    summary: SummaryFn            # one line for approval prompts and logs
    preview: PreviewFn | None = None
    always_for: SummaryFn | None = None    # what "don't ask again" covers (a website), if not the whole tool

    def schema_for_model(self) -> dict[str, Any]:
        """The Ollama/OpenAI `tools` entry."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}

    def validate(self, args: Any) -> str | None:
        """Return a short, model-readable error, or None if the arguments are valid."""
        if not isinstance(args, dict):
            return f"Arguments for {self.name} must be a JSON object."
        try:
            jsonschema.validate(args, self.parameters)
        except jsonschema.ValidationError as e:
            where = "/".join(str(p) for p in e.absolute_path) or "arguments"
            required = self.parameters.get("required", [])
            props = ", ".join(f"{k}{'*' if k in required else ''}" for k in self.parameters["properties"])
            return f"Invalid {where}: {e.message}. {self.name} takes: {props} (* = required)."
        return None


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self, risks: set[Risk] | None = None) -> list[dict[str, Any]]:
        return [t.schema_for_model() for t in self._tools.values() if risks is None or t.risk in risks]
