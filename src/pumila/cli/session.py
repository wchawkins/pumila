"""Interactive terminal session and one-shot runs."""
from __future__ import annotations

import asyncio
import contextlib
import os
import re
import signal
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import FileHistory
from prompt_toolkit.styles import Style
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from .. import __version__
from ..core import context_size, project_init, store
from ..core.agent import Agent, ApprovalRequest, Approver, Decision, Done
from ..core.agent.loop import CompactError, ContextReport
from ..core.config import Config
from ..core.llm import OllamaBackend, OllamaError
from ..core.models import ModelManager
from ..core.status import UPDATE_COMMAND, status_rows
from ..core.text import estimate_tokens, truncate_middle
from ..core.tools import MODES, Workspace
from ..core.tools.builtin import fingerprint
from ..core.tools.checkpoint import Changes, CheckpointError, is_cache
from ..core.tools.sandbox import SandboxError, too_broad
from .render import AutoDeny, Renderer, StopRun, TerminalApprover, _elapsed, working_label

# name -> (arguments, description). Drives both /help and the suggestions shown after typing "/".
COMMANDS = {
    "/status": ("", "show the version, model, settings and where each setting came from"),
    "/model": ("[name]", "show or switch the model; /model auto lets the router choose"),
    "/mode": ("[mode]", "show or set approvals: read-only, ask, auto-edit or full-auto"),
    "/think": ("", "toggle thinking (slower, often better for tricky tasks)"),
    "/undo": ("", "restore files to before the agent's last turn"),
    "/jobs": ("[stop [n]]", "list what's running in the background (dev servers), or stop it"),
    "/btw": ("question", "ask about the conversation so far; the answer isn't kept in it"),
    "/diff": ("[session]", "what the agent's last turn of changes changed; session: since its first change"),
    "/context": ("[size]", "show what fills the context window, or set its size (/context 32k)"),
    "/stats": ("", "numbers for the last task: time, steps, tokens and speed"),
    "/compact": ("[focus]", "summarise the conversation so far to free space"),
    "/clear": ("", "start a new conversation (keeps undo history)"),
    "/init": ("", "draft an AGENTS.md with this project's commands and layout"),
    "/help": ("", "list commands"),
    "/exit": ("", "quit (or Ctrl+D)"),
}

HELP = "[bold]Commands[/] (type / to see them as you go)\n" + "\n".join(
    escape(f"  {name + (' ' + args if args else ''):<16}{desc}") for name, (args, desc) in COMMANDS.items()) + """
[bold]Approvals[/]
  Choose with ↑↓ and Enter, or press 1–4 (y, a, n and s work too).
  "No" lets you tell the model what to do instead.
While the agent works, Ctrl+C stops it.
[bold]Your own commands[/]
  !command runs it in the project folder, without asking; the model doesn't see it.
  !!command does the same and shows the output to the model with your next message.
  Not for programs that wait for your typing (an editor, a Python prompt); Ctrl+C stops a command.
[bold]Version[/]
  pumila """ + __version__ + ". To update: " + UPDATE_COMMAND + ". /status shows your settings."

UPDATE = f"This is pumila {__version__}. To update it, run {UPDATE_COMMAND} in your terminal."
_SHELL_ALONE = re.compile(r"(ls|pwd)(\s+-\S+)*")                       # `ls`, `ls -la`, `pwd`
_ABOUT_US = re.compile(r"\b(?:pumila|smolcoder)\b.*\b(version|update|upgrade|install)|"
                       r"\b(version|update|upgrade|install)\w*\b.*\b(?:pumila|smolcoder)\b", re.IGNORECASE)


def input_hint(text: str) -> str | None:
    """What to say instead of starting the agent, when the input is clearly meant for the terminal or
    for pumila itself; None for a task. Seen in real sessions: `init`, `ls`, `pumila --version`,
    `-- version`, a script's path, "How do I update pumila?". Each started a model run that couldn't
    help (the model knows nothing about pumila). Only short, unmistakable inputs are caught: "clear
    the cache in app.py" is a task."""
    words = text.split()
    first = words[0].lower() if words else ""
    word = first.rstrip(".!?")
    if len(words) == 1 and ("/" + word in COMMANDS or word == "quit"):
        return f"Did you mean /{word}? Commands start with a slash; /help lists them."
    if first in ("pumila", "smolcoder"):           # smolcoder: its name before 0.4.0
        return f"That's a terminal command: to run it here, type !{text}. " + UPDATE
    if text.startswith("-"):
        return "That looks like part of a terminal command. " + UPDATE
    if len(words) == 1 and text.startswith(("~/", "./", "../")):
        return (f"That looks like a terminal command: to run it here, type !{text.rstrip('.')} "
                "(or ask the agent to run it).")
    if _SHELL_ALONE.fullmatch(text):
        return (f"That's a terminal command: to run it here, type !{text}. To have the agent look, ask, "
                "for example: list the files in this folder.")
    if _ABOUT_US.search(text) and (text.rstrip().endswith("?") or first in ("how", "what", "which")):
        return UPDATE
    return None


