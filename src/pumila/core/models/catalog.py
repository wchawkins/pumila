"""The models pumila suggests, in one place: `pumila setup` and the web UI both read this.

Sizes are the download sizes on ollama.com/library (checked December 2026; recheck at each release). Where a tag
shows a range, the larger one: a Mac gets the MLX build, which is the larger, and setup checks disk space with it.
The sizes of qwen4:35b-a3b-nvfp4 and muse-glimmer-1.5:30b-nvfp4 are the sums of their layers in Ollama's registry.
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
    SuggestedModel("qwen3.5:9b", 7.6, 16, "best all-rounder", tested=True, default=True),
    SuggestedModel("gemma4:12b-it-qat", 7.2, 16, "less accurate and slower than qwen3.5:9b in our tests", tested=True),
    SuggestedModel("qwen3.5:4b", 4.0, 8, "lightweight, for 8 GB machines"),
    SuggestedModel("muse-glimmer-1.5:30b-nvfp4", 19.3, 64,
                   "for 64 GB Macs: the most accurate in our tests; use Ollama 0.40.26 or later; always thinks",
                   tested=True),
    SuggestedModel("qwen4:35b-a3b-nvfp4", 35.9, 64, "for 64 GB Macs: faster than muse-glimmer-1.5, less accurate",
                   tested=True),
)


def fits(model: SuggestedModel, ram_gb: float | None) -> bool:
    """Whether a machine with this much memory can run it (None: unknown, assume 16 GB). Machines report a
    little less than their label, hence the 1 GB of slack."""
    return (16 if ram_gb is None else ram_gb) >= model.min_ram_gb - 1


def suggested_for(ram_gb: float | None) -> list[SuggestedModel]:
    """The suggestions for this machine: all of them when its memory isn't known (Linux, Windows)."""
    return [m for m in SUGGESTED if ram_gb is None or fits(m, ram_gb)]


@dataclass(frozen=True)
class MachineTier:
    """The settings for a Mac with this much memory. Only a `tested` tier (measured on the eval ladder)
    has its context applied by itself (config.load_config); `pumila setup` offers an untested one's with a
    yes, and offers a tier's model (it may not be installed yet) the same way."""
    min_ram_gb: float       # total memory as the machine reports it ("16 GB" machines may report a little less)
    label: str
    model: str
    num_ctx: int
    tested: bool
    note: str
    largest_ctx: int = 0    # the largest context measured to work on such a Mac (0: num_ctx)


TIERS: tuple[MachineTier, ...] = (
    MachineTier(0, "8 GB", "qwen3.5:4b", 8192, False, "a smaller model and context leave room for the system"),
    MachineTier(15, "16 GB", "qwen3.5:9b", 16384, True,
                "measured on a 16 GB Mac; a 32K context ran it out of GPU memory"),
    MachineTier(23, "24–48 GB", "qwen3.5:9b", 32768, False, "a 32K context means fewer trims of earlier steps"),
    MachineTier(63, "64 GB or more", "muse-glimmer-1.5:30b-nvfp4", 65536, True,
                "measured on a 64 GB Mac: muse-glimmer-1.5 passed all 48 requests of the long sessions at 64K "
                "(qwen4: 21 to 35), and in qwen4's sessions 64K was as accurate as 32K and 128K and about "
                "twice as fast as 32K", largest_ctx=131072),
)


def tier_for(ram_gb: float | None) -> MachineTier:
    """The tier for this much memory (None: unknown, assume 16 GB)."""
    if ram_gb is None:
        return next(t for t in TIERS if t.tested)
    return [t for t in TIERS if ram_gb >= t.min_ram_gb][-1]


def recommended(ram_gb: float | None) -> SuggestedModel:
    """The model to install first on a machine with this much memory (None: unknown, assume 16 GB)."""
    name = tier_for(ram_gb).model
    return next(m for m in SUGGESTED if m.name == name)


def optional_extras(ram_gb: float | None) -> list[SuggestedModel]:
    """Tested models worth offering after the first one."""
    first = recommended(ram_gb)
    return [m for m in SUGGESTED if m.tested and m is not first and fits(m, ram_gb)]
