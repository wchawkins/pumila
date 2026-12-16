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

    async def unload_others(self, keep: str, num_ctx: int | None = None) -> tuple[list[str], int | None]:
        """Unload every loaded model except `keep`. Caller should hold `self.lock`.

        With `num_ctx`, `keep` is unloaded too if it's loaded at another
        context. Returns the others' names, and that other context or None.
        """
        running = await self.backend.running_models()
        others = [m["name"] for m in running if m["name"] != keep]
        stale = _stale_context(running, keep, num_ctx)
        targets = others + [keep] if stale else others
        for name in targets:
            await self.backend.unload(name)
        await self._wait_unloaded(targets)
        return others, stale

    async def _wait_unloaded(self, names: list[str]) -> None:
        """Ollama unloads asynchronously; wait (up to ~10 s) until memory is freed."""
        for _ in range(100):
            if not names:
                return
            still = {m["name"] for m in await self.backend.running_models()}
            if not still & set(names):
                return
            await asyncio.sleep(0.1)

    async def ensure_only(self, model: str, num_ctx: int | None = None) -> list[str]:
        """Before generating with `model`, make sure nothing else is loaded,
        and that `model` isn't loaded at a context other than `num_ctx`."""
        async with self.lock:
            unloaded, stale = await self.unload_others(model, num_ctx)
            if stale:
                await self.backend.load(model, num_ctx)
            return unloaded

    async def activate(self, name: str, num_ctx: int | None = None) -> dict:
        """Unload the others, then load `name` now so the first request is instant."""
        self._latest_requested = name
        async with self.lock:
            if self._latest_requested != name:
                return {"ok": True, "skipped": True}  # superseded by a newer request
            unloaded, stale = await self.unload_others(name, num_ctx)
            start = time.monotonic()
            await self.backend.load(name, num_ctx)
            result = {"ok": True, "model": name, "unloaded": unloaded,
                      "load_seconds": round(time.monotonic() - start, 1)}
            if stale:
                result["reloaded_from_ctx"] = stale
            return result


    async def unload_all(self) -> list[str]:
        """Free the memory: unload every loaded model and wait until Ollama has. Returns their names.
        A later request loads its model again (`ensure_only`), so this is always safe."""
        self._latest_requested = None             # an activate still waiting on the lock is moot now
        async with self.lock:
            names = [m["name"] for m in await self.backend.running_models()]
            for name in names:
                await self.backend.unload(name)
            await self._wait_unloaded(names)
            return names


def _stale_context(running: list[dict], name: str | None, num_ctx: int | None) -> int | None:
    """The context `name` is loaded at, if that isn't `num_ctx`.

    Ollama's MLX runner doesn't reload a model asked for at another num_ctx:
    it keeps the context of whoever loaded it (another app may have it at
    262K, and reload it whenever ours expires). /api/ps shows that context.
    """
    if not num_ctx:
        return None
    for m in running:
        ctx = m.get("context_length")
        if m["name"] == name and ctx and ctx != num_ctx:
            return ctx
    return None
