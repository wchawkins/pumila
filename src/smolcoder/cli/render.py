"""Terminal rendering of agent events, and the terminal approval prompt."""
from __future__ import annotations

import json

from prompt_toolkit import PromptSession
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax

from ..core.agent.events import ApprovalRequest, Decision, Event

PREVIEW_MAX_LINES = 80


class StopRun(Exception):  # noqa: N818 - it's a control-flow signal, not an error
    """The user chose to stop the current run (Ctrl+C or 's' at an approval prompt)."""


def _short_args(name: str, args: dict) -> str:
    if name == "run_command":
        return args.get("command", "")
    if name in ("edit_file", "write_file", "read_file"):
        extra = ""
        if name == "read_file" and args.get("start_line"):
            extra = f" :{args.get('start_line')}-{args.get('end_line', '')}"
        return f"{args.get('path', '')}{extra}"
    if name == "search":
        return f"/{args.get('pattern', '')}/" + (f" in {args['path']}" if args.get("path") else "")
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) < 100 else text[:97] + "..."


class Renderer:
    def __init__(self, console: Console | None = None, show_thinking: bool = True):
        self.console = console or Console(highlight=False)
        self.show_thinking = show_thinking
        self._stream: str | None = None       # "thinking" | "content" while streaming text

    def _end_stream(self) -> None:
        if self._stream:
            self.console.print()
            self._stream = None

    def event(self, ev: Event) -> None:
        c = self.console
        t = ev.type
        if t == "thinking":
            if not self.show_thinking:
                return
            if self._stream != "thinking":
                self._end_stream()
                c.print("[dim]thinking…[/]")
                self._stream = "thinking"
            c.print(escape(ev.text), style="dim italic", end="")
        elif t == "content":
            if self._stream != "content":
                self._end_stream()
                self._stream = "content"
            c.print(escape(ev.text), end="")
        elif t == "tool_call":
            self._end_stream()
            c.print(f"[bold cyan]●[/] [cyan]{ev.name}[/] {escape(_short_args(ev.name, ev.args))}")
        elif t == "tool_result":
            lines = ev.output.splitlines() or [""]
            first = escape(lines[0][:160])
            more = f" [dim](+{len(lines) - 1} lines)[/]" if len(lines) > 1 else ""
            style = "dim" if ev.ok else "red"
            c.print(f"  [dim]⎿[/] [{style}]{first}[/]{more}")
        elif t == "approval_request":
            self._end_stream()
            self.approval_panel(ev)
        elif t == "notice":
            self._end_stream()
            c.print(f"[yellow]› {escape(ev.text)}[/]")
        elif t == "route":
            self._end_stream()
            c.print(f"[magenta]→ {escape(ev.model)}[/] [dim]{escape(ev.reason)}[/]")
        elif t == "error":
            self._end_stream()
            c.print(f"[bold red]✗ {escape(ev.message)}[/]")
        elif t == "done":
            self._end_stream()
            s = ev.stats or {}
            rate = ""
            if s.get("eval_seconds"):
                rate = f" · {s['eval_count'] / s['eval_seconds']:.0f} tok/s"
            label = {"complete": "[green]✓ done[/]", "step_limit": "[yellow]■ step limit[/]",
                     "stopped": "[yellow]■ stopped[/]", "error": "[red]■ stopped on error[/]",
                     "denied": "[yellow]■ stopped[/]"}.get(ev.reason, ev.reason)
            c.print(f"{label} [dim]· {ev.steps} steps · {s.get('eval_count', 0)} tokens{rate}[/]")

    def approval_panel(self, req: ApprovalRequest) -> None:
        preview = req.preview or ""
        lines = preview.splitlines()
        if len(lines) > PREVIEW_MAX_LINES:
            preview = "\n".join(lines[:PREVIEW_MAX_LINES]) + f"\n… {len(lines) - PREVIEW_MAX_LINES} more lines"
        body = Syntax(preview, "diff" if req.name != "run_command" else "bash", theme="ansi_dark",
                      word_wrap=True) if preview else ""
        self.console.print(Panel(body, title=f"[bold]{escape(req.summary)}[/]", title_align="left",
                                 border_style="yellow"))


class TerminalApprover:
    """Asks in the terminal: y = yes, n = no, a = always (this session), s = stop; other text = deny with feedback."""

    def __init__(self, session: PromptSession | None = None):
        self.session = session or PromptSession()

    async def __call__(self, req: ApprovalRequest) -> Decision:
        while True:
            try:
                answer = (await self.session.prompt_async(
                    "Allow? [y]es  [n]o  [a]lways  [s]top  (or type feedback to decline): ")).strip()
            except (KeyboardInterrupt, EOFError) as e:
                raise StopRun from e
            low = answer.lower()
            if low in ("y", "yes"):
                return Decision(allow=True)
            if low in ("a", "always"):
                return Decision(allow=True, always=True)
            if low in ("s", "stop"):
                raise StopRun
            if low in ("n", "no"):
                return Decision(allow=False)
            if answer:
                return Decision(allow=False, feedback=answer)


class AutoDeny:
    """Used when there's no terminal to ask (piped input): every approval is declined."""

    async def __call__(self, req: ApprovalRequest) -> Decision:
        return Decision(allow=False, feedback="No one is available to approve actions in this session.")
