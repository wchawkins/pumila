"""The context window's size: /context <size> (CLI, web, ACP), and stepping down when the model runs out of
GPU memory.

Ollama's MLX runner doesn't reserve the context's memory at load: qwen3.5:9b loads at 128K in 9.6 GB, and
the runner's reported size and footprint then grow with its cache (to 79 GB on a 64 GB Mac), so neither
tells what a context needs. A size is checked against what was measured on Macs with this much memory
(`catalog.TIERS`), as a warning; the real guard is the step-down when the runner does run out (seen on a
16 GB Mac at 32K: "mlx runner failed: panic: mlx: [METAL] Command buffer execution failed: Insufficient
Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)").
"""
from __future__ import annotations

import re

from .config import MAX_NUM_CTX, MIN_NUM_CTX

__all__ = ["MAX_NUM_CTX", "MIN_NUM_CTX"]   # the range a size may take, kept in config

# The runner's out-of-memory failures: MLX's Metal error, and Ollama's own wording for a runner that died.
OUT_OF_MEMORY = re.compile(r"Insufficient Memory|OutOfMemory|out of memory|resource limitations", re.IGNORECASE)
STEP_FLOOR = 8192          # a step-down never goes below this: less is too little room to work in
MAX_STEP_DOWNS = 2         # per task; then the run ends with an error rather than shrinking forever

SIZES = ("8k", "16k", "32k", "64k", "128k", "256k")   # suggested by completion and the editor's menu

_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(k)?", re.IGNORECASE)


def parse_size(text: str) -> int | None:
    """Tokens from "32k", "32K", "32768" or "1.5k"; None if it isn't a size."""
    m = _SIZE.fullmatch(text.strip().replace(",", "").replace("_", ""))
    if not m:
        return None
    value = float(m.group(1)) * (1024 if m.group(2) else 1)
    return int(value) if value == int(value) else None


def label(n: int) -> str:
    """32768 -> "32K"; a size that isn't a whole number of K is shown in full."""
    return f"{n // 1024}K" if n % 1024 == 0 else f"{n:,}"


def step_down(n: int) -> int | None:
    """The size to carry on at after running out of memory at `n`, or None when there's nowhere lower."""
    new = max(STEP_FLOOR, n // 2 // 1024 * 1024)
    return new if new < n else None


def memory_warning(n: int, ram_gb: float | None) -> str:
    """A caution when `n` is above the size measured on Macs with this much memory; "" otherwise."""
    if ram_gb is None:
        return ""
    from .models.catalog import tier_for

    tier = tier_for(ram_gb)
    largest = tier.largest_ctx or tier.num_ctx
    if n <= largest:
        return ""
    if tier.tested:
        known = f"{label(largest)} is the largest size measured to work on a Mac with {tier.label}"
    else:
        known = f"sizes above {label(largest)} haven't been measured on a Mac with {ram_gb:.0f} GB"
    return f"Note: {known}. If the model runs out of GPU memory, pumila steps back down and carries on."
