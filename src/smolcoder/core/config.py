"""Configuration: built-in defaults < user config < project config < command-line flags.

User config:    ~/.config/smolcoder/config.toml (macOS: ~/Library/Application Support/smolcoder/config.toml)
Project config: <workspace>/.smolcoder/config.toml

A project config comes from the repository, which may not be trustworthy, so
it may only set the keys in PROJECT_KEYS. It can never change the permission
mode or other safety settings.
"""
from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir

PROJECT_KEYS = {"test_command", "num_ctx", "temperature", "think", "model"}
DEFAULT_MODEL = "qwen3.5:9b"


@dataclass(frozen=True)
class Config:
    model: str = DEFAULT_MODEL          # or "auto" to let the router choose per task
    mode: str = "ask"
    num_ctx: int = 16384
    temperature: float = 0.2
    seed: int | None = None             # fixed sampling seed, for reproducible runs (evals)
    think: bool = False
    max_steps: int = 30
    command_timeout: float = 120.0
    test_command: str | None = None
    allow_secrets: bool = False
    ollama_host: str | None = None
    # [router] table: roles = {category = [models, best first]}, switch_margin, model (optional classifier)
    router: dict[str, Any] = field(default_factory=dict, compare=False)
    notes: list[str] = field(default_factory=list, compare=False)   # where settings came from / what was ignored


def user_config_path() -> Path:
    override = os.environ.get("SMOLCODER_CONFIG")
    return Path(override) if override else Path(user_config_dir("smolcoder", appauthor=False)) / "config.toml"


def set_user_setting(key: str, value: str) -> Path:
    """Set a top-level string setting in the user config, keeping the rest of the file as it is.

    Replaces the key's line if it's set at the top level, else adds it at the top: TOML keys after a
    [table] header belong to that table.
    """
    path = user_config_path()
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    new = f"{key} = {json.dumps(value)}"
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    top_level = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
    existing = next((i for i in range(top_level) if pattern.match(lines[i])), None)
    if existing is None:
        lines.insert(0, new)
    else:
        lines[existing] = new
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def _coerce(cfg: Config, data: dict[str, Any], source: str, allowed: set[str] | None) -> Config:
    known = {f.name: f for f in fields(Config) if f.name != "notes"}
    updates: dict[str, Any] = {}
    notes = list(cfg.notes)
    for key, value in data.items():
        if key not in known:
            notes.append(f"{source}: unknown setting '{key}' ignored")
            continue
        if allowed is not None and key not in allowed:
            notes.append(f"{source}: '{key}' can't be set by a project config; ignored")
            continue
        updates[key] = value
    return replace(cfg, notes=notes, **updates)


def load_config(workspace: Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    cfg = Config()
    cfg = _coerce(cfg, _read_toml(user_config_path()), "user config", None)
    if workspace is not None:
        cfg = _coerce(cfg, _read_toml(workspace / ".smolcoder" / "config.toml"), "project config", PROJECT_KEYS)
    if overrides:
        cfg = _coerce(cfg, {k: v for k, v in overrides.items() if v is not None}, "command line", None)
    return cfg