# The "/" suggestions. prompt_toolkit's default is grey blocks; instead: the terminal's own background, the
# highlighted command in bold cyan like the approval menu, descriptions dimmed until highlighted. Named ANSI
# colours, so it follows the terminal's light or dark theme. ("noreverse" undoes the default's reverse video.)
MENU_STYLE = Style.from_dict({
    "completion-menu": "bg:default",
    "completion-menu.completion": "bg:default fg:default",
    "completion-menu.completion.current": "noreverse bg:default fg:ansicyan bold",
    "completion-menu.meta.completion": "bg:default fg:ansibrightblack",
    "completion-menu.meta.completion.current": "noreverse bg:default fg:default",
    "scrollbar.background": "bg:default",
    "scrollbar.button": "bg:default",          # all commands fit, so the bar would only be noise
})


class SlashCompleter(Completer):
    """Suggests commands as soon as the line starts with "/", then their arguments (modes, models)."""

    def __init__(self, models: list[str] | None = None):
        self.models = models or []          # installed models, filled in by the startup check

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        cmd, space, arg = text.partition(" ")
        if not space:
            for name, (_args, desc) in COMMANDS.items():
                if name.startswith(cmd):
                    yield Completion(name, start_position=-len(cmd), display_meta=desc)
            return
        options = {"/mode": list(MODES), "/model": ["auto", *self.models], "/jobs": ["stop"],
                   "/context": list(context_size.SIZES)}.get(cmd, [])
        for option in options:
            if option.startswith(arg) and option != arg:
                yield Completion(option, start_position=-len(arg))

_UNSET = object()
SHELL_SHOW_BYTES = 200_000      # a ! command's output shown in the terminal; the model gets less (!!)
SHELL_TIMEOUT = 3600            # the user is there to press Ctrl+C: don't kill a long install or test run
DIFF_LINES, DIFF_FILES = 400, 50   # /diff shows about this much diff, and lists this many files
SHARE_CHARS, SHARE_LINES, SHARE_MAX = 3000, 60, 2    # !! output kept for the model, and how many at once


class CtrlC:
    """Set by Session._ctrl_c_cancels when Ctrl+C cancelled the task."""
    pressed = False

    @staticmethod
    def uncancel() -> None:
        if task := asyncio.current_task():
            task.uncancel()
EXIT_CODES = {"complete": 0, "error": 1, "step_limit": 2, "stopped": 130, "denied": 3}


def check_workspace(root: Path) -> str | None:
    """Refuse workspaces that are far too broad to hand to an agent."""
    if too_broad(root):
        return (f"Refusing to use {root} as the workspace: it's too broad. "
                "cd into a project folder, or pass -C <project>.")
    return None


