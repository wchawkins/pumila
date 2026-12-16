"""The models smolcoder suggests, in one place: `smolcoder setup` and the web UI both read this.

Sizes are the download sizes on ollama.com/library (checked December 2026; recheck at each release).
"tested" means measured on the eval ladder (evals/ISSUES.md); the others are reasonable picks that
haven't been.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class SuggestedModel:
    name: str
    size_gb: float          # download size
    min_ram_gb: int         # total memory it needs to run alongside the OS and an editor
    note: str
    tested: bool = False
    default: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


SUGGESTED: tuple[SuggestedModel, ...] = (
    SuggestedModel("qwen3.5:9b", 6.6, 16, "best all-rounder", tested=True, default=True),
    SuggestedModel("gemma4:e4b", 6.6, 16, "fast"),
    SuggestedModel("gemma4:12b-it-qat", 7.2, 16, "higher quality, about half the speed", tested=True),
    SuggestedModel("qwen3.5:4b", 3.3, 8, "lightweight, for 8 GB machines"),
)


def recommended(ram_gb: float | None) -> SuggestedModel:
    """The model to install first on a machine with this much memory (None: unknown, assume 16 GB)."""
    if ram_gb is not None and ram_gb < 15:      # "16 GB" machines report a little under 16
        return next(m for m in SUGGESTED if m.name == "qwen3.5:4b")
    return next(m for m in SUGGESTED if m.default)


def optional_extras(ram_gb: float | None) -> list[SuggestedModel]:
    """Tested models worth offering after the first one."""
    first = recommended(ram_gb)
    fits = ram_gb is None or ram_gb >= 15
    return [m for m in SUGGESTED if m.tested and m is not first and fits]
