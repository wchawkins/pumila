"""Terminal rendering of agent events, and the terminal approval prompt."""
from __future__ import annotations

import json
import re
import time
from typing import ClassVar

from prompt_toolkit import PromptSession
from rich.console import Console, ConsoleOptions, RenderResult
from rich.live import Live
from rich.markdown import Heading, Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.spinner import Spinner
from rich.syntax import Syntax
from rich.text import Text

from ..core.agent.events import ApprovalRequest, Decision, Event
from ..core.tools.edit import unified_diff
from ..core.tools.sandbox import SandboxError, Workspace

PREVIEW_MAX_LINES = 80
WRITE_TOOLS = ("edit_file", "write_file")
_SNAPSHOT_MAX_BYTES = 200_000         # don't diff huge files in the terminal
_LIST_START = re.compile(r"\s*([-*+]|\d+[.)])\s")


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


class _LeftHeading(Heading):
    LEVEL_ALIGN: ClassVar = dict.fromkeys(("h1", "h2", "h3", "h4", "h5", "h6"), "left")


class _Markdown(Markdown):
    elements: ClassVar = {**Markdown.elements, "heading_open": _LeftHeading}


def _in_fence(text: str) -> bool:
    return sum(line.lstrip().startswith("```") for line in text.splitlines()) % 2 == 1


class MarkdownBlocks:
    """Splits streamed markdown into finished blocks (paragraphs, lists, whole code fences).

    Each block is rendered once, when it's complete. Nothing is redrawn, so a reply
    taller than the terminal can't garble the output. A long block outside a code fence
    is let out early at a line break (a "continuation"), so a slow model's long paragraph
    doesn't leave the screen blank: in the evals, gemma4 once went 2,000 characters
    (about 45 s) without a blank line.
    """

    EARLY = 300     # characters of an unfinished block before part of it is shown

    def __init__(self) -> None:
        self._buf = ""
        self._continuing = False    # the next piece continues a block already partly shown

    def feed(self, text: str) -> list[tuple[str, bool]]:
        """Returns (text, continues_previous) pieces that are ready to render."""
        self._buf += text
        pieces: list[tuple[str, bool]] = []
        start = 0
        while (end := self._buf.find("\n\n", start)) != -1:
            block = self._buf[:end]
            if _in_fence(block):        # a blank line inside a code fence doesn't end the block
                start = end + 2
                continue
            if block.strip():
                pieces.append((block, self._continuing))
            self._continuing = False
            self._buf = self._buf[end + 2:].lstrip("\n")
            start = 0
        if len(self._buf) >= self.EARLY and "\n" in self._buf and not _in_fence(self._buf):
            cut = self._buf.rindex("\n")
            if self._buf[:cut].strip():
                pieces.append((self._buf[:cut], self._continuing))
                self._continuing = True
            self._buf = self._buf[cut + 1:]
        return pieces

    def flush(self) -> tuple[str, bool]:
        rest, self._buf = self._buf, ""
        piece = (rest, self._continuing)
        self._continuing = False
        return piece


def working_label(name: str, args: dict) -> str:
    """What the spinner says while a tool runs."""
    path = str(args.get("path") or "")
    if name == "run_command":
        cmd = str(args.get("command") or "")
        return f"Running {cmd if len(cmd) <= 50 else cmd[:47] + '…'}"
    if name == "read_file":
        return f"Reading {path}"
    if name in ("edit_file", "write_file"):
        return f"Editing {path}"
    if name == "search":
        return "Searching the code"
    if name in ("list_dir", "repo_map"):
        return "Looking around the project"
    return f"Running {name}"


class Working:
    """A spinner, what's happening, and for how long; rendered afresh on every refresh, so the seconds tick."""

    def __init__(self, label: str):
        self.label = label
        self.since = time.monotonic()
        self._spinner = Spinner("dots", style="cyan")

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        secs = time.monotonic() - self.since
        text = Text(f"{self.label}…", style="cyan")
        if secs >= 3:
            text.append(f" {_elapsed(secs)}", style="dim")
        text.append(" · Ctrl+C to stop", style="dim")
        self._spinner.update(text=text)
        yield self._spinner.render(console.get_time())