class Session:
    def __init__(self, config: Config, root: Path, console: Console, interactive: bool,
                 approvals: PromptSession | None = None):
        """`approvals`: a prompt to ask for approvals on, when the session isn't interactive
        (for example `pumila run` with piped input still has the terminal, via /dev/tty)."""
        self.console = console
        self.backend = OllamaBackend(config.ollama_host)
        self.models = ModelManager(self.backend)
        self.workspace = Workspace(root, allow_secrets=config.allow_secrets)
        # ! commands that changed files: (checkpoints there were then, command, paths). /undo goes back to
        # before the newest checkpoint, so it may revert the changes made since (those at the current depth).
        self._changed_by_you: list[tuple[int, str, list[str]]] = []
        self._shared: list[str] = []            # !! outputs, handed to the model with the next task
        self._undo_warned = False
        self.prompt: PromptSession | None = None
        self.completer: SlashCompleter | None = None
        self.approver: Approver
        if interactive:
            store.data_dir().mkdir(parents=True, exist_ok=True)
            self.completer = SlashCompleter()
            self.prompt = PromptSession(history=FileHistory(str(store.data_dir() / "cli_history")),
                                        completer=self.completer, complete_while_typing=True,
                                        style=MENU_STYLE, reserve_space_for_menu=len(COMMANDS) + 1)
            self.approver = TerminalApprover(self.prompt)
        elif approvals is not None:
            self.approver = TerminalApprover(approvals)
        else:
            self.approver = AutoDeny()
        self.renderer = Renderer(console, workspace=self.workspace)
        self.agent = Agent(self.backend, self.models, self.workspace, config, self._approve)
        self._preload: asyncio.Task | None = None

    async def _approve(self, req: ApprovalRequest) -> Decision:
        decision = await self.approver(req)
        if decision.allow:                    # the tool runs next: show the spinner again
            self.renderer.working(working_label(req.name, req.args))
        elif isinstance(self.approver, TerminalApprover):     # AutoDeny's reason should still show
            self.renderer.declined(req.id)
        return decision

    @property
    def declined(self) -> int:
        """Actions declined because no one could approve them."""
        return self.approver.declined if isinstance(self.approver, AutoDeny) else 0

    # ------------------------------------------------------------ running a task

    @contextlib.contextmanager
    def _ctrl_c_cancels(self) -> Iterator[CtrlC]:
        """While inside: Ctrl+C cancels the current task, and the returned flag says it was Ctrl+C."""
        loop = asyncio.get_running_loop()
        current = asyncio.current_task()
        flag = CtrlC()

        def on_sigint() -> None:
            flag.pressed = True
            if current:
                current.cancel()

        previous_sigint: object = _UNSET
        try:
            loop.add_signal_handler(signal.SIGINT, on_sigint)
        except NotImplementedError:         # Windows' event loop: a plain handler that hands over to the loop
            with contextlib.suppress(ValueError):          # not the main thread
                previous_sigint = signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(on_sigint))
        try:
            yield flag
        finally:
            with contextlib.suppress(NotImplementedError):
                loop.remove_signal_handler(signal.SIGINT)
            if previous_sigint is not _UNSET:
                signal.signal(signal.SIGINT, previous_sigint)  # type: ignore[arg-type]

    async def run_task(self, task: str) -> str:
        """Run one task, rendering events. Returns the Done reason ('stopped' on Ctrl+C)."""
        reason = "stopped"
        for note in self._shared:
            self.agent.tell(note)
        self._shared.clear()
        gen = self.agent.run(task)
        self._undo_warned = False
        self.renderer.start()
        try:
            with self._ctrl_c_cancels() as ctrl_c:
                try:
                    async for ev in gen:
                        self.renderer.event(ev)
                        if ev.type == "done":
                            reason = ev.reason
                except StopRun:
                    self.renderer.event(Done("stopped"))
                except asyncio.CancelledError:
                    if not ctrl_c.pressed:
                        raise                      # cancelled by something other than Ctrl+C
                    ctrl_c.uncancel()
                    self.renderer.event(Done("stopped"))
        finally:
            self.renderer.idle()
            await gen.aclose()
        return reason

    async def shell(self, text: str) -> None:
        """`!command` runs a command for the user, in the agent's sandbox, without asking: the user typed
        it. The model doesn't see it. `!!command` also shows the output to the model, in front of the
        next task (Agent.tell), so the prompt cache isn't disturbed."""
        c = self.console
        share = text.startswith("!!")
        command = text[2 if share else 1:].strip()
        if not command:
            c.print("Usage: !command runs it here; !!command also shows its output to the model.")
            return
        before = await asyncio.to_thread(fingerprint, self.workspace)
        res = None
        with self._ctrl_c_cancels() as ctrl_c:
            try:
                with c.status(f"[dim]Running {escape(command[:60])}… Ctrl+C stops it.[/]"):
                    res = await self.workspace.run(command, timeout=SHELL_TIMEOUT, max_bytes=SHELL_SHOW_BYTES)
            except asyncio.CancelledError:
                if not ctrl_c.pressed:
                    raise
                ctrl_c.uncancel()
        after = await asyncio.to_thread(fingerprint, self.workspace)
        changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p) and not is_cache(p))
        if changed:
            self._changed_by_you.append((self.agent.checkpoints.depth, command, changed))
            self._undo_warned = False
        if res is None:
            c.print("[yellow]Stopped.[/]")
            return
        out = res.output.rstrip()
        if out:
            c.out(out, highlight=False)
        if res.timed_out:
            ending = f"timed out after {SHELL_TIMEOUT // 60} minutes and was stopped"
        else:
            ending = f"exit code {res.exit_code}"
        if res.left_running:
            ending += "; what it left running in the background was stopped (ask the agent to start servers)"
        c.print(f"[dim]› {escape(ending)}[/]" if res.exit_code == 0 and not res.left_running
                else f"[yellow]› {escape(ending)}[/]")
        if share:
            # The note stays in history for good (trims only cut tool outputs), so keep it small.
            shown = truncate_middle(out, max_chars=SHARE_CHARS, max_lines=SHARE_LINES) or "(no output)"
            self._shared = [*self._shared, f"[The user ran this command themselves:\n$ {command}\n{ending}\n{shown}]"]
            note = ""
            if len(self._shared) > SHARE_MAX:
                self._shared = self._shared[-SHARE_MAX:]
                note = f" (only your last {SHARE_MAX} shared outputs are kept)"
            c.print(f"[dim]› The model will see this output with your next message{note}.[/]")

    # ------------------------------------------------------------ interactive loop

    def banner(self) -> None:
        c = self.console
        cfg = self.agent.config
        model = "auto (router picks per task)" if self.agent.auto else self.agent.model
        c.print(f"[bold]pumila[/] {__version__} [dim]·[/] {escape(model)} [dim]·[/] "
                f"mode: [bold]{self.agent.mode}[/] [dim]·[/] {escape(str(self.workspace.root))}")
        c.print("[dim]Describe a task, or /help. Ctrl+C stops the agent; Ctrl+D quits.[/]")
        for note in cfg.notes:
            c.print(f"[yellow]› {escape(note)}[/]")
        if self.agent.mode == "full-auto":
            c.print("[bold yellow]› full-auto: files will be changed and commands run without asking.[/]")

    async def preflight(self) -> bool:
        """Before the first prompt: is Ollama running, and is the model installed and able to use tools?

        Problems are reported now, with the fix, instead of after the user has typed a task.
        Returns True if the model can be preloaded.
        """
        c = self.console
        try:
            installed = sorted(m["name"] for m in await self.backend.list_models())
            if self.completer is not None:
                self.completer.models = installed
        except httpx.HTTPError:
            c.print(f"[yellow]› Can't reach Ollama at {escape(self.backend.host)}. "
                    "Start the Ollama app, or run: ollama serve[/]")
            c.print("[yellow]  Not installed yet? pumila setup checks this machine and can install it.[/]")
            return False
        except OllamaError as e:
            c.print(f"[yellow]› Ollama returned an error: {escape(e.message)}[/]")
            return False
        if self.agent.auto:
            return False           # the router picks per task, keeping whatever is loaded if it can
        model = self.agent.model
        wanted = {model, model if ":" in model else f"{model}:latest"}
        if not wanted & set(installed):
            c.print(f"[yellow]› {escape(model)} isn't installed. Install it with: ollama pull {escape(model)}[/]"
                    "\n[yellow]  (or run pumila setup, which suggests a model for this machine)[/]")
            if installed:
                c.print(f"[yellow]  Or switch with /model. Installed: {escape(', '.join(installed))}[/]")
            return False
        try:
            info = await self.agent.model_info()
        except (httpx.HTTPError, OllamaError):
            return True
        if "tools" not in info["capabilities"]:
            c.print(f"[yellow]› {escape(model)} doesn't support tool calling, so it can't act as an agent. "
                    "Switch with /model (for example qwen3.5:9b).[/]")
            return False
        return True

    async def repl(self) -> int:
        try:
            return await self._repl()
        finally:
            await self.close()

    async def close(self) -> None:
        """End the session: stop background jobs (dev servers the agent started), delete the undo snapshots."""
        for job in await self.workspace.stop_all_jobs():
            self.console.print(f"[dim]Stopped {escape(job.command[:60])} (background job {job.id}).[/]")
        await asyncio.to_thread(self.agent.checkpoints.discard)

    async def _repl(self) -> int:
        assert self.prompt is not None
        self.banner()
        if await self.preflight():
            # Load the model in the background while the user types (quiet: no output over the prompt).
            self._preload = asyncio.create_task(self._activate(self.agent.model, quiet=True))
        while True:
            try:
                text = (await self.prompt.prompt_async("\n› ")).strip()
            except KeyboardInterrupt:
                continue
            except EOFError:
                return 0
            if not text:
                continue
            if text.startswith("/"):
                if await self.command(text) == "exit":
                    return 0
                continue
            if text.startswith("!"):
                await self.shell(text)
                continue
            if hint := input_hint(text):
                self.console.print(f"[dim]› {escape(hint)}[/]")
                continue
            await self.run_task(text)

    async def _activate(self, name: str, quiet: bool = False) -> bool:
        try:
            if not quiet:
                with self.console.status(f"Loading {name}…"):
                    res = await self.models.activate(name, self.agent.config.num_ctx)
                if res.get("load_seconds"):
                    self.console.print(f"[dim]Loaded {escape(name)} in {res['load_seconds']}s[/]")
            else:
                await self.models.activate(name, self.agent.config.num_ctx)
            return True
        except OllamaError as e:
            if not quiet:
                hint = f" Install it with: ollama pull {name}" if e.status == 404 else ""
                self.console.print(f"[red]✗ {escape(e.message)}.{hint}[/]")
            return False
        except httpx.HTTPError as e:
            if not quiet:
                self.console.print(f"[red]✗ Can't reach Ollama at {self.backend.host}: {escape(str(e))}[/]")
            return False

    async def command(self, line: str) -> str | None:
        c = self.console
        cmd, _, arg = line.partition(" ")
        arg = arg.strip()
        if cmd in ("/exit", "/quit"):
            return "exit"
        if cmd == "/help":
            c.print(HELP)
        elif cmd == "/model":
            if not arg:
                try:
                    names = sorted(m["name"] for m in await self.backend.list_models())
                except (httpx.HTTPError, OllamaError):
                    names = []
                c.print(f"Current: [bold]{'auto, last pick ' if self.agent.auto else ''}{escape(self.agent.model)}[/]")
                if names:
                    c.print("Installed: " + ", ".join(escape(n) for n in names))
            elif arg == "auto":
                self.agent.set_model("auto")
                c.print("Model: [bold]auto[/] (the router picks a model at the start of each task)")
            elif await self._activate(arg):
                self.agent.set_model(arg)
                c.print(f"Model: [bold]{escape(arg)}[/]")
        elif cmd == "/mode":
            if not arg:
                c.print(f"Mode: [bold]{self.agent.mode}[/]  (choices: {', '.join(MODES)})")
            elif arg in MODES:
                self.agent.set_mode(arg)
                c.print(f"Mode: [bold]{arg}[/]")
            else:
                c.print(f"[red]Unknown mode. Choose one of: {', '.join(MODES)}[/]")
        elif cmd == "/think":
            self.agent.config = replace(self.agent.config, think=not self.agent.config.think)
            c.print(f"Thinking: [bold]{'on' if self.agent.config.think else 'off'}[/]")
        elif cmd == "/undo":
            depth = self.agent.checkpoints.depth
            mine = [(x, paths) for d, x, paths in self._changed_by_you if depth and d == depth]
            at_risk = self.agent.checkpoints.would_restore(sorted({p for _, paths in mine for p in paths}))
            if at_risk and not self._undo_warned:
                self._undo_warned = True
                files = ", ".join(at_risk[:5]) + (f" and {len(at_risk) - 5} more" if len(at_risk) > 5 else "")
                ran = ", ".join(f"!{x[:40]}" for x, _ in mine[:3])
                c.print(f"[yellow]/undo would also put back what you changed since the agent's change: "
                        f"{escape(files)} ({escape(ran)}). Type /undo again to go ahead.[/]")
                return None
            self._changed_by_you = [e for e in self._changed_by_you if e[0] < depth]
            self._undo_warned = False
            try:
                changed = await asyncio.to_thread(self.agent.undo)
                c.print(f"Restored {len(changed)} file(s): " + ", ".join(escape(p) for p in changed)
                        if changed else "Nothing had changed since that checkpoint.")
                if note := self.agent.checkpoints.head_note:
                    c.print(f"[yellow]{escape(note)}[/]")
            except CheckpointError as e:
                c.print(f"[yellow]{escape(str(e))}[/]")
        elif cmd == "/jobs":
            await self.jobs_command(arg)
        elif cmd == "/stats":
            render_stats(c, self.renderer.last_stats)
        elif cmd == "/status":
            grid = Table.grid(padding=(0, 2))          # wrapped lines stay under their value
            grid.add_column(style="dim", no_wrap=True)
            grid.add_column()
            for label, text in await status_rows(self.agent):
                grid.add_row(label, escape(text))
            c.print(grid)
        elif cmd == "/btw":
            await self.side_question(arg)
        elif cmd == "/diff":
            await self.diff_command(arg)
        elif cmd == "/context" and arg:
            ok, message = await self.agent.set_context(arg)
            c.print(escape(message) if ok else f"[red]{escape(message)}[/]")
        elif cmd == "/context":
            render_context(c, await self.agent.context_report())
        elif cmd == "/compact":
            await self.compact(arg)
        elif cmd == "/init":
            await self.init_project()
        elif cmd == "/clear":
            self.agent.reset()
            self._shared.clear()
            c.print("Started a new conversation.")
        else:
            c.print(f"[red]Unknown command {escape(cmd)}. Try /help.[/]")
        return None

    async def side_question(self, question: str) -> None:
        """/btw: a question answered from the conversation so far, without tools, and left out of it."""
        c = self.console
        if not question:
            c.print("Usage: /btw your question. It's answered from the conversation so far, without tools, "
                    "and the answer isn't kept in it.")
            return
        failed = False
        gen = self.agent.side_question(question, notes=self._shared)
        self.renderer.working("Thinking")
        try:
            with self._ctrl_c_cancels() as ctrl_c:
                try:
                    async for ev in gen:
                        failed = failed or ev.type == "error"
                        self.renderer.event(ev)
                except asyncio.CancelledError:
                    if not ctrl_c.pressed:
                        raise
                    ctrl_c.uncancel()
                    self.renderer.finish()
                    c.print("[yellow]Stopped.[/]")
                    return
        finally:
            self.renderer.finish()
            await gen.aclose()
        if not failed:
            c.print("[dim]› A side answer: it isn't kept in the conversation.[/]")

    async def diff_command(self, arg: str) -> None:
        """/diff: what changed since the snapshot before the agent's latest turn of changes; /diff session:
        since the first one."""
        c = self.console
        if arg not in ("", "session"):
            c.print("Usage: /diff shows what the agent's last turn of changes changed; /diff session, "
                    "everything since its first change.")
            return
        session = arg == "session"
        cps = self.agent.checkpoints
        try:
            changes = await asyncio.to_thread(cps.changes, session, DIFF_LINES)
        except CheckpointError as e:
            c.print(f"[yellow]{escape(str(e))}[/]")
            return
        if changes is None:
            c.print("No changes by the agent to show: it hasn't changed any files, or they were undone.")
            return
        since = "the agent's first change this session" if session else "the start of the agent's last turn of changes"
        if not changes.files:
            c.print(f"Nothing differs from before {since}.")
            return
        render_diff(c, changes, since)
        depth = cps.depth
        mine = [(x, paths) for d, x, paths in self._changed_by_you if d >= (1 if session else depth)]
        yours = sorted({p for _, paths in mine for p in paths} & {f for f, _, _ in changes.files})
        if yours:
            ran = ", ".join(f"!{x[:40]}" for x, _ in mine[:3])
            c.print(f"[yellow]› Includes what you changed yourself ({escape(ran)}): {escape(', '.join(yours[:5]))}[/]")
        if changes.since_git_init:
            c.print("[dim]› This folder became a git repo during the session: shown from the agent's first "
                    "change after that.[/]")
        if changes.git:
            c.print("[dim]› Every change since then is shown, including any you made outside pumila.[/]")
        elif cps.is_git:
            c.print("[dim]› That turn began before this folder was a git repo: only the files the agent wrote "
                    "are shown.[/]")
        else:
            c.print("[dim]› Not a git repo: only the files the agent wrote are shown, not what commands changed.[/]")

    # ------------------------------------------------------------ context commands

    async def compact(self, focus: str = "") -> None:
        c = self.console
        try:
            with c.status(f"Summarising the conversation with {escape(self.agent.model)}…"):
                res = await self.agent.compact(focus)
        except CompactError as e:
            c.print(f"[yellow]› {escape(str(e))}[/]")
            return
        except (OllamaError, httpx.HTTPError) as e:
            c.print(f"[red]✗ Couldn't reach the model: {escape(str(e))}[/]")
            return
        if res is None:
            c.print("Nothing to compact yet: the conversation is still short.")
            return
        before, after = res
        c.print(f"Compacted: ~{before:,} → ~{after:,} tokens. Your first request and the last reply are "
                "kept word for word; everything between is now a summary.")

    async def init_project(self) -> None:
        c = self.console
        root = self.workspace.root
        existing = next((n for n in ("AGENTS.md", "SMOLCODER.md") if os.path.lexists(root / n)), None)
        if existing:
            c.print(f"{existing} already exists, and is sent with every request (see /context). "
                    "Edit it directly, or delete it and run /init again.")
            return
        with c.status("Looking at the project…"):
            facts = await asyncio.to_thread(project_init.scan, root)
        overview = ""
        model_note = "the first paragraph is the model's"
        try:
            with c.status(f"Writing a short overview with {escape(self.agent.model)}…"):
                await self.models.ensure_only(self.agent.model, self.agent.config.num_ctx)
                overview = await self._ask_model(project_init.overview_request(facts))
        except (OllamaError, httpx.HTTPError) as e:
            c.print(f"[yellow]› Couldn't reach the model ({escape(str(e))}), so there's no overview.[/]")
        if not overview:
            model_note = "add a sentence or two at the top about what the project is"
        text = project_init.render_agents_md(facts, overview)
        tokens = estimate_tokens(text)
        c.print(Panel(text, title="[bold]AGENTS.md[/] (new)", title_align="left", border_style="green"))
        c.print(f"[dim]About {tokens:,} tokens, sent with every request. The commands and layout come "
                f"from your files; {model_note}.[/]")
        if not await self._confirm("Write AGENTS.md?"):
            c.print("Not written.")
            return
        try:
            target = self.workspace.resolve("AGENTS.md", for_write=True)
            with open(target, "x", encoding="utf-8") as f:     # "x" fails on any existing path, symlinks too
                f.write(text)
        except (SandboxError, OSError) as e:
            c.print(f"[red]✗ Couldn't write AGENTS.md: {escape(str(e))}[/]")
            return
        c.print("Wrote AGENTS.md. It's used from your next task. Worth adding by hand: conventions, things "
                "the agent should avoid, and how to run the app. Keep it short.")

    async def _ask_model(self, messages: list[dict]) -> str:
        opts = {**self.agent._options(), "num_predict": 300}
        parts: list[str] = []
        async with contextlib.aclosing(self.backend.chat_stream(self.agent.model, messages, opts, False)) as s:
            async for chunk in s:
                if "error" in chunk:
                    raise OllamaError(500, str(chunk["error"]))
                parts.append((chunk.get("message") or {}).get("content") or "")
        return "".join(parts).strip()

    async def _confirm(self, question: str) -> bool:
        if self.prompt is None:
            return False
        try:
            answer = await self.prompt.prompt_async(f"{question} [y/n] ")
        except (KeyboardInterrupt, EOFError):
            return False
        return answer.strip().lower() in ("y", "yes")


    async def jobs_command(self, arg: str) -> None:
        c = self.console
        jobs = list(self.workspace.jobs.values())
        sub, _, which = arg.partition(" ")
        which = which.strip()
        if sub == "stop":
            targets = jobs if which in ("", "all") else [j for j in jobs if str(j.id) == which]
            if not targets:
                c.print("Nothing to stop." if not jobs else f"There's no background job {escape(which)}; see /jobs.")
                return
            for job in targets:
                await self.workspace.stop_job(job)
                c.print(f"Stopped {escape(job.command[:60])} (job {job.id}).")
            return
        if sub:
            c.print("Use /jobs to list what's running, or /jobs stop [number].")
            return
        if not jobs:
            c.print("Nothing is running in the background.")
            return
        for job in jobs:
            url = job.url()
            state = (f"running for {_elapsed(time.monotonic() - job.started)}" if job.running
                     else f"[yellow]stopped (exit code {job.proc.returncode})[/]")
            c.print(f"  {job.id}. {escape(job.command[:70])}" + (f" · [cyan]{escape(url)}[/]" if url else "")
                    + f" · {state}")
        c.print("[dim]/jobs stop 1 stops one; /jobs stop stops them all. They also stop when you quit.[/]")

