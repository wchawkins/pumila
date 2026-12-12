"""Interactive terminal session and one-shot runs."""
from __future__ import annotations

import asyncio
import contextlib
import signal
from dataclasses import replace
from pathlib import Path

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import FileHistory
from rich.console import Console
from rich.markup import escape

from .. import __version__
from ..core import store
from ..core.agent import Agent, ApprovalRequest, Approver, Decision, Done
from ..core.config import Config
from ..core.llm import OllamaBackend, OllamaError
from ..core.models import ModelManager
from ..core.tools import MODES, Workspace
from ..core.tools.checkpoint import CheckpointError
from .render import AutoDeny, Renderer, StopRun, TerminalApprover, working_label

# name -> (arguments, description). Drives both /help and the suggestions shown after typing "/".
COMMANDS = {
    "/model": ("[name]", "show or switch the model; /model auto lets the router choose"),
    "/mode": ("[mode]", "show or set approvals: read-only, ask, auto-edit or full-auto"),
    "/think": ("", "toggle thinking (slower, often better for tricky tasks)"),
    "/undo": ("", "restore files to before the agent's last turn"),
    "/context": ("", "show how full the context window is"),
    "/clear": ("", "start a new conversation (keeps undo history)"),
    "/help": ("", "list commands"),
    "/exit": ("", "quit (or Ctrl+D)"),
}

HELP = "[bold]Commands[/] (type / to see them as you go)\n" + "\n".join(
    escape(f"  {name + (' ' + args if args else ''):<16}{desc}") for name, (args, desc) in COMMANDS.items()) + """
[bold]Approvals[/]
  y yes · n no · a always (that tool, rest of the session) · s stop
  or type a reason to decline, and the model gets it as feedback
While the agent works, Ctrl+C stops it."""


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
        options = {"/mode": list(MODES), "/model": ["auto", *self.models]}.get(cmd, [])
        for option in options:
            if option.startswith(arg) and option != arg:
                yield Completion(option, start_position=-len(arg))

EXIT_CODES = {"complete": 0, "error": 1, "step_limit": 2, "stopped": 130, "denied": 3}


def check_workspace(root: Path) -> str | None:
    """Refuse workspaces that are far too broad to hand to an agent."""
    if root == Path("/") or root == Path.home().resolve():
        return (f"Refusing to use {root} as the workspace: it's too broad. "
                "cd into a project folder, or pass -C <project>.")
    return None


class Session:
    def __init__(self, config: Config, root: Path, console: Console, interactive: bool,
                 approvals: PromptSession | None = None):
        """`approvals`: a prompt to ask for approvals on, when the session isn't interactive
        (for example `smolcoder run` with piped input still has the terminal, via /dev/tty)."""
        self.console = console
        self.backend = OllamaBackend(config.ollama_host)
        self.models = ModelManager(self.backend)
        self.workspace = Workspace(root, allow_secrets=config.allow_secrets)
        self.prompt: PromptSession | None = None
        self.completer: SlashCompleter | None = None
        self.approver: Approver
        if interactive:
            store.data_dir().mkdir(parents=True, exist_ok=True)
            self.completer = SlashCompleter()
            self.prompt = PromptSession(history=FileHistory(str(store.data_dir() / "cli_history")),
                                        completer=self.completer, complete_while_typing=True)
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
        return decision

    @property
    def declined(self) -> int:
        """Actions declined because no one could approve them."""
        return self.approver.declined if isinstance(self.approver, AutoDeny) else 0

    # ------------------------------------------------------------ running a task

    async def run_task(self, task: str) -> str:
        """Run one task, rendering events. Returns the Done reason ('stopped' on Ctrl+C)."""
        loop = asyncio.get_running_loop()
        current = asyncio.current_task()
        reason = "stopped"
        gen = self.agent.run(task)
        stop_requested = False

        def on_sigint() -> None:
            nonlocal stop_requested
            stop_requested = True
            if current:
                current.cancel()

        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(signal.SIGINT, on_sigint)
        self.renderer.start()
        try:
            async for ev in gen:
                self.renderer.event(ev)
                if ev.type == "done":
                    reason = ev.reason
        except StopRun:
            self.renderer.event(Done("stopped"))
        except asyncio.CancelledError:
            if not stop_requested:
                raise                      # cancelled by something other than Ctrl+C
            if current:
                current.uncancel()
            self.renderer.event(Done("stopped"))
        finally:
            self.renderer.idle()
            with contextlib.suppress(NotImplementedError):
                loop.remove_signal_handler(signal.SIGINT)
            await gen.aclose()
        return reason

    # ------------------------------------------------------------ interactive loop

    def banner(self) -> None:
        c = self.console
        cfg = self.agent.config
        model = "auto (router picks per task)" if self.agent.auto else self.agent.model
        c.print(f"[bold]smolcoder[/] {__version__} [dim]·[/] {escape(model)} [dim]·[/] "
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
            return False
        except OllamaError as e:
            c.print(f"[yellow]› Ollama returned an error: {escape(e.message)}[/]")
            return False
        if self.agent.auto:
            return False           # the router picks per task, keeping whatever is loaded if it can
        model = self.agent.model
        wanted = {model, model if ":" in model else f"{model}:latest"}
        if not wanted & set(installed):
            c.print(f"[yellow]› {escape(model)} isn't installed. Install it with: ollama pull {escape(model)}[/]")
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
            try:
                changed = await asyncio.to_thread(self.agent.checkpoints.undo)
                c.print(f"Restored {len(changed)} file(s): " + ", ".join(escape(p) for p in changed)
                        if changed else "Nothing had changed since that checkpoint.")
            except CheckpointError as e:
                c.print(f"[yellow]{escape(str(e))}[/]")
        elif cmd == "/context":
            used, budget = self.agent.context_usage()
            c.print(f"Context: ~{used:,} of {budget:,} tokens ({100 * used // max(budget, 1)}%) "
                    f"· num_ctx {self.agent.config.num_ctx:,}")
        elif cmd == "/clear":
            self.agent.reset()
            c.print("Started a new conversation.")
        else:
            c.print(f"[red]Unknown command {escape(cmd)}. Try /help.[/]")
        return None
