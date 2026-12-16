"""Async client for the Ollama REST API.

This is smolcoder's only model backend for now. Keep the public method
names stable: the engine, the model manager and the web server all
depend on them, and other backends (llama.cpp server, LM Studio) are
expected to implement the same methods later.
"""
from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_HOST = "http://localhost:11434"

# No read timeout for streams: model loading and long generations can be slow.
_STREAM_TIMEOUT = httpx.Timeout(10.0, read=None)


class OllamaError(Exception):
    """Ollama answered with an error status; `status` is the HTTP code."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _normalise_host(host: str | None) -> str:
    """The URL to reach Ollama at, read the way Ollama reads OLLAMA_HOST: without a scheme the port
    defaults to 11434 ("0.0.0.0" means 0.0.0.0:11434). A listen-on-everything address (0.0.0.0, ::) or
    no host at all means this machine: Windows can't connect to 0.0.0.0."""
    host = (host or os.environ.get("OLLAMA_HOST") or DEFAULT_HOST).strip().rstrip("/")
    has_scheme = "://" in host
    url = urlsplit(host if has_scheme else "http://" + host)
    name = url.hostname or "127.0.0.1"
    if name in ("0.0.0.0", "::"):  # noqa: S104 - recognising it, not binding to it
        name = "127.0.0.1"
    if ":" in name:
        name = f"[{name}]"
    try:
        port = url.port
    except ValueError:
        port = None
    if port is None and not has_scheme:
        port = 11434
    return urlunsplit((url.scheme, name + (f":{port}" if port else ""), url.path, "", ""))


def _error_message(body: str, status: int) -> str:
    try:
        return json.loads(body).get("error") or body or f"HTTP {status}"
    except (ValueError, AttributeError):
        return body or f"HTTP {status}"


class OllamaBackend:
    def __init__(self, host: str | None = None):
        self.host = _normalise_host(host)

    async def _request(self, method: str, path: str, timeout: Any = 10.0, **kw) -> dict:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.request(method, f"{self.host}{path}", **kw)
        if r.status_code >= 400:
            raise OllamaError(r.status_code, _error_message(r.text, r.status_code))
        return r.json() if r.content else {}

    # ---- information ----

    async def version(self) -> str:
        return (await self._request("GET", "/api/version", timeout=3.0)).get("version", "")

    async def list_models(self) -> list[dict]:
        return (await self._request("GET", "/api/tags")).get("models", [])

    async def running_models(self) -> list[dict]:
        """Models currently loaded in memory (GET /api/ps)."""
        return (await self._request("GET", "/api/ps")).get("models", [])

    async def show(self, name: str) -> dict:
        """Model details, including `capabilities` (tools, thinking, vision, ...)."""
        return await self._request("POST", "/api/show", json={"model": name})

    # ---- memory ----

    async def unload(self, name: str) -> None:
        """Drop a model from memory now (keep_alive=0)."""
        await self._request("POST", "/api/generate", timeout=30.0,
                            json={"model": name, "keep_alive": 0, "stream": False})

    async def load(self, name: str, num_ctx: int | None = None) -> None:
        """Load a model without generating anything (empty-prompt generate).

        Pass the num_ctx the next request will use: a different context
        length makes Ollama reload the model a second time.
        """
        payload: dict = {"model": name, "stream": False}
        if num_ctx:
            payload["options"] = {"num_ctx": num_ctx}
        await self._request("POST", "/api/generate", timeout=httpx.Timeout(10.0, read=300.0), json=payload)

    # ---- model files ----

    async def delete_model(self, name: str) -> None:
        await self._request("DELETE", "/api/delete", timeout=30.0, json={"model": name})

    def pull_stream(self, name: str) -> AsyncIterator[dict]:
        return self._stream("/api/pull", {"model": name, "stream": True})

    # ---- generation ----

    def chat_stream(
        self,
        model: str,
        messages: list[dict],
        options: dict | None = None,
        think: bool = False,
        tools: list[dict] | None = None,
        format: dict | str | None = None,  # noqa: A002 - Ollama's field name
    ) -> AsyncIterator[dict]:
        """Stream raw Ollama /api/chat chunks.

        A failed request yields a single {"error": ...} chunk instead of raising,
        so callers can handle errors in the same loop as normal chunks.
        """
        payload: dict = {"model": model, "messages": messages, "options": options or {},
                         "think": think, "stream": True}
        if tools:
            payload["tools"] = tools
        if format is not None:
            payload["format"] = format
        return self._stream("/api/chat", payload)

    async def _stream(self, path: str, payload: dict) -> AsyncIterator[dict]:
        async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as c:
            async with c.stream("POST", f"{self.host}{path}", json=payload) as r:
                if r.status_code >= 400:
                    body = (await r.aread()).decode(errors="replace")
                    yield {"error": _error_message(body, r.status_code)}
                    return
                async for line in r.aiter_lines():
                    if line.strip():
                        yield json.loads(line)
