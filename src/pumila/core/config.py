"""Configuration: built-in defaults < this Mac < user config < project config < command-line flags.

"This Mac": on Apple Silicon, the settings for its memory (models/catalog.py: TIERS), but only for a
tier measured on the eval ladder. `Config()` itself never depends on the machine (evals build it directly).

User config:    ~/.config/pumila/config.toml (macOS: ~/Library/Application Support/pumila/config.toml)
Project config: <workspace>/.pumila/config.toml

Before 0.4.0 pumila was called smolcoder. What users already have under that name is still read,
when the new name isn't there: the SMOLCODER_* variables, the smolcoder config and data folders, and a
project's .smolcoder/config.toml.

A project config comes from the repository, which may not be trustworthy, so
it may only set the keys in PROJECT_KEYS. It can never change the permission
mode or other safety settings, raise the context above the user's (memory is the
user's call: 32K ran a 16 GB Mac out of GPU memory), or pick an Ollama cloud model
(that would send the code off this computer). It must be a file inside the project.
Settings of the wrong type or out of range are ignored with a note, from any source.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir

OLD_NAME = "smolcoder"           # the name before 0.4.0


def env(name: str) -> str | None:
    """PUMILA_<name>, or SMOLCODER_<name> as set before the rename."""
    return os.environ.get(f"PUMILA_{name}") or os.environ.get(f"{OLD_NAME.upper()}_{name}") or None


def app_dir(base: Any) -> Path:
    """A per-user folder from platformdirs (`base` is user_config_dir or user_data_dir): pumila's, or
    smolcoder's while that one exists and pumila's doesn't. It isn't moved: an editor may still be
    running the old smolcoder, and both would then write to different folders."""
    new, old = Path(base("pumila", appauthor=False)), Path(base(OLD_NAME, appauthor=False))
    return old if old.is_dir() and not new.exists() else new


def project_config_path(workspace: Path) -> Path:
    """<workspace>/.pumila/config.toml, or .smolcoder/config.toml in a project that has only that.
    Only one is ever read: two would be two places for a cloned repo to set things."""
    new = workspace / ".pumila"
    old = workspace / f".{OLD_NAME}"
    return (old if not os.path.lexists(new) and os.path.lexists(old) else new) / "config.toml"


PROJECT_KEYS = {"test_command", "num_ctx", "temperature", "think", "model"}
DEFAULT_MODEL = "qwen3.5:9b"
MIN_NUM_CTX = 2048
MAX_NUM_CTX = 1_048_576
# Each setting's type, and the values it may take (None: any of that type).
_NUM = (int, float)
CHECKS: dict[str, tuple[type | tuple[type, ...], Any]] = {
    "model": (str, lambda v: bool(v.strip())),
    "mode": (str, None),                       # checked against the modes where it's used
    "num_ctx": (int, lambda v: MIN_NUM_CTX <= v <= MAX_NUM_CTX),
    "temperature": (_NUM, lambda v: 0 <= v <= 2),
    "seed": (int, None),
    "think": (bool, None),
    "max_steps": (int, lambda v: 1 <= v <= 1000),
    "command_timeout": (_NUM, lambda v: 0 < v <= 86_400),
    "test_command": (str, None),
    "allow_secrets": (bool, None),
    "browser": (bool, None),
    "read_web": (bool, None),
    "ollama_host": (str, None),
    "router": (dict, None),
}
_CLOUD_MODEL = re.compile(r"[:-]cloud$", re.I)     # Ollama's cloud models: gpt-oss:120b-cloud, …:cloud


def is_cloud_model(name: str) -> bool:
    return bool(_CLOUD_MODEL.search(name.strip()))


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
    browser: bool = False               # offer the browser tool (needs the `browser` extra)
    read_web: bool = False              # offer the tool that reads public web pages
    ollama_host: str | None = None
    # [router] table: roles = {category = [models, best first]}, switch_margin, model (optional classifier)
    router: dict[str, Any] = field(default_factory=dict, compare=False)
    notes: list[str] = field(default_factory=list, compare=False)   # where settings came from / what was ignored
    sources: dict[str, str] = field(default_factory=dict, compare=False)   # setting -> the source that set it


def user_config_path() -> Path:
    override = env("CONFIG")
    return Path(override) if override else app_dir(user_config_dir) / "config.toml"


def set_user_setting(key: str, value: str | int) -> Path:
    """Set a top-level string or number setting in the user config, keeping the rest of the file as it is.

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


