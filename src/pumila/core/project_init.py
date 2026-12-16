"""`/init`: draft an AGENTS.md for a project.

The facts (languages, commands, layout) come from scanning files, so they're
right; the model only writes a short overview. A small model asked to describe
a whole project tends to pad it with generic advice, and this file is sent with
every request, so it must stay short.
"""
from __future__ import annotations

import json
import os
import subprocess
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .prompts import load as load_prompt
from .tools.builtin import drop_venvs
from .tools.gitsafe import base_git_args
from .tools.sandbox import SandboxError, Workspace

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", ".tox", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "dist", "build", "target", ".idea", ".vscode", ".pumila", ".smolcoder"}
LANGUAGES = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
             ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".rb": "Ruby", ".php": "PHP",
             ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".cs": "C#", ".swift": "Swift",
             ".sh": "Shell", ".scala": "Scala", ".ex": "Elixir", ".exs": "Elixir", ".dart": "Dart"}
MAX_FILES = 5000


@dataclass
class ProjectFacts:
    name: str = ""
    description: str = ""
    languages: list[str] = field(default_factory=list)
    commands: list[tuple[str, str]] = field(default_factory=list)    # (what, command)
    layout: list[tuple[str, int]] = field(default_factory=list)      # (top-level folder, files in it)
    readme: str = ""


def _git_files(root: Path) -> list[Path] | None:
    """Tracked and untracked-but-not-ignored files, so .gitignore is respected. None outside git."""
    if not (root / ".git").exists():
        return None
    try:
        res = subprocess.run(["git", *base_git_args(), "ls-files", "-z", "--cached", "--others",  # noqa: S603,S607
                              "--exclude-standard"], cwd=root, capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    names = [n for n in res.stdout.decode(errors="replace").split("\0") if n]
    files = drop_venvs([root / n for n in names if not any(part in SKIP_DIRS for part in Path(n).parts)], root)
    return files[:MAX_FILES]


def _files(root: Path) -> list[Path]:
    tracked = _git_files(root)
    if tracked is not None:
        return tracked
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                             and not d.endswith(".nosync") and not d.endswith(".egg-info")
                             and not os.path.isfile(os.path.join(dirpath, d, "pyvenv.cfg")))   # a venv
        for f in filenames:
            out.append(Path(dirpath) / f)
            if len(out) >= MAX_FILES:
                return out
    return out


def _read(ws: Workspace, name: str, limit: int = 200_000) -> str:
    """A project file's text, through the workspace gate: a symlink out of the project, or to a secrets
    file, reads as empty. The README's text goes to the model."""
    try:
        path = ws.resolve(name)
        if path.is_file() and path.stat().st_size <= limit:
            return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, SandboxError):
        pass
    return ""


def scan(root: Path) -> ProjectFacts:
    ws = Workspace(root)
    root = ws.root
    facts = ProjectFacts(name=root.name)
    files = _files(root)
    counts = Counter(LANGUAGES[f.suffix] for f in files if f.suffix in LANGUAGES)
    facts.languages = [lang for lang, _ in counts.most_common(3)]
    top = Counter(f.relative_to(root).parts[0] for f in files if len(f.relative_to(root).parts) > 1)
    facts.layout = sorted(top.items(), key=lambda x: -x[1])[:8]
    names = {f.name for f in files if f.parent == root}
    cmds: list[tuple[str, str]] = []

    pyproject = _read(ws, "pyproject.toml")
    if pyproject:
        try:
            data = tomllib.loads(pyproject)
        except tomllib.TOMLDecodeError:
            data = {}
        project = data.get("project") or {}
        facts.name = project.get("name") or facts.name
        facts.description = project.get("description") or ""
        if "pytest" in pyproject:
            cmds.append(("Run the tests", "python -m pytest"))
        if "ruff" in pyproject:
            cmds.append(("Lint", "ruff check ."))
    elif any(f.suffix == ".py" for f in files) and (root / "tests").is_dir():
        cmds.append(("Run the tests", "python -m unittest discover -s tests"))

    package = _read(ws, "package.json")
    if package:
        try:
            data = json.loads(package)
        except ValueError:
            data = {}
        facts.name = data.get("name") or facts.name
        facts.description = facts.description or data.get("description") or ""
        runner = "pnpm" if "pnpm-lock.yaml" in names else "yarn" if "yarn.lock" in names else "npm"
        scripts = data.get("scripts") or {}
        if scripts.get("test") and "no test specified" not in scripts["test"]:
            cmds.append(("Run the tests", f"{runner} test"))
        for script, what in (("lint", "Lint"), ("build", "Build")):
            if script in scripts:
                cmds.append((what, f"{runner} run {script}"))
    if "Cargo.toml" in names:
        cmds += [("Run the tests", "cargo test"), ("Lint", "cargo clippy")]
    if "go.mod" in names:
        cmds += [("Run the tests", "go test ./..."), ("Lint", "go vet ./...")]
    makefile = _read(ws, "Makefile")
    for target, what in (("test", "Run the tests"), ("lint", "Lint")):
        if f"\n{target}:" in f"\n{makefile}" and not any(w == what for w, _ in cmds):
            cmds.append((what, f"make {target}"))
    facts.commands = cmds

    for readme in ("README.md", "README.rst", "README.txt", "README"):
        if readme in names:
            facts.readme = _read(ws, readme)[:1500]
            break
    return facts


def overview_request(facts: ProjectFacts) -> list[dict]:
    """The chat messages that ask the model for the overview."""
    lines = [f"Name: {facts.name}"]
    if facts.description:
        lines.append(f"Description: {facts.description}")
    if facts.languages:
        lines.append("Languages: " + ", ".join(facts.languages))
    if facts.layout:
        lines.append("Top-level folders (files): " + ", ".join(f"{d}/ ({n})" for d, n in facts.layout))
    if facts.readme:
        lines.append("README (start):\n" + facts.readme)
    return [{"role": "system", "content": load_prompt("init.md")},
            {"role": "user", "content": "\n".join(lines)}]


def render_agents_md(facts: ProjectFacts, overview: str) -> str:
    """Only facts for the agent: the file is sent with every request, so no placeholders or hints for the
    user (those are printed by the CLI instead)."""
    out = ["# AGENTS.md", ""]
    if overview.strip():
        out += [overview.strip(), ""]
    if facts.commands:
        out += ["## Commands"] + [f"- {what}: `{cmd}`" for what, cmd in facts.commands] + [""]
    if facts.layout:
        out += ["## Layout"] + [f"- `{d}/`" for d, _ in facts.layout] + [""]
    return "\n".join(out)
