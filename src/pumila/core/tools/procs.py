"""The shell commands run in, and control over everything a command starts.

macOS and Linux: `/bin/sh -c`, in a new session (process group). Stopping a
command signals the whole group, so nothing it started (`server &`) outlives it.

Windows: Git Bash when it's installed (small models write Unix commands), else
PowerShell. Each command runs in a Job Object, which holds every process it
starts, even ones whose parent has exited; terminating the job ends them all,
and closing pumila (or its console) closes the job and ends them too. Never
`os.kill(pid, 0)` on Windows: there, signal 0 is CTRL_C_EVENT.
"""
from __future__ import annotations

import asyncio
import base64
import os
import shutil
import signal
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

WINDOWS = sys.platform == "win32"
if WINDOWS:                                      # pragma: no cover - exercised by the Windows CI job
    from . import _winjob as _win


@dataclass(frozen=True)
class Shell:
    kind: str            # "sh", "bash" (Git Bash) or "powershell"
    path: str
    label: str           # for people and the model: "Git Bash", "PowerShell"

    def argv(self, command: str) -> list[str]:
        if self.kind == "powershell":
            # -EncodedCommand sidesteps Windows command-line quoting entirely. Output as UTF-8, and exit
            # with the command's own code: a failed program's code, 1 for a failed cmdlet, else 0.
            script = ("try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}\n"
                      "$OutputEncoding = [Text.Encoding]::UTF8\n"
                      f"{command}\n"
                      "$pumilaOk = $?; $pumilaCode = $LASTEXITCODE\n"
                      "if ($pumilaOk) { exit 0 } elseif ($pumilaCode) { exit $pumilaCode } else { exit 1 }")
            encoded = base64.b64encode(script.encode("utf-16-le")).decode()
            return [self.path, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
        if self.kind == "bash":
            # The command travels in the environment, not on the command line, where Windows' quoting
            # rules and MSYS's would each get a say.
            return [self.path, "-c", 'eval "$PUMILA_COMMAND"']
        return [self.path, "-c", command]

    def env(self, command: str) -> dict[str, str]:
        """Extra environment for this shell."""
        if self.kind == "bash":
            # MSYS_NO_PATHCONV: don't rewrite arguments that look like paths (`/d`, `/c/x`) for programs.
            return {"PUMILA_COMMAND": command, "MSYS_NO_PATHCONV": "1", "CHERE_INVOKING": "1"}
        return {}

    def prompt_note(self) -> str:
        """What the model needs to know about this shell; "" for /bin/sh, so prompts there don't change."""
        if self.kind == "bash":
            return " (commands run in Git Bash: use forward slashes in paths, and `python`, not `python3`)"
        if self.kind == "powershell":
            return (" (commands run in PowerShell: join commands with `;`, not `&&`; use `python`, not "
                    "`python3`)")
        return ""


def find_git_bash() -> str | None:
    """Git for Windows' bash.exe. Not System32\\bash.exe, which is WSL: a different filesystem."""
    candidates: list[Path] = []
    git = shutil.which("git")
    if git:
        exe = Path(git).resolve()          # <Git>\cmd\git.exe, <Git>\bin\git.exe or <Git>\mingw64\bin\git.exe
        candidates += [exe.parents[1] / "bin" / "bash.exe", exe.parents[2] / "bin" / "bash.exe"]
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if base := os.environ.get(var):
            candidates.append(Path(base) / "Git" / "bin" / "bash.exe")
    if base := os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(base) / "Programs" / "Git" / "bin" / "bash.exe")
    return next((str(p) for p in candidates if p.is_file()), None)


@cache
def shell() -> Shell:
    """The shell commands run in, chosen once per process."""
    if not WINDOWS:
        return Shell("sh", "/bin/sh", "sh")
    if bash := find_git_bash():
        return Shell("bash", bash, "Git Bash")
    ps = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
    return Shell("powershell", ps, "PowerShell")


# ---------------------------------------------------------------- process groups

class ProcessGroup:
    """A shell process and everything it starts."""

    def __init__(self, proc: asyncio.subprocess.Process):
        self.proc = proc
        self.pid = proc.pid
        self._job = None
        if WINDOWS:
            self._job = _win.job_for(proc.pid)

    @classmethod
    async def start(cls, command: str, cwd: Path, env: dict[str, str],
                    prefix: Sequence[str] = ()) -> ProcessGroup:
        """`prefix` runs the shell through another program that then becomes it (evals: `sandbox-exec`)."""
        sh = shell()
        kwargs: dict = {}
        if WINDOWS:
            # Its own console process group: Ctrl+C in pumila's terminal doesn't reach it, and
            # CTRL_BREAK_EVENT can ask it to stop. Suspended until it's in its job: Git Bash's bash.exe
            # is a launcher that starts the real bash, and if that happens before the launcher is in
            # the job, the real bash and the command escape it and outlive a timeout or Stop.
            kwargs["creationflags"] = 0x00000200 | 0x00000004     # CREATE_NEW_PROCESS_GROUP | CREATE_SUSPENDED
        else:
            kwargs["start_new_session"] = True
        proc = await asyncio.create_subprocess_exec(
            *prefix, *sh.argv(command), cwd=cwd, env={**env, **sh.env(command)},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            **kwargs,
        )
        group = cls(proc)
        if WINDOWS:
            _win.resume(proc.pid)
        return group

    def alive(self) -> bool:
        """Whether anything in the group is still running (the shell included, if it hasn't exited)."""
        if WINDOWS:
            return self._job is not None and _win.active_processes(self._job) > 0
        try:
            os.killpg(self.pid, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    def terminate(self) -> None:
        """Ask everything in the group to stop (SIGTERM; CTRL_BREAK_EVENT on Windows)."""
        if WINDOWS:
            try:
                os.kill(self.pid, signal.CTRL_BREAK_EVENT)
            except OSError:
                pass
            return
        _signal_group(self.pid, signal.SIGTERM)

    def kill(self) -> None:
        """End everything in the group now."""
        if WINDOWS:
            if self._job is not None:
                _win.terminate(self._job)
            return
        _signal_group(self.pid, signal.SIGKILL)

    def close(self) -> None:
        """Kill what's left and release the group (on Windows, its job handle)."""
        self.kill()
        if WINDOWS and self._job is not None:
            _win.close(self._job)
            self._job = None


def _signal_group(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass

