"""Terminal rendering of agent events, and the terminal approval prompt."""
from __future__ import annotations

import re
import sys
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


def _shorten(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}{'es' if word.endswith(('ch', 's', 'sh', 'x')) else 's'}"


_READ_HEADER = re.compile(r".* \(lines (\d+)-(\d+) of (\d+)\)$")


def activity_line(name: str, args: dict, ok: bool, output: str) -> tuple[str, str]:
    """A finished tool call as one line in plain words, and its style. The output is written for the model
    ("Use list_dir or search to find the file."), so only facts are taken from it."""
    lines = output.splitlines() or [""]
    first = lines[0]
    path = str(args.get("path") or "")
    malformed = (first.startswith(("Unknown tool", "Arguments for ")) or "isn't allowed in" in first
                 or (first.startswith("Invalid ") and " takes: " in first))      # see Tool.validate
    if malformed:
        return "The model made a malformed request and was asked to try again", "dim"
    target = {"run_command": _shorten(str(args.get("command", "")), 60),
              "browser": "the browser", "read_web": _shorten(str(args.get("url", "")), 60)}.get(name, path or name)
    verb = {"run_command": "run", "edit_file": "edit", "write_file": "write",
            "browser": "use", "read_web": "read"}.get(name, f"use {name} on")
    if "No one is available to approve" in output:          # agent/loop.py and AutoDeny
        return f"Didn't {verb} {target}: it needed approval, and there was no one to ask", "yellow"
    if first.startswith("The user declined"):
        return f"Skipped: {target}", "dim"
    if name == "read_file":
        if not ok:
            why = " (not found)" if "does not exist" in first else " (it's a folder)" if "directory" in first else ""
            return f"Couldn't read {path}{why}", "yellow"
        if first.endswith("is empty."):
            return f"Read {path} (empty)", "dim"
        m = _READ_HEADER.match(first)
        if m:
            a, b, total = (int(x) for x in m.groups())
            whole = a == 1 and b == total
            return (f"Read {path} ({_plural(total, 'line')})" if whole
                    else f"Read lines {a}–{b} of {path} ({total} in all)"), "dim"
        return f"Read {path}", "dim"
    if name == "list_dir":
        where = "the project folder" if path in ("", ".", "./") else f"{path.rstrip('/')}/"
        if not ok:
            return f"Couldn't look in {where}", "yellow"
        m = re.search(r"\((\d+) files?\)", first)
        return f"Looked in {where}" + (f" ({_plural(int(m.group(1)), 'file')})" if m else ""), "dim"
    if name == "search":
        what = f'"{_shorten(str(args.get("pattern", "")), 40)}"' + (f" in {path}" if path else "")
        if not ok:
            return f"Searched for {what}, but the pattern was invalid", "yellow"
        if first.startswith("No matches"):
            return f"Searched for {what}: nothing found", "dim"
        hits = [ln for ln in lines if ln and not ln.startswith("[")]
        files = {ln.split(":", 1)[0] for ln in hits}
        more = " or more" if any(ln.startswith("[more matches") for ln in lines) else ""
        return f"Searched for {what}: {_plural(len(hits), 'match')}{more} in {_plural(len(files), 'file')}", "dim"
    if name == "repo_map":
        return ("Mapped the code" + (f" in {path}" if path not in ("", ".") else "")) if ok \
            else "Couldn't map the code", "dim" if ok else "yellow"
    if name == "edit_file":
        if not ok:                            # tools/edit.py (EditError), tools/builtin.py (_plan_edit), sandbox
            if first.startswith(("old_text was not found", "old_text matches")):
                return f"An edit to {path} didn't match the file, so it wasn't made", "yellow"
            if "identical" in first:
                return f"An edit to {path} wouldn't have changed anything, so it was skipped", "dim"
            if "does not exist" in first:
                return f"Couldn't edit {path}: there's no such file", "yellow"
            return f"Couldn't edit {path}: {_shorten(first, 70)}", "yellow"
        loose = " (the text matched only loosely, so check the change)" if "matched loosely" in first else ""
        return f"Edited {path}{loose}", "dim"
    if name == "write_file":
        if not ok:
            return f"Couldn't write {path}: {_shorten(first, 70)}", "yellow"
        return first.rstrip(".").replace("Overwrote", "Rewrote"), "dim"
    if name == "run_command":
        cmd = _shorten(str(args.get("command", "")), 60)
        lines = output.split("\n\n[background job ", 1)[0].splitlines() or [""]   # news from other jobs
        started = re.match(r"running in the background as job \d+(?: at (\S+))?\. It keeps", first)
        if started:
            return f"Started {cmd} in the background" + (f": {started.group(1)}" if started.group(1) else ""), "cyan"
        if "so it isn't running in the background" in first:
            rest = [ln for ln in lines[1:] if ln.strip()]
            last = f": {_shorten(rest[-1], 70)}" if rest else ""
            return (f"Ran {cmd} (it finished right away){last}", "dim") if ok \
                else (f"Couldn't start {cmd}{last}", "yellow")
        if first.startswith("Timed out"):
            return f"Ran {cmd}, but it took too long and was stopped", "yellow"
        m = re.match(r"exit code (-?\d+)", first)
        if not m:
            return f"Couldn't run {cmd}" + (f": {_shorten(first, 60)}" if first else ""), "yellow"
        rest = [ln for ln in lines[1:] if ln.strip() and not ln.startswith(("[... ", "[You have made"))]
        last = f": {_shorten(rest[-1], 70)}" if rest else ""
        if ok:
            return f"Ran {cmd}{last}", "dim"
        return f"Ran {cmd}, which failed (exit code {m.group(1)}){last}", "yellow"
    if name == "browser":
        return _browser_line(args, ok, output)
    if name == "read_web":
        status = re.search(r" · HTTP (\d+)$", first)
        why = "" if ok else f": HTTP {status.group(1)}" if status else f": {_shorten(first, 80)}"
        part = f" (part {args['part']})" if args.get("part") else ""
        return (f"Read {target}{part}", "dim") if ok else (f"Couldn't read {target}{why}", "yellow")
    return f"Used {name}" + ("" if ok else f": {_shorten(first, 70)}"), "dim" if ok else "yellow"


