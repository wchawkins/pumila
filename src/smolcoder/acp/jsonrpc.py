"""JSON-RPC 2.0 over newline-delimited JSON, as the Agent Client Protocol uses it on stdio.

A small `Peer` that is both server and client: the editor calls the agent (`session/prompt`), and the
agent calls the editor back (`session/request_permission`) while a call is still running. Each
incoming request runs in its own task, so a `session/cancel` is read while a prompt is running.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import threading
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

Handler = Callable[[dict[str, Any]], Awaitable[Any]]


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_dict(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            err["data"] = self.data
        return err


class Reply:
    """A handler's result plus work to do once the result has been sent, such as notifications about
    a session the client only knows of after reading the result."""

    def __init__(self, result: Any, then: Callable[[], Awaitable[None]]):
        self.result = result
        self.then = then


class Transport(Protocol):
    async def read_line(self) -> bytes | None:
        """The next line, or None at the end of input."""

    async def write_line(self, data: bytes) -> None:
        """Write one message; `data` has no newline."""


class StdioTransport:
    """Lines from one file descriptor, messages to another.

    A thread reads the input, because asyncio can't watch pipes on Windows' default event loop.
    The descriptors are private copies (see `acp.serve`): the process's own stdin and stdout point
    elsewhere, so nothing a tool runs can read the editor's messages or write into the stream."""

    def __init__(self, in_fd: int, out_fd: int):
        self._in_fd = in_fd
        self._out_fd = out_fd
        self._queue: asyncio.Queue[bytes | None] | None = None
        self._lock = threading.Lock()

    def _start(self) -> asyncio.Queue[bytes | None]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        def reader() -> None:
            try:
                with open(self._in_fd, "rb", closefd=False) as f:
                    for line in f:
                        loop.call_soon_threadsafe(queue.put_nowait, line)
            except (OSError, ValueError):
                pass
            finally:
                with contextlib.suppress(RuntimeError):        # the loop is already closed
                    loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=reader, name="acp-stdin", daemon=True).start()
        return queue

    async def read_line(self) -> bytes | None:
        if self._queue is None:
            self._queue = self._start()
        return await self._queue.get()

    async def write_line(self, data: bytes) -> None:
        payload = data + b"\n"
        with self._lock:
            while payload:
                n = os.write(self._out_fd, payload)
                payload = payload[n:]


class Peer:
    def __init__(self, transport: Transport, handlers: dict[str, Handler],
                 notification_handlers: dict[str, Handler] | None = None):
        self.transport = transport
        self.handlers = handlers
        self.notification_handlers = notification_handlers or {}
        self._next_id = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ sending

    async def _send(self, message: dict[str, Any]) -> None:
        await self.transport.write_line(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
                                        .encode("utf-8"))

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._send({"method": method, "params": params})

    async def request(self, method: str, params: dict[str, Any]) -> Any:
        """Call the other side and wait for its result. Raises RpcError if it answers with an error.
        If the caller is cancelled, the request is forgotten and a late answer is ignored."""
        self._next_id += 1
        rid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._waiting[rid] = fut
        try:
            await self._send({"id": rid, "method": method, "params": params})
            return await fut
        finally:
            self._waiting.pop(rid, None)

    # ------------------------------------------------------------ receiving

    async def serve(self) -> None:
        """Handle messages until the input ends, then stop waiting for answers."""
        try:
            while (line := await self.transport.read_line()) is not None:
                if line.strip():
                    await self._receive(line)
        finally:
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(RpcError(INTERNAL_ERROR, "The client closed the connection."))

    async def drain(self) -> None:
        """Wait for the requests still being handled."""
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _receive(self, line: bytes) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            await self._send({"id": None, "error": RpcError(PARSE_ERROR, "Parse error").to_dict()})
            return
        if not isinstance(msg, dict):
            await self._send({"id": None, "error": RpcError(INVALID_REQUEST, "Invalid request").to_dict()})
            return
        method = msg.get("method")
        if method is None:                          # an answer to one of our requests
            fut = self._waiting.get(msg.get("id"))  # type: ignore[arg-type]
            if fut is not None and not fut.done():
                if "error" in msg:
                    err = msg["error"] if isinstance(msg["error"], dict) else {}
                    fut.set_exception(RpcError(err.get("code", INTERNAL_ERROR), str(err.get("message", "")),
                                               err.get("data")))
                else:
                    fut.set_result(msg.get("result"))
            return
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(method, str) or not isinstance(params, dict):
            if "id" in msg:
                await self._send({"id": msg["id"], "error": RpcError(INVALID_REQUEST, "Invalid request").to_dict()})
            return
        if "id" not in msg:                         # a notification: no answer, unknown ones are ignored
            handler = self.notification_handlers.get(method)
            if handler is not None:
                try:
                    await handler(params)
                except Exception as e:  # noqa: BLE001 - a notification has no one to report to
                    print(f"smolcoder acp: {method} failed: {type(e).__name__}: {e}", file=sys.stderr)
            return
        task = asyncio.create_task(self._answer(msg["id"], method, params))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _answer(self, rid: Any, method: str, params: dict[str, Any]) -> None:
        handler = self.handlers.get(method)
        then: Callable[[], Awaitable[None]] | None = None
        try:
            if handler is None:
                raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")
            result = await handler(params)
            if isinstance(result, Reply):
                then, result = result.then, result.result
            reply: dict[str, Any] = {"id": rid, "result": result if result is not None else {}}
        except RpcError as e:
            reply = {"id": rid, "error": e.to_dict()}
        except asyncio.CancelledError:
            reply = {"id": rid, "error": RpcError(INTERNAL_ERROR, "Shutting down.").to_dict()}
        except Exception as e:  # noqa: BLE001 - answer the client instead of leaving it waiting
            print(f"smolcoder acp: {method} failed: {type(e).__name__}: {e}", file=sys.stderr)
            reply = {"id": rid, "error": RpcError(INTERNAL_ERROR, f"{type(e).__name__}: {e}").to_dict()}
        with contextlib.suppress(OSError):
            await self._send(reply)
            if then is not None:
                await then()