def _read_toml(path: Path, inside: Path | None = None) -> tuple[dict[str, Any], str | None]:
    """The file's settings, or none and why if it can't be read. With `inside`, only a file whose real
    path is in that folder: a project's config can't be a link to a file elsewhere."""
    if not path.is_file():
        return {}, None
    if inside is not None and not path.resolve().is_relative_to(inside.resolve()):
        return {}, f"{path.name} points outside the project; ignored"
    try:
        with path.open("rb") as f:
            return tomllib.load(f), None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        return {}, f"couldn't read {path} ({e}); ignored"


def _valid(key: str, value: Any) -> bool:
    kind, ok = CHECKS.get(key, (object, None))
    if value is None and key in ("seed", "test_command", "ollama_host"):
        return True
    if isinstance(value, bool) and kind is not bool:          # True is an int to Python, not to us
        return False
    return isinstance(value, kind) and (ok is None or ok(value))


def _coerce(cfg: Config, data: dict[str, Any], source: str, allowed: set[str] | None,
            problem: str | None = None) -> Config:
    known = {f.name: f for f in fields(Config) if f.name not in ("notes", "sources")}
    updates: dict[str, Any] = {}
    notes = list(cfg.notes) + ([f"{source}: {problem}"] if problem else [])
    for key, value in data.items():
        if key not in known:
            notes.append(f"{source}: unknown setting '{key}' ignored")
            continue
        if allowed is not None and key not in allowed:
            notes.append(f"{source}: '{key}' can't be set by a project config; ignored")
            continue
        if not _valid(key, value):
            notes.append(f"{source}: {key} = {value!r} isn't a valid value; ignored")
            continue
        if allowed is not None:                                # a project's limits
            if key == "num_ctx" and value > cfg.num_ctx:
                notes.append(f"{source}: num_ctx {value} is above yours ({cfg.num_ctx}); a project can "
                             "only lower it. Set it in your user config to use more memory.")
                continue
            if key == "model" and is_cloud_model(value):
                notes.append(f"{source}: '{value}' is a cloud model, which would send this project's code "
                             "off this computer; ignored. Choose it yourself to use it.")
                continue
        if key == "temperature":
            value = float(value)
        updates[key] = value
    return replace(cfg, notes=notes, sources={**cfg.sources, **dict.fromkeys(updates, source)}, **updates)


def _for_this_mac(cfg: Config) -> Config:
    """The tested context size for this Mac's memory, where it differs from the built-in default. Not the
    tier's model: it may not be installed, and `pumila setup` offers it (and sets it after a yes)."""
    from . import system
    from .models.catalog import tier_for

    ram = system.unified_memory_gb()
    if ram is None:
        return cfg
    tier = tier_for(ram)
    if not tier.tested:
        return cfg
    data = {"num_ctx": tier.num_ctx} if cfg.num_ctx != tier.num_ctx else {}
    return _coerce(cfg, data, f"this Mac ({ram:.0f} GB)", None) if data else cfg


def load_config(workspace: Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    cfg = _for_this_mac(Config())
    data, problem = _read_toml(user_config_path())
    cfg = _coerce(cfg, data, "user config", None, problem)
    if workspace is not None:
        data, problem = _read_toml(project_config_path(workspace), inside=workspace)
        cfg = _coerce(cfg, data, "project config", PROJECT_KEYS, problem)
    if overrides:
        cfg = _coerce(cfg, {k: v for k, v in overrides.items() if v is not None}, "command line", None)
    if cfg.browser and importlib.util.find_spec("playwright") is None:
        cfg = replace(cfg, browser=False, notes=[*cfg.notes, "browser = true, but Playwright isn't installed, so the "
                      "browser tool is off. Install pumila with it: uv tool install 'pumila-ai[browser]'"])
    return cfg
