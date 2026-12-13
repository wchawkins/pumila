"""Settings from the environment."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    data_file: Path
    currency: str = "$"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    return Settings(Path(env.get("LEDGER_FILE") or "ledger.json"), env.get("LEDGER_CURRENCY") or "$")
