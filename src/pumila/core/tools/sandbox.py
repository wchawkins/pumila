"""Workspace confinement for agent tools.

Every path the model supplies goes through `Workspace.resolve()`, which
follows symlinks and refuses anything that ends up outside the workspace
root. Commands run with the workspace as their working directory, a
scrubbed environment, a timeout and an output cap.

This is a guard against model mistakes and prompt injection, not a
security sandbox: a command the user approves can still do anything the
user can. Approvals are the real control for commands.
"""
from __future__ import annotations

import asyncio
import atexit
import fnmatch
import os
import re
import signal
import stat
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .checkpoint import discard_all
from .procs import WINDOWS, ProcessGroup

if TYPE_CHECKING:
    from .browser import BrowserSession

# Files the agent may not read or write unless the user explicitly allows them.
SECRET_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
    ".netrc", ".npmrc", ".pypirc", "credentials", "credentials.*", "*.keystore", ".git-credentials",
)
# Paths the agent may read but never write.
PROTECTED_WRITE_DIRS = (".git",)

# Environment variables passed to commands; anything that looks like a secret is dropped.
_KEEP_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "SHELL", "TMPDIR", "VIRTUAL_ENV",
             "PYTHONPATH", "GOPATH", "CARGO_HOME", "RUSTUP_HOME", "JAVA_HOME", "NVM_DIR")
# Windows programs need these to start at all (SYSTEMROOT: Winsock; COMSPEC, PATHEXT: finding programs)
# or to find the user's folders and a temp dir (without TEMP, Python's tempfile falls back to the cwd).
_KEEP_ENV_WINDOWS = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "USERNAME",
                     "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
                     "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "SYSTEMDRIVE", "PSMODULEPATH",
                     "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "MSYSTEM")
_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.IGNORECASE)


def _name_key(name: str) -> str:
    """A file name as the filesystem compares it. macOS and Windows ignore case (`.ENV` opens `.env`), and
    Windows also drops trailing dots and spaces (`.env.` opens `.env`)."""
    name = name.lower()
    return (name.rstrip(". ") or name) if WINDOWS else name


def native_path(path: str) -> str:
    """On Windows, a model-supplied path in Git Bash's form (`/c/Users/me`) as Windows writes it, and an
    NTFS alternate data stream (`.env:secret`, `x::$DATA`) refused outright."""
    if not WINDOWS:
        return path
    m = re.match(r"^/([a-zA-Z])(/|$)", path)
    if m:
        path = f"{m.group(1).upper()}:/{path[m.end():]}"
    if ":" in path[2:] or (":" in path[:2] and not re.match(r"^[a-zA-Z]:", path)):
        raise SandboxError(f"'{path}' names an alternate data stream; use a plain file path.")
    return path


def too_broad(root: Path) -> bool:
    """A filesystem root (/, C:\\) or the home folder: far too much to hand to an agent."""
    root = root.resolve()
    return root.parent == root or root == Path.home().resolve()


class SandboxError(Exception):
    """A tool call tried to leave the workspace or touch a protected file."""


@dataclass
class CommandResult:
    exit_code: int | None      # None when the command timed out
    output: str                # stdout and stderr, interleaved
    timed_out: bool = False
    left_running: bool = False     # it started processes that outlived it; they were stopped


MAX_JOBS = 3                  # background commands running at once, per workspace
JOB_HEAD_BYTES = 4096         # a job's first output (the startup banner, with its URL) is kept...
JOB_TAIL_BYTES = 16384        # ...and its latest output; the rest is drained and dropped
STOP_GRACE_SECONDS = 2.0      # SIGTERM, then SIGKILL
_URL = re.compile(r"https?://[^\s'\"<>)\]]+")