CONTEXT_COLORS = ["blue", "cyan", "magenta", "green", "yellow", "bright_yellow", "red", "bright_blue"]


def render_context(c: Console, rep: ContextReport) -> None:
    """A bar and a table of what fills the context window, plus the largest items."""
    rows = [("pumila instructions", rep.instructions), (rep.project_file or "Project file", rep.project),
            ("Tool definitions", rep.tools), ("Your messages", rep.user), ("Replies", rep.replies),
            ("Tool calls", rep.tool_calls), ("Tool results", rep.tool_results), ("Summary", rep.summary)]
    free = max(0, rep.num_ctx - rep.reserve - rep.used)
    width = 50

    def cells(n: int) -> int:
        return max(1, round(n / rep.num_ctx * width)) if n else 0

    bar = Text()
    for (_, n), color in zip(rows, CONTEXT_COLORS, strict=True):
        bar.append("█" * cells(n), style=color)
    bar.append("░" * max(0, width - len(bar) - cells(rep.reserve)), style="dim")
    bar.append("▒" * cells(rep.reserve), style="dim")
    c.print(f"[bold]Context[/] ≈ {rep.used:,} of {rep.num_ctx:,} tokens used · {free:,} free")
    c.print(bar)
    table = Table.grid(padding=(0, 2))
    for _ in range(3):
        table.add_column()
    table.columns[1].justify = "right"
    for (label, n), color in zip(rows, CONTEXT_COLORS, strict=True):
        if n or label in ("pumila instructions", "Tool definitions"):
            table.add_row(Text("█ ", style=color) + Text(label), f"{n:,}", f"{100 * n / rep.num_ctx:.0f}%")
    table.add_row(Text("░ Free", style="dim"), f"{free:,}", f"{100 * free / rep.num_ctx:.0f}%")
    table.add_row(Text("▒ Kept for the reply", style="dim"), f"{rep.reserve:,}",
                  f"{100 * rep.reserve / rep.num_ctx:.0f}%")
    c.print(table)
    if rep.items:
        c.print("[bold]Largest items[/]")
        for label, n in rep.items:
            c.print(f"  {n:>6,}  {escape(label)}")
    c.print("[dim]When free space runs out, pumila trims old tool output, then summarises older steps. "
            "/compact does that now; /clear starts over. Counts are estimates (about 3.5 characters a token).[/]")


