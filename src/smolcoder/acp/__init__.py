"""Agent Client Protocol adapter: smolcoder inside editors such as Zed and JetBrains IDEs.

The editor starts `smolcoder acp` and talks JSON-RPC with it over stdin and stdout.
"""
from __future__ import annotations

import asyncio
import os
import sys

from .server import AcpServer


def _private_stdio() -> tuple[int, int]:
    """Keep the protocol's stdin and stdout for ourselves.

    Returns private copies of fds 0 and 1, then points fd 0 at the null device and fd 1 at stderr.
    Nothing the agent runs (tests, git, a dev server) can then read the editor's messages or print
    into the stream, whatever it inherits."""
    in_fd, out_fd = os.dup(0), os.dup(1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    if sys.platform == "win32":
        # subprocess hands children the Win32 standard handles, which dup2 doesn't change.
        import ctypes
        import msvcrt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(0))      # STD_INPUT_HANDLE
        kernel32.SetStdHandle(-11, msvcrt.get_osfhandle(1))      # STD_OUTPUT_HANDLE
    sys.stdout = sys.stderr
    return in_fd, out_fd


def serve() -> int:
    from ..core.tools.sandbox import stop_jobs_on_hangup
    from .jsonrpc import StdioTransport

    in_fd, out_fd = _private_stdio()
    stop_jobs_on_hangup(terminate=True)     # editors end their agents with SIGTERM
    asyncio.run(AcpServer(StdioTransport(in_fd, out_fd)).run())
    return 0


__all__ = ["AcpServer", "serve"]
