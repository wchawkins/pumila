"""Keep exactly one model in memory.

On a small machine two loaded models compete for the same few GB of GPU
memory, so every switch (and every generation) first unloads any other
model. A lock serialises switches; if several are requested quickly,
requests still waiting on the lock are skipped and only the latest
one is loaded.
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
        # Ollama unloads asynchronously; wait (up to ~10 s) until memory is freed.
        for _ in range(100):
            if not others:
                break
            still = {m["name"] for m in await self.backend.running_models()}
            if not still & set(others):
                break
            await asyncio.sleep(0.1)
        return others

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
            start = time.monotonic()
            await self.backend.load(name, num_ctx)
            return {"ok": True, "model": name, "unloaded": unloaded,
                    "load_seconds": round(time.monotonic() - start, 1)}