_ENDINGS = {"complete": "finished", "step_limit": "hit the step limit", "stopped": "stopped by you",
            "error": "stopped on an error", "denied": "stopped: approvals needed"}


def render_diff(c: Console, changes: Changes, since: str) -> None:
    n = len(changes.files)
    c.print(f"[bold]{n} file{'s' if n != 1 else ''} changed[/] since {escape(since)}:")
    for path, added, removed in changes.files[:DIFF_FILES]:
        counts = "[dim]binary[/]" if added is None else f"[green]+{added}[/] [red]-{removed}[/]"
        c.print(f"  {counts}  {escape(path)}")
    rest = changes.files[DIFF_FILES:]
    if rest:
        added = sum(a or 0 for _, a, _ in rest)
        removed = sum(r or 0 for _, _, r in rest)
        c.print(f"  [dim]… and {len(rest):,} more files, +{added:,} -{removed:,} lines[/]")
    lines = changes.patch.splitlines()
    if lines:
        c.print(Syntax("\n".join(lines[:DIFF_LINES]), "diff", theme="ansi_dark", word_wrap=True))
    if len(lines) > DIFF_LINES:
        c.print(f"[dim]… {len(lines) - DIFF_LINES:,} more lines of diff not shown.[/]")
    if changes.patch_files < n:
        c.print(f"[dim]… the diff covers the first {changes.patch_files} of the {n} files; the rest would be "
                "too long to show here.[/]")


