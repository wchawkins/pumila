"""System prompts, stored as Markdown files so they can be tuned (and measured with evals)."""
from __future__ import annotations

import platform
import time
from importlib import resources
from pathlib import Path
from string import Template

PROJECT_INSTRUCTION_FILES = ("SMOLCODER.md", "AGENTS.md")
PROJECT_INSTRUCTIONS_MAX_CHARS = 4000

MODE_RULES = {
    "read-only": ("\n# Mode: read-only\nYou can read and search, but you cannot edit files or run commands. "
                  "Answer questions or produce a step-by-step plan the user can approve.\n"),
}


def load(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


def family_of(model: str, details_family: str | None = None) -> str:
    """'qwen3.5:9b' -> 'qwen'; uses Ollama's details.family when available."""
    base = (details_family or model.split(":")[0]).lower()
    for fam in ("qwen", "gemma", "llama", "mistral", "deepseek", "phi", "granite", "mimo"):
        if base.startswith(fam):
            return fam
    return base


def _family_rules(family: str) -> str:
    try:
        text = load(f"family/{family}.md").strip()
    except FileNotFoundError:
        return ""
    return f"\n# Notes for this model\n{text}\n" if text else ""


def project_instructions(root: Path) -> tuple[str, str] | None:
    """Return (filename, text) from SMOLCODER.md or AGENTS.md in the workspace root, if present."""
    from ..tools.sandbox import SandboxError, Workspace
    ws = Workspace(root)
    for name in PROJECT_INSTRUCTION_FILES:
        try:                     # a cloned repo is untrusted: a symlink mustn't pull in a file from elsewhere
            p = ws.resolve(name)
        except SandboxError:
            continue
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace").strip()
            if len(text) > PROJECT_INSTRUCTIONS_MAX_CHARS:
                text = text[:PROJECT_INSTRUCTIONS_MAX_CHARS] + "\n[truncated]"
            return name, text
    return None


def render_system_prompt(*, root: Path, model: str, mode: str, test_command: str | None = None,
                         details_family: str | None = None) -> str:
    project = project_instructions(root)
    project_rules = ""
    if project:
        name, text = project
        project_rules = (f"\n# Project instructions (from {name})\n"
                         "Follow these unless they conflict with the rules above.\n" + text + "\n")
    from ..tools.procs import WINDOWS, shell
    os_name = {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}.get(platform.system(), platform.system())
    return Template(load("agent.md")).safe_substitute(
        workspace=root.as_posix() if WINDOWS else str(root),     # models copy it into commands: no backslashes
        os=os_name + shell().prompt_note(),
        date=time.strftime("%Y-%m-%d"),
        test_hint=f" (this project: `{test_command}`)" if test_command else "",
        mode_rules=MODE_RULES.get(mode, ""),
        family_rules=_family_rules(family_of(model, details_family)),
        project_rules=project_rules,
    ).strip() + "\n"