@dataclass
class BackgroundJob:
    """A command that keeps running after run_command returns: a dev server or a watcher.

    Its output is read continuously, so a chatty server never blocks on a full pipe; only the first and
    the latest bytes are kept. It runs in its own process group, and stopping it stops the whole group
    (e.g. Flask's reloader child, which holds the port).
    """
    id: int
    command: str
    proc: asyncio.subprocess.Process
    started: float = field(default_factory=time.monotonic)
    head: bytearray = field(default_factory=bytearray)
    tail: bytearray = field(default_factory=bytearray)
    received: int = 0             # bytes of output so far
    reported: int = 0             # bytes already shown to the model
    reported_exit: bool = False
    reader: asyncio.Task | None = None
    group: ProcessGroup | None = None

    @property
    def pid(self) -> int:
        return self.proc.pid

    @property
    def running(self) -> bool:
        return self.proc.returncode is None

    def _feed(self, data: bytes) -> None:
        if len(self.head) < JOB_HEAD_BYTES:
            self.head += data[: JOB_HEAD_BYTES - len(self.head)]
        self.tail += data
        del self.tail[:-JOB_TAIL_BYTES]
        self.received += len(data)

    def output(self) -> str:
        """The first output, and the latest if there's been more since."""
        if self.received <= len(self.head):
            return clean_output(self.head.decode(errors="replace"))
        latest = bytes(self.tail[-(self.received - len(self.head)):])
        gap = self.received - len(self.head) - len(latest)
        return clean_output(self.head.decode(errors="replace") + (f"\n[... {gap} bytes ...]\n" if gap else "")
                            + latest.decode(errors="replace"))

    def url(self) -> str | None:
        """The address it printed, preferring a local one (a server on 0.0.0.0 prints several)."""
        urls = [u.rstrip(".,;") for u in _URL.findall(self.head.decode(errors="replace"))]
        local = [u for u in urls if "127.0.0.1" in u or "localhost" in u]
        return (local or urls or [None])[0]

    def news(self, max_chars: int = 1500) -> str:
        """Output since the model last saw this job, and whether it has stopped; "" if nothing new."""
        parts = []
        new = self.received - self.reported
        if new > 0:
            text = clean_output(bytes(self.tail[-min(new, len(self.tail)):]).decode(errors="replace")).strip()
            if len(text) > max_chars:
                text = "…" + text[-max_chars:]
            if text:
                parts.append(text)
            self.reported = self.received
        if not self.running and not self.reported_exit:
            parts.append(f"(job {self.id} has stopped: exit code {self.proc.returncode})")
            self.reported_exit = True
        return "\n".join(parts)


def clean_output(text: str) -> str:
    """Command output as the model should read it: CRLF as LF, and a line that redraws itself with \r
    (a progress bar) as only its last state."""
    text = text.replace("\r\n", "\n")
    if "\r" not in text:
        return text
    return "\n".join(next((p for p in reversed(line.split("\r")) if p), "") for line in text.split("\n"))


# Workspaces with background jobs, so they can be stopped when the process exits or its terminal closes.
_LIVE: weakref.WeakSet[Workspace] = weakref.WeakSet()


def kill_all_jobs_now() -> None:
    """Kill every background job of every workspace, synchronously: for atexit and signal handlers."""
    for ws in list(_LIVE):
        ws.kill_jobs_now()


atexit.register(kill_all_jobs_now)


def stop_jobs_on_hangup(terminate: bool = False) -> None:
    """Closing the terminal sends SIGHUP, whose default action skips atexit; background jobs run in their
    own sessions, so they'd survive it. Kill them first, then end the way the signal normally would.
    `terminate`: SIGTERM too, which is how editors end the agents they start (`pumila acp`)."""
    if WINDOWS:                        # each command's Job Object ends with pumila instead
        return

    def handler(signum, frame):
        kill_all_jobs_now()
        discard_all()                      # atexit is skipped too: delete the undo snapshots
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
    for sig in (signal.SIGHUP, signal.SIGTERM) if terminate else (signal.SIGHUP,):
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):  # not the main thread
            pass


def _hard_linked(path: Path) -> bool:
    try:
        st = path.stat()
    except OSError:
        return False                      # a new file
    return stat.S_ISREG(st.st_mode) and st.st_nlink > 1


