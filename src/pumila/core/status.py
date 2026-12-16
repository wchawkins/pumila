"""/status: what this session is running with, and where each setting came from (CLI and ACP render it)."""
from __future__ import annotations

from typing import Any

import httpx

from .. import __version__
from .config import project_config_path, user_config_path
from .llm import OllamaError
from .prompts import project_instructions

UPDATE_COMMAND = "uv tool upgrade pumila-ai (or pipx upgrade pumila-ai)"
_SOURCE_NAMES = {"user config": "your config", "project config": "project config", "command line": "command line"}


def _source(agent: Any, key: str, now: Any) -> str:
    start = agent.start_config
    if getattr(start, key) != now:
        return "changed this session"
    source = start.sources.get(key, "")
    return source if source.startswith("this Mac") else _SOURCE_NAMES.get(source, "default")


async def status_rows(agent: Any) -> list[tuple[str, str]]:
    """(label, text) rows. Reads the live state: /mode, /model and /think change it after startup."""
    cfg, backend = agent.config, agent.backend
    root = agent.workspace.root
    rows = [("Version", f"pumila {__version__}; update with {UPDATE_COMMAND}"),
            ("Folder", f"{root} ({'a git repo' if agent.checkpoints.is_git else 'not a git repo'})")]

    try:
        ollama: str | None = f"{backend.host}, Ollama {await backend.version()}"
        running = await backend.running_models()
    except (OllamaError, httpx.HTTPError) as e:
        ollama, running = f"{backend.host}: not reachable ({e or type(e).__name__})", []
    loaded = next((m for m in running if m.get("name") == agent.model), None)
    memory = (f"in memory at {loaded['context_length']:,} tokens" if loaded and loaded.get("context_length")
              else "in memory" if loaded else "not in memory yet")
    if agent.auto:
        model = f"auto: the router picks per task (now {agent.model}, {memory})"
    else:
        model = f"{agent.model}, {memory}"
    rows.append(("Model", f"{model} [{_source(agent, 'model', 'auto' if agent.auto else agent.model)}]"))
    rows.append(("Mode", f"{agent.mode} [{_source(agent, 'mode', agent.mode)}]"))
    rows.append(("Thinking", f"{'on' if cfg.think else 'off'} [{_source(agent, 'think', cfg.think)}]"))
    used, budget = agent.context_fill()
    rows.append(("Context", f"{cfg.num_ctx:,} tokens [{_source(agent, 'num_ctx', cfg.num_ctx)}]; "
                            f"~{used:,} of {budget:,} used before trimming starts"))
    rows.append(("Ollama", ollama))

    user = user_config_path()
    files = [f"yours: {user} ({'read' if user.is_file() else 'none'})"]
    project = project_config_path(root)
    if project.is_file():
        files.append(f"this project's: {project.relative_to(root).as_posix()} (read)")
    rows.append(("Config", "; ".join(files)))
    found = project_instructions(root)
    rows.append(("Instructions", f"{found[0]}, sent with every request" if found
                 else "none (no AGENTS.md or SMOLCODER.md in this folder)"))
    running_jobs = sum(j.running for j in agent.workspace.jobs.values())
    if running_jobs:
        rows.append(("Background", f"{running_jobs} job{'s' if running_jobs > 1 else ''} running (see /jobs)"))
    rows += [("Note", n) for n in cfg.notes]
    return rows