def render_stats(c: Console, st: dict | None) -> None:
    """The numbers the summary line used to carry, on request."""
    if not st:
        c.print("No task yet in this session.")
        return
    secs = st.get("seconds")
    took = f", {secs:.0f} s" if secs is not None else ""
    c.print(f"[bold]Last task[/]: {_ENDINGS.get(st.get('reason'), st.get('reason'))}{took}, "
            f"{st.get('steps', 0)} model step{'s' if st.get('steps') != 1 else ''}")
    out, out_s = st.get("eval_count", 0), st.get("eval_seconds", 0)
    read, read_s = st.get("prompt_eval_count", 0), st.get("prompt_eval_seconds", 0)
    if out:
        speed = f" at {out / out_s:.0f} tokens/s" if out_s else ""
        c.print(f"  Wrote {out:,} tokens{speed}")
    if read:
        # Ollama's count includes the part of the prompt it reused from the step before, unprocessed: the
        # time is for the new part only, so the two don't make a speed.
        steps = st.get("steps", 0)
        c.print(f"  Prompt: {read:,} tokens sent" + (f" over {steps} steps" if steps > 1 else "")
                + (f", {read_s:.0f} s of processing" if read_s else ""))
        if steps > 1:
            c.print("  [dim]Each step sends the whole conversation again; Ollama reuses the part it has "
                    "already processed.[/]")
    hiccups = [f"{st[k]} {label}" for k, label in (("invalid_calls", "malformed tool calls"),
               ("text_calls", "tool calls written as text"), ("loops", "repeating replies cut off"),
               ("repeats", "repeated calls flagged"),
               ("memory_stepdowns", "steps down in context after running out of GPU memory")) if st.get(k)]
    if hiccups:
        c.print("  [dim]" + ", ".join(hiccups) + "[/]")
