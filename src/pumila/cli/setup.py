"""`pumila setup`: get this machine ready, asking before every change.

  1. Ollama: installed and running? If not, offer Ollama's own installer (shown in full first).
  2. Memory and disk: which model fits, and is there room for it?
  3. Models: offer the recommended one (and the other tested one), with sizes, then download it.
  4. git (checkpoints and undo), and on Windows Git Bash (the shell small models do best in).
  5. Config: if a smaller model was chosen, offer to make it the default; on a Mac whose memory tier
     hasn't been measured, offer that tier's context size (a no is the default).

`pumila setup --check` only reports. Exit code 0 means ready to use.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
from collections.abc import Callable

import httpx
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

from ..core import system
from ..core.config import DEFAULT_MODEL, load_config, set_user_setting, user_config_path
from ..core.llm import OllamaBackend, OllamaError
from ..core.models.catalog import optional_extras, recommended, tier_for
from ..core.tools.procs import find_git_bash

Ask = Callable[[str, bool], bool]


def ask_yes_no(question: str, default: bool) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{question} {hint} ").strip().lower()
    except EOFError:
        return False                      # no one to answer: change nothing
    return default if not answer else answer in ("y", "yes")


class Setup:
    def __init__(self, console: Console, check_only: bool, ask: Ask = ask_yes_no,
                 backend: OllamaBackend | None = None):
        self.c = console
        self.check_only = check_only
        self.ask = ask
        self.backend = backend or OllamaBackend(load_config().ollama_host)
        self.problems: list[str] = []

    # ---- output ----

    def ok(self, text: str) -> None:
        self.c.print(f"[green]✓[/] {text}")

    def problem(self, text: str) -> None:
        self.problems.append(text)
        self.c.print(f"[yellow]✗[/] {text}")

    def note(self, text: str) -> None:
        self.c.print(f"  [dim]{text}[/]")

    # ---- steps ----

    async def run(self) -> int:
        what = "Checking" if self.check_only else "Setting up"
        self.c.print(f"[bold]{what} pumila on {system.os_label()}[/]"
                     + ("" if self.check_only else " [dim](nothing changes without a yes)[/]"))
        if await self.ollama():
            installed = await self.models()
            await self.default_model(installed)
            self.default_context()
        self.tools()
        if self.problems:
            self.c.print(f"\n[yellow]Not ready yet:[/] {len(self.problems)} thing(s) above need attention."
                         + (" Run [bold]pumila setup[/] to fix them." if self.check_only else ""))
            return 1
        self.c.print("\n[green]Ready.[/] cd into a project and run [bold]pumila[/].")
        return 0

    async def _version(self) -> str | None:
        try:
            return await self.backend.version() or "?"
        except (httpx.HTTPError, OllamaError):
            return None

    async def _wait_for_ollama(self, seconds: float) -> str | None:
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while loop.time() < end:
            if version := await self._version():
                return version
            await asyncio.sleep(1)
        return None

    async def ollama(self) -> bool:
        version = await self._version()
        if version:
            self.ok(f"Ollama {escape(version)} is running ({escape(self.backend.host)})")
            return True
        binary = system.ollama_binary()
        if binary:
            self.c.print("[yellow]✗[/] Ollama is installed but not running. "
                         f"To start it, {system.ollama_start_hint()}.")
            if not self.check_only and system.PLATFORM == "darwin" and self.ask("Start the Ollama app now?", True):
                subprocess.Popen(["open", "-a", "Ollama"])  # noqa: S603, S607
                version = await self._wait_for_ollama(30)
        else:
            cmd = system.ollama_install_command()
            self.c.print("[yellow]✗[/] Ollama isn't installed. pumila runs models through it.")
            self.note(f"Ollama's own installer, from ollama.com:  {escape(cmd[-1])}")
            self.note(f"Or download it yourself: {system.OLLAMA_DOWNLOAD_PAGE}")
            if not self.check_only and self.ask("Run Ollama's installer now?", False):
                subprocess.run(cmd, check=False)  # noqa: S603 - a fixed command, shown and approved first
                version = await self._wait_for_ollama(60)
                if version is None and system.ollama_binary():
                    self.note(f"Installed. To start it, {system.ollama_start_hint()}, then run pumila setup again.")
        if version:
            self.ok(f"Ollama {escape(version)} is running")
            return True
        self.problems.append("Ollama isn't running")
        return False

    async def models(self) -> set[str]:
        ram = system.total_ram_gb()
        disk = system.free_disk_gb(system.models_dir())
        ram_text = f"{ram:.0f} GB memory" if ram else "memory unknown"
        disk_text = f"{disk:.0f} GB free for models" if disk is not None else "free disk space unknown"
        self.ok(f"{ram_text}, {disk_text}")
        try:
            installed = {m["name"] for m in await self.backend.list_models()}
        except (httpx.HTTPError, OllamaError) as e:
            self.problem(f"Couldn't list Ollama's models: {escape(str(e))}")
            return set()

        first = recommended(ram)
        for model in [first, *optional_extras(ram)]:
            have = _installed(model.name, installed)
            tag = "tested" if model.tested else "not tested on pumila's evals"
            label = f"{model.name} ({model.size_gb} GB, {model.note}; {tag})"
            if have:
                self.ok(f"{escape(label)} is installed")
                continue
            is_first = model is first
            if self.check_only:
                if is_first:
                    self.problem(f"{escape(label)} isn't installed: the model to start with on this machine")
                else:
                    self.note(f"Optional: {label}")
                continue
            self.c.print(f"  {escape(label)}")
            prompt = f"Download {model.name} ({model.size_gb} GB)" + ("?" if is_first else ", optional?")
            if disk is not None and disk < model.size_gb + 2:
                self.c.print(f"[yellow]  Only {disk:.0f} GB free: {model.name} needs {model.size_gb} GB.[/]")
            if self.ask(prompt, is_first):
                if await self.pull(model.name):
                    installed.add(model.name)
                    disk = system.free_disk_gb(system.models_dir())
            if is_first and not _installed(model.name, installed):
                self.problem(f"{escape(model.name)} isn't installed")
        await self._check_tools(first.name, installed)
        return installed

    async def _check_tools(self, name: str, installed: set[str]) -> None:
        if not _installed(name, installed):
            return
        try:
            caps = (await self.backend.show(name)).get("capabilities") or []
        except (httpx.HTTPError, OllamaError):
            return
        if "tools" not in caps:
            self.problem(f"{escape(name)} doesn't support tool calls in this Ollama; update Ollama")

    async def pull(self, name: str) -> bool:
        columns = [TextColumn("  {task.description}"), BarColumn(), DownloadColumn(), TransferSpeedColumn()]
        try:
            with Progress(*columns, console=self.c, transient=True) as progress:
                task = progress.add_task(name, total=None)
                async for chunk in self.backend.pull_stream(name):
                    if chunk.get("error"):
                        self.problem(f"Downloading {escape(name)} failed: {escape(str(chunk['error']))}")
                        return False
                    if chunk.get("total"):
                        progress.update(task, total=chunk["total"], completed=chunk.get("completed", 0),
                                        description=f"{name}: {chunk.get('status', '')}"[:60])
                    elif chunk.get("status"):
                        progress.update(task, description=f"{name}: {chunk['status']}"[:60])
        except httpx.HTTPError as e:
            self.problem(f"Downloading {escape(name)} failed: {escape(str(e))}")
            return False
        self.ok(f"Downloaded {escape(name)}")
        return True

    async def default_model(self, installed: set[str]) -> None:
        """If the model for this machine isn't the built-in default, offer to make it the default."""
        first = recommended(system.total_ram_gb())
        cfg = load_config()
        if first.name == DEFAULT_MODEL or cfg.model == first.name or not _installed(first.name, installed):
            return
        if cfg.model != DEFAULT_MODEL or self.check_only:
            return                        # the user chose a model already; leave it
        if self.ask(f"Use {first.name} by default (sets model in {user_config_path()})?", True):
            set_user_setting("model", first.name)
            self.ok(f"Default model: {escape(first.name)}")

    def default_context(self) -> None:
        """On a Mac whose memory tier isn't measured yet, offer its context size; a tested tier is
        applied by load_config already. A context the user set is left alone."""
        ram = system.unified_memory_gb()
        if ram is None:
            return
        tier, cfg = tier_for(ram), load_config()
        if tier.tested or cfg.num_ctx == tier.num_ctx or "num_ctx" in cfg.sources:
            return
        k = tier.num_ctx // 1024
        article = "an" if str(k)[0] == "8" else "a"
        self.c.print(f"  [dim]For a Mac with {tier.label}: {article} {k}K context (now {cfg.num_ctx // 1024}K); "
                     f"{escape(tier.note)}. Not yet measured on pumila's evals.[/]")
        if self.check_only:
            return
        if self.ask(f"Use {article} {k}K context (sets num_ctx in {user_config_path()})?", False):
            set_user_setting("num_ctx", tier.num_ctx)
            self.ok(f"Context: {k}K tokens")

    def tools(self) -> None:
        if shutil.which("git"):
            self.ok("git is installed (checkpoints and undo)")
        else:
            self.problem("git isn't installed: install it from https://git-scm.com (pumila uses it for undo)")
        if system.PLATFORM == "win32":
            bash = find_git_bash()
            if bash:
                self.ok(f"Git Bash found: commands run in it ({escape(bash)})")
            else:
                self.c.print("[yellow]![/] Git Bash wasn't found, so commands run in PowerShell. Small models "
                             "write Unix-style commands far more reliably: install Git for Windows "
                             "(https://git-scm.com/download/win).")


def _installed(name: str, installed: set[str]) -> bool:
    return name in installed or (":" not in name and f"{name}:latest" in installed)