class Workspace:
    def __init__(self, root: str | os.PathLike, allow_secrets: bool = False):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError(f"Workspace root is not a directory: {self.root}")
        self.allow_secrets = allow_secrets
        self.started = time.time()            # files older than this were here before the session (H29)
        self.jobs: dict[int, BackgroundJob] = {}
        self._next_job = 1
        self.browser: BrowserSession | None = None    # set by the browser tool on first use

    # ---- paths ----

    def resolve(self, path: str, *, for_write: bool = False) -> Path:
        """Turn a model-supplied path into an absolute path inside the workspace."""
        if not isinstance(path, str) or not path.strip():
            raise SandboxError("Path must be a non-empty string.")
        raw = Path(native_path(path.strip()))
        candidate = raw if raw.is_absolute() else self.root / raw
        # resolve() follows symlinks, including ones in parent directories.
        resolved = candidate.resolve(strict=False)
        if resolved != self.root and not resolved.is_relative_to(self.root):
            raise SandboxError(f"'{path}' is outside the workspace ({self.root}).")
        rel = resolved.relative_to(self.root)
        if not self.allow_secrets and self.is_secret(rel):
            raise SandboxError(f"'{rel.as_posix()}' looks like a secrets file; pumila won't open it.")
        # At any depth: a nested repository's .git/hooks would run on the user's next git command there.
        protected = next((p for p in rel.parts if _name_key(p) in PROTECTED_WRITE_DIRS), None)
        if for_write and protected:
            raise SandboxError(f"'{rel.as_posix()}' is inside {protected}/, which the agent may not modify.")
        if for_write and _hard_linked(resolved):
            # The same file is also somewhere else (package managers' caches link files into .venv and
            # node_modules), possibly outside the workspace: writing it would change that copy too.
            raise SandboxError(f"'{rel.as_posix()}' is hard-linked to another file, maybe outside the workspace; "
                               "pumila won't write it.")
        return resolved

    def rel(self, path: Path) -> str:
        r = path.relative_to(self.root)
        return "." if str(r) == "." else r.as_posix()

    @staticmethod
    def is_secret(rel: Path) -> bool:
        name = _name_key(rel.name)
        if name == "config" and len(rel.parts) > 1 and _name_key(rel.parts[-2]) == ".git":
            return True                       # remote URLs can carry access tokens (https://user:token@host)
        return any(fnmatch.fnmatchcase(name, pat) for pat in SECRET_PATTERNS)

    # ---- commands ----

    def command_env(self) -> dict[str, str]:
        keep = _KEEP_ENV + _KEEP_ENV_WINDOWS if WINDOWS else _KEEP_ENV
        # Windows environment names are case-insensitive (os.environ upper-cases them there).
        env = {k: v for k, v in os.environ.items()
               if (k.upper() if WINDOWS else k) in keep and not _SECRET_ENV.search(k)}
        env.update({"TERM": "dumb", "NO_COLOR": "1", "PAGER": "cat", "GIT_PAGER": "cat",
                    "GIT_TERMINAL_PROMPT": "0", "PYTHONUNBUFFERED": "1", "CI": "1",
                    # No one can type in an editor here. git keeps the message it prepared (`rebase
                    # --continue`, `merge`, `commit --amend`) instead of failing with "Terminal is dumb"
                    # (H24); a plain `git commit` with no -m still stops, at the empty message.
                    "GIT_EDITOR": "true"})
        if WINDOWS:     # Python's own output in UTF-8, not the console code page, which can't print most text
            env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        return env

    def command_prefix(self) -> list[str]:
        """A program the shell runs under (evals put it in a sandbox); none by default."""
        return []

    async def run(self, command: str, timeout: float = 120.0, max_bytes: int = 2_000_000) -> CommandResult:
        """Run a shell command in the workspace root.

        The command gets its own process group. When the shell exits, times
        out or is stopped, everything still in that group is killed, so
        nothing it started (`server &`) outlives it or holds its output open.
        """
        group = await ProcessGroup.start(command, self.root, self.command_env(), self.command_prefix())
        proc = group.proc
        chunks: list[bytes] = []
        size = 0

        async def read_all() -> None:
            nonlocal size
            assert proc.stdout is not None
            while data := await proc.stdout.read(65536):
                if size < max_bytes:
                    chunks.append(data[: max_bytes - size])
                size += len(data)

        async def shell_exit() -> None:
            # Not proc.wait(): since Python 3.12 it also waits for the output pipe to
            # close, which a background child (`server &`) holds open indefinitely.
            # returncode is set as soon as the shell itself exits.
            while proc.returncode is None:
                await asyncio.sleep(0.02)

        reader = asyncio.ensure_future(read_all())
        timed_out = left_running = False
        try:
            await asyncio.wait_for(shell_exit(), timeout)
            # The shell is done. Give its last output a moment to arrive, then
            # stop anything it left running in the background.
            await asyncio.wait({reader}, timeout=0.3)
            left_running = group.alive()
        except TimeoutError:
            timed_out = True
        finally:
            group.close()
            # A process that left the group (setsid) could still hold the pipe: don't wait on it forever.
            waiter = asyncio.ensure_future(proc.wait())
            await asyncio.wait({reader, waiter}, timeout=2)
            reader.cancel()
            waiter.cancel()
        output = clean_output(b"".join(chunks).decode(errors="replace"))
        if size > max_bytes:
            output += f"\n[output stopped after {max_bytes} bytes]"
        return CommandResult(None if timed_out else proc.returncode, output, timed_out, left_running)


    # ---- background jobs ----

    async def start_background(self, command: str, wait: float = 5.0) -> tuple[BackgroundJob | None,
                                                                              CommandResult | None]:
        """Start a command that keeps running. Waits up to `wait` seconds for it to start (less once it
        prints a URL). Returns (job, None) if it's still running, or (None, result) if it already exited,
        e.g. on a port in use or an import error, so the model sees that as a normal failure."""
        if sum(j.running for j in self.jobs.values()) >= MAX_JOBS:
            raise SandboxError(f"{MAX_JOBS} background commands are already running. Stop one first "
                               "(the user can with /jobs), or reuse one that's running.")
        group = await ProcessGroup.start(command, self.root, self.command_env(), self.command_prefix())
        proc = group.proc
        job = BackgroundJob(self._next_job, command, proc, group=group)

        async def drain() -> None:
            assert proc.stdout is not None
            while data := await proc.stdout.read(65536):
                job._feed(data)
        job.reader = asyncio.create_task(drain())

        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while loop.time() < deadline and job.running:
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), 0.2)
            except TimeoutError:
                if job.url():
                    await asyncio.sleep(0.3)          # let it finish printing its banner
                    break
        if not job.running:
            await asyncio.wait({job.reader}, timeout=1.0)
            group.close()                             # anything it left behind in its group
            return None, CommandResult(proc.returncode, job.output())
        self._next_job += 1
        self.jobs[job.id] = job
        job.reported = job.received                   # the caller shows this output
        _LIVE.add(self)
        return job, None

    async def stop_job(self, job: BackgroundJob) -> None:
        """Stop a job and everything it started: SIGTERM to its process group (CTRL_BREAK on Windows),
        then SIGKILL (ending its Job Object)."""
        assert job.group is not None
        job.group.terminate()
        try:
            await asyncio.wait_for(asyncio.shield(job.proc.wait()), STOP_GRACE_SECONDS)
        except TimeoutError:
            pass
        job.group.close()                             # stragglers, even after the leader exited
        try:                                          # proc.wait() also waits for the pipe (Python 3.12+),
            await asyncio.wait_for(asyncio.shield(job.proc.wait()), 2)   # which a process that left
        except TimeoutError:                          # the group could hold open
            pass
        if job.reader is not None:
            await asyncio.wait({job.reader}, timeout=1.0)
        self.jobs.pop(job.id, None)

    async def stop_all_jobs(self) -> list[BackgroundJob]:
        """Stop every background job, and the browser. Returns the jobs that were still running."""
        browser, self.browser = self.browser, None
        if browser is not None:
            await browser.close()
        running = [j for j in self.jobs.values() if j.running]
        for job in list(self.jobs.values()):
            await self.stop_job(job)
        return running

    def kill_jobs_now(self) -> None:
        """SIGKILL every job's process group without waiting: for exits that can't await."""
        for job in self.jobs.values():
            if job.group is not None:
                job.group.kill()

    def job_news(self) -> str:
        """New output from background jobs (e.g. a server's traceback after a request), for the model."""
        notes = []
        for job in self.jobs.values():
            text = job.news()
            if text:
                notes.append(f"[background job {job.id} ({job.command[:60]}):]\n{text}")
        return "\n".join(notes)
