"""Keep exactly one model in memory.

On a small machine two loaded models compete for the same few GB of GPU
memory, so every switch (and every generation) first unloads any other
model. A lock serialises switches; if several are requested quickly,
requests still waiting on the lock are skipped and only the latest
one is loaded. A model already loaded at another context length is
unloaded and loaded again at the wanted one.
"""
from __future__ import annotations

import asyncio
import time

from ..llm.ollama import OllamaBackend


class ModelManager:
    def __init__(self, backend: OllamaBackend):
        self.backend = backend
        self.lock = asyncio.Lock()
        self._latest_requested: str | None = None

    async def unload_others(self, keep: str | None) -> list[str]:
        """Unload every loaded model except `keep`. Caller should hold `self.lock`."""
        others = [m["name"] for m in await self.backend.running_models() if m["name"] != keep]
        for name in others:
            await self.backend.unload(name)
        await self._wait_unloaded(others)
        return others

    async def _wait_unloaded(self, names: list[str]) -> None:
        """Ollama unloads asynchronously; wait (up to ~10 s) until memory is freed."""
        for _ in range(100):
            if not names:
                return
            still = {m["name"] for m in await self.backend.running_models()}
            if not still & set(names):
                return
            await asyncio.sleep(0.1)

    async def ensure_only(self, model: str) -> list[str]:
        """Before generating with `model`, make sure nothing else is loaded."""
        async with self.lock:
            return await self.unload_others(model)

    async def activate(self, name: str, num_ctx: int | None = None) -> dict:
        """Unload the others, then load `name` now so the first request is instant."""
        self._latest_requested = name
        async with self.lock:
            if self._latest_requested != name:
                return {"ok": True, "skipped": True}  # superseded by a newer request
            unloaded = await self.unload_others(name)
            stale = await self._stale_context(name, num_ctx)
            if stale:
                await self.backend.unload(name)
                await self._wait_unloaded([name])
            start = time.monotonic()
            await self.backend.load(name, num_ctx)
            result = {"ok": True, "model": name, "unloaded": unloaded,
                      "load_seconds": round(time.monotonic() - start, 1)}
            if stale:
                result["reloaded_from_ctx"] = stale
            return result

    async def _stale_context(self, name: str, num_ctx: int | None) -> int | None:
        """The context `name` is loaded at, if that isn't `num_ctx`.

        Ollama's MLX runner doesn't reload a model asked for at another
        num_ctx: it keeps the context of whoever loaded it (another app may
        have it at 262K), and /api/ps shows that context.
        """
        if not num_ctx:
            return None
        for m in await self.backend.running_models():
            ctx = m.get("context_length")
            if m["name"] == name and ctx and ctx != num_ctx:
                return ctx
        return None