def _elapsed(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 60 else f"{int(seconds // 60)} min {seconds % 60:.0f} s"


class Renderer:
    def __init__(self, console: Console | None = None, show_thinking: bool = True,
                 workspace: Workspace | None = None, markdown: bool | None = None,
                 spinner: bool | None = None):
        self.console = console or Console(highlight=False)
        self.show_thinking = show_thinking
        self.workspace = workspace             # lets auto-approved file writes show a diff
        # Render replies as markdown in a terminal; keep plain text when output is piped.
        self.markdown = self.console.is_terminal if markdown is None else markdown
        # A spinner while waiting, so a slow model never looks stuck. Terminal only.
        self.spinner = self.console.is_terminal if spinner is None else spinner
        self._live: Live | None = None
        self._working: Working | None = None
        self._stream: str | None = None       # "thinking" | "content" while streaming text
        self._md = MarkdownBlocks()
        self._md_blocks = 0
        self._shown: set[str] = set()          # calls whose diff was shown in an approval panel
        self._declined: set[str] = set()       # calls the user said no to in the menu
        self._before: dict[str, tuple[str, str]] = {}   # write_file call id -> (path, text before)
        self._started: float | None = None

    def start(self) -> None:
        """Call when a task starts, so the summary line can show the elapsed time."""
        self._started = time.monotonic()
        self.working("Thinking")

    def working(self, label: str) -> None:
        """Show (or relabel) the spinner. Printing still works while it's shown: rich keeps it at the bottom."""
        if not self.spinner:
            return
        if self._working is None or self._working.label != label:
            self._working = Working(label)
        if self._live is None:
            self._live = Live(self._working, console=self.console, refresh_per_second=8, transient=True)
            self._live.start()
        else:
            self._live.update(self._working)

    def idle(self) -> None:
        """Hide the spinner: before a prompt, raw streamed text, or the end of a run."""
        if self._live is not None:
            self._live.stop()
            self._live = None
            self._working = None

    def _end_stream(self) -> None:
        if self._stream == "content" and self.markdown:
            self._print_markdown(*self._md.flush())
        elif self._stream:
            self.console.print()
        self._stream = None
        self._md_blocks = 0

    def _print_markdown(self, block: str, continues: bool = False) -> None:
        if not block.strip():
            return
        # One blank line between blocks; none inside a block shown in pieces; rich adds its own before lists.
        if self._md_blocks and not continues and not _LIST_START.match(block):
            self.console.print()
        self.console.print(_Markdown(block))
        self._md_blocks += 1

    def _snapshot(self, call_id: str, args: dict) -> None:
        """Before a write_file runs, remember the file, so the result can show what changed."""
        if self.workspace is None:
            return
        try:
            path = self.workspace.resolve(args.get("path", ""), for_write=True)
            before = ""
            if path.is_file():
                if path.stat().st_size > _SNAPSHOT_MAX_BYTES:
                    return
                before = path.read_text(encoding="utf-8", errors="replace")
            self._before[call_id] = (self.workspace.rel(path), before)
        except (SandboxError, OSError, ValueError):
            pass

    def _result_diff(self, ev: Event) -> str:
        """The diff of a file change that the user hasn't seen in an approval panel."""
        if ev.id in self._shown or not ev.ok or ev.name not in WRITE_TOOLS:
            return ""
        if ev.name == "edit_file":
            return "\n".join(ev.output.splitlines()[1:])     # edit results carry their own diff
        rel, before = self._before.pop(ev.id, (None, ""))
        if rel is None or self.workspace is None:
            return ""
        try:
            after = (self.workspace.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return unified_diff(rel, before, after)

    def _diff_panel(self, title: str, diff: str, border: str) -> None:
        lines = diff.splitlines()
        if len(lines) > PREVIEW_MAX_LINES:
            diff = "\n".join(lines[:PREVIEW_MAX_LINES]) + f"\n… {len(lines) - PREVIEW_MAX_LINES} more lines"
        self.console.print(Panel(Syntax(diff, "diff", theme="ansi_dark", word_wrap=True),
                                 title=f"[bold]{escape(title)}[/]", title_align="left", border_style=border))

    def event(self, ev: Event) -> None:
        c = self.console
        t = ev.type
        if t == "thinking":
            if not self.show_thinking:
                return
            self.idle()                       # raw streamed text and a live spinner don't mix
            if self._stream != "thinking":
                self._end_stream()
                c.print("[dim]thinking…[/]")
                self._stream = "thinking"
            c.print(escape(ev.text), style="dim italic", end="")
        elif t == "content":
            if self._stream != "content":
                self._end_stream()
                self._stream = "content"
            if self.markdown:
                self.working("Writing")       # blocks appear when finished; keep showing progress meanwhile
                for block, continues in self._md.feed(ev.text):
                    self._print_markdown(block, continues)
            else:
                self.idle()
                c.print(escape(ev.text), end="")
        elif t == "tool_call":
            self._end_stream()
            c.print(f"[bold cyan]●[/] [cyan]{ev.name}[/] {escape(_short_args(ev.name, ev.args))}")
            if ev.name == "write_file":
                self._snapshot(ev.id, ev.args)
            self.working(working_label(ev.name, ev.args))
        elif t == "tool_result":
            lines = ev.output.splitlines() or [""]
            diff = self._result_diff(ev)
            if ev.id in self._declined:       # the menu already recorded the answer; the model's note isn't for you
                self._declined.discard(ev.id)
                self._before.pop(ev.id, None)
                c.print("  [dim]⎿ Skipped[/]")
            elif diff:
                self._diff_panel(lines[0], diff, border="green")
            else:
                first = escape(lines[0][:160])
                n = len(lines) - 1
                more = f" [dim]({n} more line{'s' if n != 1 else ''})[/]" if n else ""
                style = "dim" if ev.ok else "red"
                c.print(f"  [dim]⎿[/] [{style}]{first}[/]{more}")
                self._before.pop(ev.id, None)
            self.working("Thinking")
        elif t == "approval_request":
            self.idle()                       # the approval prompt needs the terminal
            self._end_stream()
            self._shown.add(ev.id)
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
            self.idle()
            s = ev.stats or {}
            label = {"complete": "[green]✓ done[/]", "step_limit": "[yellow]■ step limit[/]",
                     "stopped": "[yellow]■ stopped[/]", "error": "[red]■ stopped on error[/]",
                     "denied": "[yellow]■ stopped[/]"}.get(ev.reason, ev.reason)
            parts = []
            if self._started is not None:
                parts.append(_elapsed(time.monotonic() - self._started))
                self._started = None
            if ev.steps:
                parts.append(f"{ev.steps} step{'s' if ev.steps != 1 else ''}")
                parts.append(f"{s.get('eval_count', 0):,} tokens")
                if s.get("eval_seconds"):
                    parts.append(f"{s['eval_count'] / s['eval_seconds']:.0f} tok/s")
            c.print(label + (f" [dim]· {' · '.join(parts)}[/]" if parts else ""))

    def declined(self, call_id: str) -> None:
        """The user said no in the menu: show a short line instead of the note sent to the model."""
        self._declined.add(call_id)

    def approval_panel(self, req: ApprovalRequest) -> None:
        preview = req.preview or ""
        lines = preview.splitlines()
        if len(lines) > PREVIEW_MAX_LINES:
            preview = "\n".join(lines[:PREVIEW_MAX_LINES]) + f"\n… {len(lines) - PREVIEW_MAX_LINES} more lines"
        body = Syntax(preview, "diff" if req.name != "run_command" else "bash", theme="ansi_dark",
                      word_wrap=True) if preview else ""
        self.console.print(Panel(body, title=f"[bold]{escape(req.summary)}[/]", title_align="left",
                                 border_style="yellow"))


# What "don't ask again" covers: every later call of that tool in this session, not just this one.
_ALWAYS = {"run_command": "commands", "edit_file": "edits", "write_file": "file writes"}


def approval_question(req: ApprovalRequest) -> str:
    path = req.args.get("path", "")
    return {"run_command": "Run this command?", "edit_file": f"Make this change to {path}?",
            "write_file": f"Write {path}?"}.get(req.name, f"Allow {req.name}?")


def approval_options(req: ApprovalRequest) -> list[tuple[str, str]]:
    kind = _ALWAYS.get(req.name, f"{req.name} calls")
    return [("yes", "Yes"), ("always", f"Yes, and don't ask again for {kind} this session"),
            ("no", "No, and tell it what to do instead"), ("stop", "Stop the task")]


async def choose(question: str, options: list[tuple[str, str]], *, tty_in=None, tty_out=None) -> str:
    """A small menu: arrows and Enter, a number, or the first letter of y(es), a(lways), n(o), s(top).
    It erases itself when done, so the caller can leave a one-line record of the answer."""
    from prompt_toolkit.application import Application
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import FormattedTextControl, Layout, Window

    sel = [0]

    def text():
        out = [("bold", f"{question}\n")]
        for i, (_, label) in enumerate(options):
            here = i == sel[0]
            out.append(("fg:ansicyan bold" if here else "", f" {'›' if here else ' '} {i + 1}. {label}\n"))
        out.append(("fg:ansibrightblack", "   ↑↓ and Enter, or press a number"))
        return out

    kb = KeyBindings()

    def pick(value):
        return lambda event: event.app.exit(result=value)

    for i, (value, _) in enumerate(options):
        kb.add(str(i + 1), eager=True)(pick(value))
    for key, value in (("y", "yes"), ("a", "always"), ("n", "no"), ("s", "stop")):
        if any(v == value for v, _ in options):
            kb.add(key, eager=True)(pick(value))

    @kb.add("up")
    def _up(event):
        sel[0] = (sel[0] - 1) % len(options)

    @kb.add("down")
    def _down(event):
        sel[0] = (sel[0] + 1) % len(options)

    @kb.add("enter", eager=True)
    def _enter(event):
        event.app.exit(result=options[sel[0]][0])

    @kb.add("c-c", eager=True)
    def _interrupt(event):
        event.app.exit(exception=KeyboardInterrupt())

    @kb.add("c-d", eager=True)
    def _eof(event):
        event.app.exit(exception=EOFError())

    app = Application(layout=Layout(Window(FormattedTextControl(text, show_cursor=False), dont_extend_height=True)),
                      key_bindings=kb, full_screen=False, erase_when_done=True, input=tty_in, output=tty_out)
    return await app.run_async()


class TerminalApprover:
    """Asks with a short menu ("Run this command?" Yes / Yes, and don't ask again / No, and say what to do
    instead / Stop). Choosing No asks what to do instead; the answer goes to the model as feedback."""

    def __init__(self, session: PromptSession | None = None):
        self.session = session or PromptSession()

    async def _choose(self, question: str, options: list[tuple[str, str]]) -> str:
        return await choose(question, options, tty_in=self.session.app.input, tty_out=self.session.app.output)

    def _echo(self, question: str, answer: str) -> None:
        from prompt_toolkit import print_formatted_text
        from prompt_toolkit.formatted_text import FormattedText
        print_formatted_text(FormattedText([("", f"{question} "), ("bold", answer)]),
                             output=self.session.app.output)

    async def __call__(self, req: ApprovalRequest) -> Decision:
        question, options = approval_question(req), approval_options(req)
        try:
            pick = await self._choose(question, options)
        except (KeyboardInterrupt, EOFError) as e:
            raise StopRun from e
        self._echo(question, {"yes": "Yes", "always": "Yes, and don't ask again", "no": "No",
                              "stop": "Stop"}[pick])
        if pick == "yes":
            return Decision(allow=True)
        if pick == "always":
            return Decision(allow=True, always=True)
        if pick == "stop":
            raise StopRun
        try:
            feedback = (await self.session.prompt_async("What should it do instead? (Enter to skip) ")).strip()
        except (KeyboardInterrupt, EOFError) as e:
            raise StopRun from e
        return Decision(allow=False, feedback=feedback)


class AutoDeny:
    """Used when there's no terminal to ask: every approval is declined, and counted."""

    def __init__(self) -> None:
        self.declined = 0

    async def __call__(self, req: ApprovalRequest) -> Decision:
        self.declined += 1
        return Decision(allow=False, feedback="No one is available to approve actions in this session.")
