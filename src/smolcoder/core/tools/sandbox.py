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
import fnmatch
import os
import re
import signal
from dataclasses import dataclass
from pathlib import Path

# Files the agent may not read or write unless the user explicitly allows them.
SECRET_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
    ".netrc", ".npmrc", ".pypirc", "credentials", "credentials.*", "*.keystore",
)
# Paths the agent may read but never write.
PROTECTED_WRITE_DIRS = (".git",)

# Environment variables passed to commands; anything that looks like a secret is dropped.
_KEEP_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "SHELL", "TMPDIR", "VIRTUAL_ENV",
             "PYTHONPATH", "GOPATH", "CARGO_HOME", "RUSTUP_HOME", "JAVA_HOME", "NVM_DIR")
_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.IGNORECASE)


class SandboxError(Exception):
    """A tool call tried to leave the workspace or touch a protected file."""


@dataclass
class CommandResult:
    exit_code: int | None      # None when the command timed out
    output: str                # stdout and stderr, interleaved
    timed_out: bool = False
    left_running: bool = False     # it started processes that outlived it; they were stopped


class Workspace:
    def __init__(self, root: str | os.PathLike, allow_secrets: bool = False):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError(f"Workspace root is not a directory: {self.root}")
        self.allow_secrets = allow_secrets

    # ---- paths ----

    def resolve(self, path: str, *, for_write: bool = False) -> Path:
        """Turn a model-supplied path into an absolute path inside the workspace."""
        if not isinstance(path, str) or not path.strip():
            raise SandboxError("Path must be a non-empty string.")
        raw = Path(path.strip())
        candidate = raw if raw.is_absolute() else self.root / raw
        # resolve() follows symlinks, including ones in parent directories.
        resolved = candidate.resolve(strict=False)
        if resolved != self.root and not resolved.is_relative_to(self.root):
            raise SandboxError(f"'{path}' is outside the workspace ({self.root}).")
        rel = resolved.relative_to(self.root)
        if not self.allow_secrets and self.is_secret(rel):
            raise SandboxError(f"'{rel}' looks like a secrets file; smolcoder won't open it.")
        if for_write and rel.parts and rel.parts[0] in PROTECTED_WRITE_DIRS:
            raise SandboxError(f"'{rel}' is inside {rel.parts[0]}/, which the agent may not modify.")
        return resolved

    def rel(self, path: Path) -> str:
        r = path.relative_to(self.root)
        return "." if str(r) == "." else r.as_posix()

    @staticmethod
    def is_secret(rel: Path) -> bool:
        return any(fnmatch.fnmatch(rel.name, pat) for pat in SECRET_PATTERNS)

    # ---- commands ----

    def command_env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k in _KEEP_ENV and not _SECRET_ENV.search(k)}
        env.update({"TERM": "dumb", "NO_COLOR": "1", "PAGER": "cat", "GIT_PAGER": "cat",
                    "GIT_TERMINAL_PROMPT": "0", "PYTHONUNBUFFERED": "1", "CI": "1"})
        return env

    async def run(self, command: str, timeout: float = 120.0, max_bytes: int = 2_000_000) -> CommandResult:
        """Run a shell command in the workspace root.

        The command gets its own process group. When the shell exits, times
        out or is stopped, everything still in that group is killed, so
        nothing it started (`server &`) outlives it or holds its output open.
        """
        proc = await asyncio.create_subprocess_exec(
            "/bin/sh", "-c", command,
            cwd=self.root, env=self.command_env(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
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
            left_running = _group_alive(proc.pid)
        except TimeoutError:
            timed_out = True
        finally:
            _kill_group(proc.pid)
            # A process that left the group (setsid) could still hold the pipe: don't wait on it forever.
            waiter = asyncio.ensure_future(proc.wait())
            await asyncio.wait({reader, waiter}, timeout=2)
            reader.cancel()
            waiter.cancel()
        output = b"".join(chunks).decode(errors="replace")
        if size > max_bytes:
            output += f"\n[output stopped after {max_bytes} bytes]"
        return CommandResult(None if timed_out else proc.returncode, output, timed_out, left_running)


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
