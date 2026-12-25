"""Test helpers that work the same on macOS, Linux and Windows (Git Bash)."""
from __future__ import annotations

import asyncio
import os
import socketserver
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from pumila.core.tools.procs import shell

WINDOWS = sys.platform == "win32"
# The Python running the tests, quoted for the command shell (forward slashes: Git Bash reads C:/x).
PY = f'"{Path(sys.executable).as_posix()}"'


def _can_symlink() -> bool:
    """Windows allows symlinks only with Developer Mode or admin rights."""
    with tempfile.TemporaryDirectory() as d:
        try:
            os.symlink(d, os.path.join(d, "link"))
            return True
        except (OSError, NotImplementedError):
            return False


needs_symlink = pytest.mark.skipif(not _can_symlink(), reason="symlinks need Developer Mode on Windows")
posix_only = pytest.mark.skipif(WINDOWS, reason="POSIX behaviour")
windows_only = pytest.mark.skipif(not WINDOWS, reason="Windows behaviour")
# Tests written in sh syntax: everywhere but a Windows machine without Git Bash.
requires_bash = pytest.mark.skipif(shell().kind == "powershell", reason="needs sh syntax (Git Bash)")


def sh_path(p: Path) -> str:
    """A path quoted for the command shell."""
    return f'"{p.as_posix()}"'


def ticker(marker: Path) -> str:
    """A command that keeps appending to `marker` until it's killed: a stand-in for a server, whose
    liveness can be seen on any OS (a PID from Git Bash's `$!` isn't a Windows PID)."""
    code = (f"import itertools, time; [(open({marker.as_posix()!r}, 'a').write('x'), time.sleep(0.05)) "
            "for _ in itertools.count()]")
    return f'{PY} -c "{code}"'


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except FileNotFoundError:
        return 0


async def ticking(marker: Path, within: float = 5.0) -> bool:
    """True once `marker` is growing."""
    loop = asyncio.get_running_loop()
    end = loop.time() + within
    first = _size(marker)
    while loop.time() < end:
        await asyncio.sleep(0.2)
        if _size(marker) > first:
            return True
    return False


async def stopped(marker: Path, within: float = 5.0) -> bool:
    """True once `marker` stops growing (whatever wrote to it is gone)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + within
    while loop.time() < end:
        before = _size(marker)
        await asyncio.sleep(0.4)
        if _size(marker) == before:
            return True
    return False


class LocalServer(ThreadingHTTPServer):
    """An HTTP server that starts at once. HTTPServer looks up the computer's full name when it binds, which
    nothing here needs and which took 35 s for each server on GitHub's Macs."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]