def _browser_line(args: dict, ok: bool, output: str) -> tuple[str, str]:
    """activity_line for the browser tool (the wording is in core/tools/browser.py)."""
    first = output.splitlines()[0] if output else ""
    action, ref = args.get("action"), args.get("ref") or "the page"
    did, didnt = {"open": (f"Opened {_shorten(str(args.get('url') or ''), 60)}", "open the page"),
                  "click": (f"Clicked {ref} in the browser", f"click {ref}"),
                  "type": (f"Typed into {ref} in the browser", f"type into {ref}")}.get(
                      str(action), ("Read the page in the browser", "read the page"))
    status = re.search(r" · HTTP (\d+)$", first)
    if not ok and not status:
        return f"Couldn't {didnt}: {_shorten(first, 80)}", "yellow"
    head = output.split("\n\n", 1)[0].splitlines()             # the page's text comes after a blank line
    found = [what for title, what in (("Console errors:", "console errors"), ("Failed requests:", "failed requests"))
             if title in head]
    if status and not ok:
        found.insert(0, f"HTTP {status.group(1)}")
    return did + (f": {', '.join(found)}" if found else ""), "yellow" if found else "dim"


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
        verb = "Starting" if args.get("background") else "Running"
        return f"{verb} {cmd if len(cmd) <= 50 else cmd[:47] + '…'}"
    if name == "read_file":
        return f"Reading {path}"
    if name in ("edit_file", "write_file"):
        return f"Editing {path}"
    if name == "search":
        return "Searching the code"
    if name in ("list_dir", "repo_map"):
        return "Looking around the project"
    if name == "browser":
        return f"Opening {_shorten(str(args.get('url') or ''), 50)}" if args.get("action") == "open" \
            else "Using the browser"
    if name == "read_web":
        return f"Reading {_shorten(str(args.get('url') or ''), 60)}"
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
        self._calls: dict[str, tuple[str, dict]] = {}    # call id -> (tool, args), for the result's line
        self._reply = ""                      # the model's text since its last tool call
        self._started: float | None = None
        self.last_stats: dict | None = None   # numbers for the last task, shown by /stats

    def start(self) -> None:
        """Call when a task starts, so the summary line can show the elapsed time."""
        self._started = time.monotonic()
        self._reply = ""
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

    def finish(self) -> None:
        """End streamed text and hide the spinner, for output that isn't a task (a /btw answer)."""
        self._end_stream()
        self.idle()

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
            self._reply += ev.text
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
            self._end_stream()                # what it's doing shows in the spinner; the line comes with the result
            self._reply = ""
            self._calls[ev.id] = (ev.name, ev.args)
            if ev.name == "write_file":
                self._snapshot(ev.id, ev.args)
            self.working(working_label(ev.name, ev.args))
        elif t == "tool_result":
            self._end_stream()
            name, args = self._calls.pop(ev.id, (ev.name, {}))
            diff = self._result_diff(ev)
            if ev.id in self._declined:       # the menu already recorded the answer; the model's note isn't for you
                self._declined.discard(ev.id)
                self._before.pop(ev.id, None)
                c.print("  [dim]Skipped[/]")
            else:
                line, style = activity_line(name, args, ev.ok, ev.output)
                if diff:                      # a change made without asking: show what changed
                    self._diff_panel(line, diff, border="green")
                else:
                    c.print(f"  [{style}]{escape(line)}[/]")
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
            c.print(f"[dim]Using [magenta]{escape(ev.model)}[/magenta] ({escape(ev.reason)})[/]")
        elif t == "error":
            self._end_stream()
            c.print(f"[bold red]✗ {escape(ev.message)}[/]")
        elif t == "done":
            self._end_stream()
            self.idle()
            elapsed = time.monotonic() - self._started if self._started is not None else None
            self._started = None
            self.last_stats = {"reason": ev.reason, "steps": ev.steps, "seconds": elapsed, **(ev.stats or {})}
            took = f" in {_elapsed(elapsed)}" if elapsed is not None else ""
            asked = self._reply.strip().endswith("?")
            if ev.reason == "complete":
                if not asked:                 # a question waits for your answer: no "done" after it
                    c.print(f"[green]✓[/] [dim]Done{took}[/]")
            elif ev.reason == "step_limit":
                c.print(f"[yellow]Stopped after {_plural(ev.steps, 'step')} without finishing.[/] "
                        '[dim]Say "continue" to let it keep going.[/]')
            elif ev.reason == "denied":
                c.print("[yellow]Stopped: some actions needed approval, and there was no one to ask.[/]")
            elif ev.reason == "stopped":
                c.print("[yellow]Stopped.[/]")
            # "error": the error itself was just printed; nothing to add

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
        # The body already shows the command, or what the browser would do.
        title = {"run_command": "Command", "browser": "Browser", "read_web": "Web page"}.get(req.name, req.summary)
        self.console.print(Panel(body, title=f"[bold]{escape(title)}[/]", title_align="left",
                                 border_style="yellow"))


# What "don't ask again" covers: every later call of that tool in this session, not just this one.
_ALWAYS = {"run_command": "commands", "edit_file": "edits", "write_file": "file writes",
           "browser": "the browser (local pages only)"}


def approval_question(req: ApprovalRequest) -> str:
    path = req.args.get("path", "")
    if req.name == "run_command" and req.args.get("background"):
        return "Start this in the background? It keeps running until you stop it or quit."
    return {"run_command": "Run this command?", "edit_file": f"Make this change to {path}?",
            "write_file": f"Write {path}?", "browser": "Do this in the browser?",
            "read_web": "Read this web page?"}.get(req.name, f"Allow {req.name}?")


def approval_options(req: ApprovalRequest) -> list[tuple[str, str]]:
    kind = f"pages on {req.always_for}" if req.always_for else _ALWAYS.get(req.name, f"{req.name} calls")
    return [("yes", "Yes"), ("always", f"Yes, and don't ask again for {kind} this session"),
            ("no", "No, and tell it what to do instead"), ("stop", "Stop the task")]


def drop_pending_keys(tty_in=None) -> None:
    """Forget keys typed before a question appeared, so only a key pressed after seeing it can answer.
    Without this, the Enter of a habitual "y⏎" stays queued and picks "Yes" in the next approval menu,
    approving an action the user hasn't seen."""
    from prompt_toolkit.application.current import get_app_session
    from prompt_toolkit.input.typeahead import clear_typeahead
    tty_in = tty_in or get_app_session().input
    clear_typeahead(tty_in)                   # keys prompt_toolkit read but didn't use
    _flush_terminal_input(tty_in)            # keys still waiting in the terminal


def _flush_terminal_input(tty_in) -> None:
    if sys.platform == "win32":
        import msvcrt
        try:
            for _ in range(4096):              # the console's input buffer
                if not msvcrt.kbhit():
                    break
                msvcrt.getwch()
        except OSError:
            pass
        return
    import termios
    try:
        termios.tcflush(tty_in.fileno(), termios.TCIFLUSH)
    except (OSError, ValueError, AttributeError, NotImplementedError, termios.error):
        pass                                  # not a terminal (tests, pipes)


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
    drop_pending_keys(tty_in)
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
            feedback = await self._feedback()
        except (KeyboardInterrupt, EOFError) as e:
            raise StopRun from e
        return Decision(allow=False, feedback=feedback)

    async def _feedback(self) -> str:
        drop_pending_keys(self.session.app.input)
        return (await self.session.prompt_async("What should it do instead? (Enter to skip) ")).strip()


class AutoDeny:
    """Used when there's no terminal to ask: every approval is declined, and counted."""

    def __init__(self) -> None:
        self.declined = 0

    async def __call__(self, req: ApprovalRequest) -> Decision:
        self.declined += 1
        return Decision(allow=False, feedback="No one is available to approve actions in this session.")
