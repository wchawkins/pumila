"""Habits in a JSON file: {"habits": {"name": ["2024-05-01", ...]}}."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path


def data_file() -> Path:
    return Path(os.environ.get("HABITS_FILE") or "~/.habits.json").expanduser()


def load() -> dict[str, list[str]]:
    path = data_file()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("habits", {})


def save(habits: dict[str, list[str]]) -> None:
    path = data_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"habits": habits}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def streak(days: list[str], today: dt.date) -> int:
    done = {dt.date.fromisoformat(d) for d in days}
    day = today if today in done else today - dt.timedelta(days=1)
    count = 0
    while day in done:
        count += 1
        day -= dt.timedelta(days=1)
    return count
