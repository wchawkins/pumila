"""Evals: run the agent on a suite of small tasks and score each one with a check script.

A task is a folder:

    evals/tasks/<id>/
      task.md      the prompt, sent to the agent as written
      meta.toml    category = one of the router's categories; tier = 1-5 (difficulty);
                   optional timeout (s), max_steps, and base = a shared project in evals/projects/
      check.sh     exit code 0 means pass; runs in the agent's copy of repo/
      repo/        the starting files (no .git: the runner makes a fresh repo), copied over
                   the base project if there is one
      hidden/      optional files the agent never sees (e.g. hidden tests)
      solution/    a reference solution: files that replace repo/ files, and ANSWER.md
                   for questions. tests/test_eval_tasks.py checks that every check.sh fails
                   on the untouched repo and passes with the solution.

A task may start from a real project instead of repo/ (the real-work suite, evals/realwork):
meta.toml's [source] names a git url, the commit to start from and the commit that fixed it.
`pumila eval --fetch` exports the starting tree and the fix's files into a cache, with a venv
for the project's dependencies, once; runs then work offline and never see the fix's history.

check.sh also gets, for such a task:
    SOLUTION_DIR the fix's version of every file it changed (its tests among them)
    PYTHON       the project venv's Python instead, with the working copy on PYTHONPATH

A task may be a session: several requests sent one after another to the same agent, as a
person would over a morning (Tracks B and E of the real-work suite). task.md is the first request
and check.sh checks the final state, as for any task; turns/<n>/ holds request n:
    turns/1/     check.sh, and solution/ (the reference solution's changes for request 1)
    turns/<n>/   task.md (request n, n >= 2), check.sh, solution/, optional hidden/
meta.toml's [session] recall lists the requests that only make sense with the earlier
conversation. Each request's check.sh runs on a copy of the working folder, so its hidden tests
never reach the agent; it gets TURN_DIR, and ANSWER_FILE holds that request's text only. timeout
and max_steps apply to each request. tests/test_eval_sessions.py checks that request n's check
fails after the reference solutions of requests 1 to n-1 and passes after request n's.

A task may be about the optional tools (the web suite, evals/web; `--tools browser,read_web`):
    pages/<host>/…  the web pages read_web finds: an eval never reads the real web
    meta.toml's check_browser = true says that check.sh itself opens the app in a browser

check.sh runs with these environment variables:
    TASK_DIR     the task folder (for hidden/ and the original repo/)
    BASE_DIR     the base project's folder, or empty
    ANSWER_FILE  everything the agent wrote as text (for questions)
    PYTHON       the Python running pumila
    EVALS_LIB    shell helpers to source (evals/lib.sh), if present
    TURN_DIR     a session request's turns/<n>/ folder, for its own check (else empty)

Every run gets a fresh copy of repo/ in a temp folder, full-auto mode and
the same settings for every model, so results compare like with like.
"""
from __future__ import annotations

import asyncio
import contextlib
import difflib
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from . import __version__
from .core import prompts as prompts_pkg
from .core import system
from .core.agent import Agent, Event
from .core.config import Config
from .core.llm import OllamaBackend, OllamaError
from .core.models import ModelManager
from .core.router import CATEGORIES
from .core.tools import Workspace, default_registry
from .core.tools import browser as browser_tool
from .core.tools import web as web_tool
from .core.tools.builtin import ToolFailure
from .core.tools.procs import find_git_bash

CHECK_TIMEOUT = 120.0
# The user's git config may sign commits or run hooks; the fixture repos need neither.
GIT = ["git", "-c", "user.name=pumila-eval", "-c", "user.email=eval@localhost",
       "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={os.devnull}", "-c", "init.defaultBranch=main"]
OPTIONAL_TOOLS = ("browser", "read_web")      # what --tools can switch on; both are Config settings
GIT_EXCLUDE = "__pycache__/\n*.pyc\n.pytest_cache/\n"


class TaskError(Exception):
    pass


# "pager 2.py", "README 3.md": the duplicates iCloud and other sync clients make on a conflict.
_SYNC_COPY = re.compile(r" \d+(\.[^.]+)?$")


# ---------------------------------------------------------------- tasks

@dataclass
class EvalTask:
    id: str
    dir: Path
    prompt: str
    category: str
    timeout: float = 300.0
    max_steps: int = 30
    tier: int = 0               # difficulty, 1-5; 0 when meta.toml doesn't say
    base: Path | None = None    # a shared project copied in before repo/ (for a [source] task, its cached tree)
    source: Source | None = None
    check_timeout: float = CHECK_TIMEOUT
    turns: list[Turn] = field(default_factory=list)   # a session's requests, in order; empty for one request
    check_browser: bool = False                       # check.sh opens the app in a browser

    def file(self, rel: str) -> Path | None:
        """A file of the starting repo (repo/ over the base project), or None."""
        for root in (self.dir / "repo", self.base):
            if root is not None and (root / rel).is_file():
                return root / rel
        return None

    @property
    def solution_dir(self) -> Path:
        return self.source.solution if self.source else self.dir / "solution"

    def deleted_files(self) -> list[str]:
        """Files the reference solution deletes (only a real fix does)."""
        f = self.source.cache / "deleted.txt" if self.source else None
        return f.read_text(encoding="utf-8").split("\n")[:-1] if f and f.is_file() else []

    def solution_files(self) -> list[str]:
        """Files the reference solution changes, leaving out the hidden tests a check adds itself."""
        sol = self.solution_dir
        hidden = set(self.source.tests) if self.source else set()
        files = [p.relative_to(sol).as_posix() for p in sol.rglob("*")
                 if p.is_file() and p.name != "ANSWER.md"] if sol.is_dir() else []
        return sorted({f for f in files + self.deleted_files() if f not in hidden})


@dataclass
class Turn:
    """One request of a session: turns/<n>/ (the first request's prompt is the task's task.md)."""
    n: int
    dir: Path
    prompt: str
    recall: bool = False        # only makes sense with the earlier conversation

    @property
    def check(self) -> Path:
        return self.dir / "check.sh"

    @property
    def solution(self) -> Path:
        return self.dir / "solution"


def _load_turns(d: Path, first: str, meta: dict[str, Any]) -> list[Turn]:
    if not (d / "turns").is_dir():
        if "session" in meta:
            raise TaskError(f"{d.name}: [session] needs a turns/ folder")
        return []
    names = sorted((p.name for p in (d / "turns").iterdir() if p.is_dir()), key=lambda x: (len(x), x))
    if names != [str(n) for n in range(1, len(names) + 1)] or len(names) < 2:
        raise TaskError(f"{d.name}: turns/ must hold folders 1, 2, 3 … (at least two), not {', '.join(names)}")
    recall = (meta.get("session") or {}).get("recall", [])
    if not isinstance(recall, list) or not all(isinstance(n, int) and 2 <= n <= len(names) for n in recall):
        raise TaskError(f"{d.name}: [session] recall must list request numbers from 2 to {len(names)}")
    turns = []
    for n in range(1, len(names) + 1):
        t = d / "turns" / str(n)
        if not (t / "check.sh").is_file():
            raise TaskError(f"{d.name}: missing turns/{n}/check.sh")
        if n == 1:
            if (t / "task.md").exists():
                raise TaskError(f"{d.name}: the first request is task.md, not turns/1/task.md")
            prompt = first
        else:
            if not (t / "task.md").is_file():
                raise TaskError(f"{d.name}: missing turns/{n}/task.md")
            prompt = (t / "task.md").read_text(encoding="utf-8").strip()
            if not prompt:
                raise TaskError(f"{d.name}: turns/{n}/task.md is empty")
        turns.append(Turn(n, t.resolve(), prompt, n in recall))
    return turns


@dataclass
class Source:
    """A real project a task starts from: [source] in meta.toml, fetched into the cache by --fetch."""
    url: str
    commit: str                 # the code the agent starts from
    fix: str                    # the commit that fixed it: the reference solution and its tests
    tests: list[str]            # the fix's test files, which the check adds; never counted as the agent's
    setup: str = ""             # run once by --fetch, in the tree, with $PYTHON the project venv's Python
    python_path: str = "."      # put on PYTHONPATH (relative to the working copy), e.g. "src"
    cache: Path = Path()        # this task's folder in the project cache

    @property
    def tree(self) -> Path:
        return self.cache / "tree"

    @property
    def solution(self) -> Path:
        return self.cache / "solution"

    @property
    def venv(self) -> Path:
        # Apart from the tree and the fix: commands run with it on PATH.
        return self.cache.parent.parent / "envs" / self.cache.name

    @property
    def python(self) -> Path:
        return self.venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

    def spec(self) -> dict[str, Any]:
        return {"url": self.url, "commit": self.commit, "fix": self.fix, "tests": self.tests, "setup": self.setup}

    def ready(self) -> bool:
        marker = self.cache / "ready.json"
        try:
            return json.loads(marker.read_text(encoding="utf-8")) == self.spec() and self.python.is_file()
        except (OSError, ValueError):
            return False


def project_cache() -> Path:
    """Where --fetch keeps real projects: PUMILA_EVAL_CACHE, else the user's cache folder."""
    env = os.environ.get("PUMILA_EVAL_CACHE")
    if env:
        return Path(env).expanduser().resolve()
    from platformdirs import user_cache_dir
    return Path(user_cache_dir("pumila")) / "eval-projects"


_SHA = re.compile(r"^[0-9a-f]{40}$")


def _load_source(d: Path, meta: dict[str, Any]) -> Source:
    raw = meta["source"]
    if not isinstance(raw, dict):
        raise TaskError(f"{d.name}: [source] must be a table")
    for key in ("url", "commit", "fix"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise TaskError(f"{d.name}: [source] needs {key}")
    for key in ("commit", "fix"):
        if not _SHA.match(raw[key]):
            raise TaskError(f"{d.name}: [source] {key} must be a full 40-character commit hash")
    tests = raw.get("tests", [])
    if not isinstance(tests, list) or not tests or not all(isinstance(t, str) and t for t in tests):
        raise TaskError(f"{d.name}: [source] tests must list the fix's test files the check adds")
    src = Source(raw["url"], raw["commit"], raw["fix"], tests, str(raw.get("setup", "")),
                 str(raw.get("python_path", ".")))
    src.cache = project_cache() / "projects" / f"{d.name}-{src.commit[:12]}"
    return src


def load_task(d: Path) -> EvalTask:
    d = d.resolve()     # check.sh runs in the working copy, so every path it gets must be absolute
    for name in ("task.md", "meta.toml", "check.sh"):
        if not (d / name).is_file():
            raise TaskError(f"{d.name}: missing {name}")
    try:
        meta = tomllib.loads((d / "meta.toml").read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise TaskError(f"{d.name}: meta.toml: {e}") from e
    base = None
    source = _load_source(d, meta) if "source" in meta else None
    if source and "base" in meta:
        raise TaskError(f"{d.name}: a task has either base or [source], not both")
    if source:
        base = source.tree      # there once --fetch has run
    elif "base" in meta:
        base = d.parent.parent / "projects" / str(meta["base"])
        if not base.is_dir():
            raise TaskError(f"{d.name}: no base project at {base}")
    if not (d / "repo").is_dir() and base is None:
        raise TaskError(f"{d.name}: missing repo/")
    if (d / "repo" / ".git").exists():
        raise TaskError(f"{d.name}: repo/ must not contain .git")
    copies = sorted(p.relative_to(root.parent).as_posix() for root in (d, None if source else base)
                    if root is not None for p in root.rglob("*") if _SYNC_COPY.search(p.name))
    if copies:
        raise TaskError(f"{d.name}: looks like sync-conflict copies (e.g. from iCloud); remove them: "
                        + ", ".join(copies[:5]) + (" …" if len(copies) > 5 else ""))
    tier = meta.get("tier", 0)
    if "tier" in meta and (not isinstance(tier, int) or not 1 <= tier <= 5):
        raise TaskError(f"{d.name}: tier must be a whole number from 1 to 5")
    category = meta.get("category")
    if category not in CATEGORIES:
        raise TaskError(f"{d.name}: category must be one of {', '.join(CATEGORIES)}")
    prompt = (d / "task.md").read_text(encoding="utf-8").strip()
    if not prompt:
        raise TaskError(f"{d.name}: task.md is empty")
    return EvalTask(d.name, d, prompt, category, float(meta.get("timeout", 300)), int(meta.get("max_steps", 30)),
                    tier, base if source else base.resolve() if base else None, source,
                    float(meta.get("check_timeout", CHECK_TIMEOUT)), _load_turns(d, prompt, meta),
                    meta.get("check_browser") is True)


def load_tasks(root: Path, only: list[str] | None = None, tiers: set[int] | None = None) -> list[EvalTask]:
    """The tasks in a folder, easiest tier first."""
    if not root.is_dir():
        raise TaskError(f"No tasks folder at {root}. The eval tasks are in the pumila repository "
                        "(evals/tasks): run from a clone, or pass --tasks DIR.")
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    if only:
        missing = set(only) - {d.name for d in dirs}
        if missing:
            raise TaskError(f"Unknown task(s): {', '.join(sorted(missing))}")
        dirs = [d for d in dirs if d.name in only]
    if not dirs:
        raise TaskError(f"No tasks in {root}")
    tasks = [load_task(d) for d in dirs]
    if tiers:
        tasks = [t for t in tasks if t.tier in tiers]
        if not tasks:
            raise TaskError(f"No tasks in tier(s) {', '.join(map(str, sorted(tiers)))}")
    return sorted(tasks, key=lambda t: (t.tier, t.id))


def parse_tiers(spec: str) -> set[int]:
    """'1-3' or '1,2,4' → {1, 2, 3} or {1, 2, 4}."""
    tiers: set[int] = set()
    for part in filter(None, (x.strip() for x in spec.split(","))):
        lo, _, hi = part.partition("-")
        try:
            tiers.update(range(int(lo), int(hi or lo) + 1))
        except ValueError:
            raise TaskError(f"Tiers look like 1-3 or 1,2,4, not {spec!r}") from None
    return tiers


def parse_tools(spec: str | None) -> list[str]:
    """'browser,read_web' → the optional tools to switch on, in their usual order."""
    names = {x.strip() for x in (spec or "").split(",")} - {""}
    if unknown := names - set(OPTIONAL_TOOLS):
        raise TaskError(f"--tools takes {' and '.join(OPTIONAL_TOOLS)}, not {', '.join(sorted(unknown))}")
    return [t for t in OPTIONAL_TOOLS if t in names]


# ---------------------------------------------------------------- one run

@dataclass
class EvalResult:
    task: str
    category: str
    model: str
    trial: int
    seed: int | None = None        # the sampling seed of this trial (filled from run.json for older results)
    tier: int = 0
    passed: bool = False
    reason: str = "stopped"        # the agent's Done reason, or "timeout"
    steps: int = 0
    seconds: float = 0.0
    eval_count: int = 0            # generated tokens
    eval_seconds: float = 0.0
    prompt_eval_count: int = 0     # prefill tokens (re-read context)
    prompt_eval_seconds: float = 0.0
    tool_calls: int = 0
    invalid_calls: int = 0         # unknown tool or arguments that failed validation
    text_calls: int = 0            # tool calls recovered from text instead of native calls
    loops: int = 0                 # replies cut off because they kept repeating a line
    repeats: int = 0               # results that told the model it made the same call again and again
    memory_stepdowns: int = 0      # times the model ran out of GPU memory and went on at a smaller context
    edit_failures: int = 0         # edit_file calls whose old_text didn't match
    rewrites: int = 0              # write_file over a file that already existed (often an edit fallback)
    undone_edits: int = 0          # edits that reversed an earlier edit to the same file (going back and forth)
    changed: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)   # files the reference solution changes and this run didn't
    error: str = ""
    check_output: str = ""
    peak_memory_gb: float = 0.0    # the model runner's peak footprint during the run (macOS; 0: not measured)
    ollama_memory_gb: float = 0.0  # the model's size as Ollama reported it after the run (/api/ps)
    # Quality signals (0 or empty in results from before they existed). Heuristics, not verdicts.
    lines_changed: int = 0         # lines added plus removed, against the starting files (hidden tests left out)
    reference_lines: int = 0       # the same count for the reference solution
    extra_files: list[str] = field(default_factory=list)    # changed files the reference solution doesn't change
    tests_edited: list[str] = field(default_factory=list)   # existing files that look like tests and changed
    ran_tests: bool = False        # a run_command looked like running tests
    largest_prompt: int = 0        # the most tokens one request sent (a loop-cut reply isn't counted)
    trims: int = 0                 # times old tool outputs were cut to fit the context
    summaries: int = 0             # times the middle of the conversation was summarised to fit
    turns: list[dict[str, Any]] = field(default_factory=list)   # a session's requests, one dict each
    # The optional tools the agent was offered → [calls, failed calls]; [0, 0] when it never used one.
    optional_tools: dict[str, list[int]] = field(default_factory=dict)


# ---------------------------------------------------------------- memory

MEMORY_INTERVAL = 2.0              # seconds between samples: a long prompt's peak lasts many seconds
_FOOTPRINT = re.compile(r"Footprint:\s*([\d.]+)\s*([KMG]B)")
_UNITS = {"KB": 1 / 1024 ** 2, "MB": 1 / 1024, "GB": 1.0}


def parse_footprint(text: str) -> float | None:
    """GB from the header of macOS's `footprint` output ("Footprint: 7470 MB")."""
    m = _FOOTPRINT.search(text)
    return float(m.group(1)) * _UNITS[m.group(2)] if m else None


def is_model_runner(ps_line: str) -> bool:
    """Whether a `ps` command line is one of Ollama's model runners: `ollama runner` (the MLX and
    older engines), or the `llama-server` Ollama ships for GGUF models such as gpt-oss (not some
    other llama.cpp server the user runs)."""
    line = ps_line.lower()
    return "ollama runner" in line or ("llama-server" in line and "ollama" in line.split("llama-server")[0])


def runner_footprint_gb() -> float | None:
    """The memory Ollama's model runners hold now, GPU memory included, or None where it can't be read.
    macOS only: on Apple Silicon the GPU's memory is the system's, and `footprint` counts it; the
    runner's RSS and Ollama's own /api/ps size both miss the working memory of a long prompt."""
    if sys.platform != "darwin":
        return None
    try:
        ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True,  # noqa: S603, S607
                            encoding="utf-8", timeout=10, check=True).stdout
        pids = [line.split(None, 1)[0] for line in ps.splitlines() if is_model_runner(line)]
        sizes = []
        for pid in pids:
            out = subprocess.run(["footprint", pid], capture_output=True, text=True,  # noqa: S603, S607
                                 encoding="utf-8", timeout=20, check=False).stdout
            if (gb := parse_footprint(out)) is not None:
                sizes.append(gb)
        return sum(sizes) if sizes else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


memory_probe: Callable[[], float | None] = runner_footprint_gb     # tests replace it


class MemoryPeak:
    """Samples `memory_probe` in the background while a run goes on; `peak` is the largest value seen."""

    def __init__(self, interval: float = MEMORY_INTERVAL):
        self.interval = interval
        self.peak = 0.0
        self._task: asyncio.Task | None = None

    async def _take(self) -> None:
        gb = await asyncio.to_thread(memory_probe)
        if gb is not None:
            self.peak = max(self.peak, gb)

    async def _sample(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            await self._take()

    async def __aenter__(self) -> MemoryPeak:
        await self._take()                       # at least one reading, however short the run
        self._task = asyncio.create_task(self._sample())
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


class Transcript:
    """Events as JSONL, with streamed thinking/content chunks merged into one line each.

    Kept in memory and written once on close: a file held open for minutes on a
    synced folder (iCloud Desktop) can be swapped out underneath the writer.
    """

    def __init__(self, path: Path):
        self.path = path
        self.lines: list[str] = []
        self.kind: str | None = None
        self.parts: list[str] = []

    def add(self, ev: Event) -> None:
        if ev.type in ("thinking", "content"):
            if self.kind != ev.type:
                self.flush()
            self.kind = ev.type
            self.parts.append(ev.text)  # type: ignore[attr-defined]
            return
        self.flush()
        self.lines.append(json.dumps(ev.to_dict()))

    def flush(self) -> None:
        if self.parts:
            self.lines.append(json.dumps({"type": self.kind, "text": "".join(self.parts)}))
        self.kind, self.parts = None, []

    def mark(self, data: dict[str, Any]) -> None:
        """A line of the runner's own, such as where a session's next request starts."""
        self.flush()
        self.lines.append(json.dumps(data))

    def close(self) -> None:
        self.flush()
        _write_atomic(self.path, "".join(line + "\n" for line in self.lines))


def _write_atomic(path: Path, text: str) -> None:
    """Write a whole file via a temp file and rename, so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _git(work: Path, *args: str) -> str:
    return subprocess.run([*GIT, *args], cwd=work, check=True, capture_output=True, text=True,  # noqa: S603
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL).stdout


def _git_checked(work: Path, *args: str, what: str) -> str:
    try:
        return _git(work, *args)
    except subprocess.CalledProcessError as e:
        raise TaskError(f"{what}: {(e.stderr or '').strip()[-300:]}") from None


def fetch_project(task: EvalTask, say: Callable[[str], None]) -> bool:
    """Put a [source] task's starting tree, its fix and a venv for its dependencies in the cache.
    Needs the network; runs don't. False when the cache already had it."""
    src = task.source
    if src is None or src.ready():
        return False
    say(f"Fetching {task.id} from {src.url} …")
    _remove_tree(src.cache)
    _remove_tree(src.venv)
    src.cache.mkdir(parents=True)
    clone = src.cache / "clone"
    try:
        _git_checked(src.cache, "clone", "--quiet", "--no-checkout", src.url, str(clone), what=f"{task.id}: clone")
        for rev in (src.commit, src.fix):
            _git_checked(clone, "cat-file", "-e", f"{rev}^{{commit}}", what=f"{task.id}: no commit {rev}")
        _git_checked(clone, "merge-base", "--is-ancestor", src.commit, src.fix,
                     what=f"{task.id}: commit is not an ancestor of fix")
        # A plain export: the tree holds no .git, so the fix's history is nowhere a run can reach it.
        src.tree.mkdir()
        _git_checked(clone, "-c", "core.autocrlf=false", f"--work-tree={src.tree}", "checkout", "-f", src.commit,
                     "--", ".", what=f"{task.id}: checkout")
        listing = _git_checked(clone, "diff", "--name-status", "--no-renames", "-z", src.commit, src.fix,
                               what=f"{task.id}: diff").split("\0")
        deleted = []
        for status, path in zip(listing[0::2], listing[1::2], strict=False):
            if status == "D":
                deleted.append(path)
                continue
            data = subprocess.run([*GIT, "show", f"{src.fix}:{path}"], cwd=clone, check=True,  # noqa: S603
                                  capture_output=True, stdin=subprocess.DEVNULL).stdout
            dest = src.solution / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        missing = [t for t in src.tests if not (src.solution / t).is_file()]
        if missing:
            raise TaskError(f"{task.id}: the fix doesn't add or change {', '.join(missing)}")
        (src.cache / "deleted.txt").write_text("".join(f + "\n" for f in deleted), encoding="utf-8")
    finally:
        _remove_tree(clone)
    # Dependencies only, never the project itself: the tests must import the agent's copy.
    subprocess.run([sys.executable, "-m", "venv", *([] if src.setup else ["--without-pip"]), str(src.venv)],  # noqa: S603
                   check=True, capture_output=True, stdin=subprocess.DEVNULL)
    if src.setup:
        say(f"  setting up {task.id}: {src.setup}")
        p = subprocess.run([_check_shell(), "-c", src.setup], cwd=src.tree, capture_output=True,  # noqa: S603
                           text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           env=dict(os.environ, PYTHON=_sh(src.python)), timeout=1800)
        if p.returncode:
            raise TaskError(f"{task.id}: setup failed: {(p.stdout + p.stderr).strip()[-500:]}")
    (src.cache / "ready.json").write_text(json.dumps(src.spec(), indent=2) + "\n", encoding="utf-8")
    return True


def check_fetched(tasks: list[EvalTask]) -> None:
    missing = [t.id for t in tasks if t.source and not t.source.ready()]
    if missing:
        raise TaskError(f"Not fetched yet: {', '.join(missing)}. Run `pumila eval --fetch` with the same "
                        "--tasks first (it needs the network; runs don't).")


def _project_env(src: Source, work: Path) -> dict[str, str]:
    """For a real project's commands: its venv first on PATH and the working copy on PYTHONPATH."""
    bin_dir = src.python.parent
    return {"PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""), "VIRTUAL_ENV": str(src.venv),
            "PYTHONPATH": str((work / src.python_path).resolve())}


# The runner's own Python settings: a frozen worktree's src on PYTHONPATH, pumila's venv. They name the
# checkout that holds evals/, so `sys.path` or an import error would show the model where the hidden
# tests are (E14). The agent's commands get the environment a user's would, without them.
_RUNNER_ENV = ("PYTHONPATH", "VIRTUAL_ENV")


class EvalWorkspace(Workspace):
    """The agent's workspace in an eval: commands don't inherit the runner's Python settings, and on
    macOS they run in a sandbox that can't read the task folders (`_isolated`)."""
    sandbox: tuple[str, ...] = ()

    def command_env(self) -> dict[str, str]:
        return {k: v for k, v in super().command_env().items() if k.upper() not in _RUNNER_ENV}

    def command_prefix(self) -> list[str]:
        return list(self.sandbox)


SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# Every checkout's task folders and results, wherever it is: a frozen worktree's and the main one's.
_EVAL_DIRS = r"/evals/(tasks|sessions|realwork|held|web|results)(/|$)"


def _sbpl(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace('"', '\\"')


def sandbox_profile(tasks: list[EvalTask], out_dir: Path) -> str:
    """A macOS sandbox profile that lets commands do anything but read or write the tasks (hidden
    tests, solutions, checks), a fetched project's fix, or results with earlier runs' answers (E14)."""
    roots = {t.dir.parent.resolve() for t in tasks}
    deny = roots | {out_dir.resolve()} | {t.source.solution.resolve() for t in tasks if t.source}
    deny |= {g for r in roots if (g := _git_store(r))}    # `git show HEAD:…/hidden/…` reads the history
    rules = " ".join(f'(subpath "{_sbpl(p)}")' for p in sorted(deny))
    return f'(version 1)(allow default)(deny file-read* file-write* {rules} (regex #"{_EVAL_DIRS}"))'


def _git_store(folder: Path) -> Path | None:
    """The git folder that holds this checkout's history, shared by all its worktrees; None outside git."""
    try:
        p = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute",  # noqa: S603, S607
                            "--git-common-dir"], capture_output=True, text=True, encoding="utf-8",
                           stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return Path(p.stdout.strip()).resolve() if p.returncode == 0 and p.stdout.strip() else None


@contextlib.contextmanager
def _sandboxed(prefix: tuple[str, ...]):
    old = EvalWorkspace.sandbox
    EvalWorkspace.sandbox = prefix
    try:
        yield
    finally:
        EvalWorkspace.sandbox = old


async def _isolated(tasks: list[EvalTask], out_dir: Path, work_root: Path) -> tuple[tuple[str, ...], str]:
    """The sandbox for the agent's commands, and what run.json records about it. Only macOS has one
    (`sandbox-exec`); elsewhere, and if it doesn't work here (inside another sandbox), commands can still
    reach the task folders, so scan the transcripts before publishing a run."""
    if sys.platform != "darwin" or not tasks:
        return (), "none: no sandbox on this OS"
    if not Path(SANDBOX_EXEC).is_file():
        return (), f"none: no {SANDBOX_EXEC}"
    prefix = (SANDBOX_EXEC, "-p", sandbox_profile(tasks, out_dir))
    folder = work_root / "_sandbox"
    folder.mkdir()
    try:
        with _sandboxed(prefix):
            space = EvalWorkspace(folder)
            ok = await space.run("true", 60)
            if ok.exit_code != 0:
                return (), f"none: sandbox-exec failed: {ok.output.strip()[-200:]}"
            probe = await space.run(f"cat {shlex.quote(str(tasks[0].dir / 'task.md'))}", 60)
    finally:
        _remove_tree(folder)
    if probe.exit_code == 0:
        return (), "none: the sandbox didn't keep the task folders out"
    return prefix, "sandbox-exec"


async def check_browser(tasks: list[EvalTask], opts: EvalOptions, work_root: Path) -> None:
    """Before a run that needs a browser, for the tool or for a check: start one. Without it every call
    or check would fail, and the results would look like the model's."""
    why = "--tools browser" if "browser" in opts.tools else next(
        (f"{t.id}'s check" for t in tasks if t.check_browser), "")
    if not why:
        return
    if not browser_tool.available():
        raise TaskError(f"{why} needs Playwright: pip install 'pumila-ai[browser]' (from a clone: "
                        "pip install -e '.[browser]').")
    folder = work_root / "_browser"
    folder.mkdir()
    session = browser_tool.BrowserSession(EvalWorkspace(folder))
    try:
        await session.ensure()
    except ToolFailure:
        raise TaskError(f"{why} needs a browser, and none could be started: install Google Chrome, or "
                        "Playwright's Chromium (playwright install chromium).") from None
    finally:
        await session.close()
        _remove_tree(folder)


@contextlib.contextmanager
def _saved_web(task: EvalTask):
    """read_web finds only the task's saved pages: the real web changes, and holds this repository's
    hidden tests. Addresses, redirects and parsing stay read_web's own; only the request is replaced."""
    root = task.dir / "pages"
    pages = {}
    for p in root.rglob("*") if root.is_dir() else []:
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            pages[rel.removesuffix(".html").removesuffix("/index")] = p
    hosts = {key.split("/")[0] for key in pages}

    async def get(_client: httpx.AsyncClient, url: httpx.URL) -> tuple[httpx.Response, bytes]:
        host = web_tool.site(url)
        if host not in hosts:
            raise ToolFailure(f"There's no website at {host} (or no internet connection).")
        path = url.path.rstrip("/").removesuffix(".html").removesuffix("/index")
        page = pages.get(host + path)
        if page is None:
            return httpx.Response(404, headers={"content-type": "text/html"}), b"<title>Not found</title>Not found"
        kind = "text/html" if page.suffix == ".html" else "text/plain"
        return httpx.Response(200, headers={"content-type": f"{kind}; charset=utf-8"}), page.read_bytes()

    real = web_tool._get
    web_tool._get = get
    try:
        yield
    finally:
        web_tool._get = real


class ProjectWorkspace(EvalWorkspace):
    """The agent's workspace for a [source] task: commands find the project's dependencies."""

    def __init__(self, root: Path, source: Source):
        super().__init__(root)
        self.source = source

    def command_env(self) -> dict[str, str]:
        env = super().command_env()
        extra = _project_env(self.source, self.root)
        extra["PATH"] = str(self.source.python.parent) + os.pathsep + env.get("PATH", "")
        env.update(extra)
        return env


def prepare_workdir(task: EvalTask, work: Path) -> None:
    """A fresh copy of the base project and the task's repo/ over it, committed, so checkpoints
    work and changes can be listed."""
    check_fetched([task])
    work.mkdir(parents=True)
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", ".git")
    for src in (task.base, task.dir / "repo"):
        if src is not None and src.is_dir():
            shutil.copytree(src, work, dirs_exist_ok=True, ignore=skip)
    _git(work, "init", "-q")
    (work / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (work / ".git" / "info" / "exclude").write_text(GIT_EXCLUDE, encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "--allow-empty", "-m", "start")


def changed_files(work: Path) -> list[str]:
    out = _git(work, "status", "--porcelain", "--untracked-files=all")
    return sorted(line[3:] for line in out.splitlines() if line.strip())


def apply_solution(task: EvalTask, work: Path, sol: Path | None = None) -> str:
    """Copy the task's reference solution (or another folder of it, such as a session request's)
    over a working copy. Returns the expected answer text."""
    answer = ""
    if sol is None:
        sol = task.solution_dir
        for rel in task.deleted_files():
            (work / rel).unlink(missing_ok=True)
    for p in sorted(sol.rglob("*")) if sol.is_dir() else []:
        if not p.is_file():
            continue
        rel = p.relative_to(sol)
        if rel.as_posix() == "ANSWER.md":
            answer = p.read_text(encoding="utf-8")
            continue
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
    return answer


def _check_shell() -> str:
    """check.sh is POSIX sh; on Windows it runs in Git Bash."""
    if sys.platform != "win32":
        return "/bin/sh"
    bash = find_git_bash()
    if bash is None:
        raise TaskError("Evals on Windows need Git Bash: install Git for Windows (https://git-scm.com).")
    return bash


def _sh(path: Path | str) -> str:
    """A path for sh: forward slashes (Git Bash reads C:/x, while backslashes would be escapes)."""
    return Path(path).as_posix() if path else ""


def run_check(task: EvalTask, work: Path, answer_file: Path, lib: Path | None,
              turn: Turn | None = None, own_tests_only: bool = False) -> tuple[bool, str]:
    """Run the task's check.sh on a working copy, or a session request's own check. With
    own_tests_only, the check's repo_tests passes without running: what the request itself built."""
    script = turn.check if turn else task.dir / "check.sh"
    env = dict(os.environ, TASK_DIR=_sh(task.dir), ANSWER_FILE=_sh(answer_file), PYTHON=_sh(sys.executable),
               BASE_DIR=_sh(task.base or ""), TURN_DIR=_sh(turn.dir if turn else ""), PYTHONDONTWRITEBYTECODE="1",
               EVALS_SKIP_REPO_TESTS="1" if own_tests_only else "")
    if task.source:
        env.update(_project_env(task.source, work), PYTHON=_sh(task.source.python),
                   SOLUTION_DIR=_sh(task.source.solution))
    if lib is not None:
        env["EVALS_LIB"] = _sh(lib)
    if sys.platform == "win32":     # task code opens files without an encoding; not cp1252 for UTF-8 files
        env["PYTHONUTF8"] = "1"
    try:
        # check.sh comes from the eval suite itself, never from the model.
        p = subprocess.run([_check_shell(), _sh(script)], cwd=work, env=env,  # noqa: S603
                           capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=task.check_timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        name = f"turns/{turn.n}/check.sh" if turn else "check.sh"
        return False, f"{name} timed out after {task.check_timeout:.0f}s"
    out = (p.stdout + p.stderr).strip()
    return p.returncode == 0, out[-2000:]


async def run_one(task: EvalTask, model: str, trial: int, backend: OllamaBackend, models: ModelManager,
                  base: Config, work_root: Path, out_dir: Path, lib: Path | None) -> EvalResult:
    out_dir = out_dir.resolve()
    slug = f"{task.id}--{model.replace(':', '_').replace('/', '_')}--{trial}"
    work = work_root / slug
    prepare_workdir(task, work)
    seed = None if base.seed is None else base.seed + trial
    cfg = replace(base, model=model, max_steps=task.max_steps, seed=seed)
    meter = PromptMeter(backend)
    space = ProjectWorkspace(work, task.source) if task.source else EvalWorkspace(work)
    agent = Agent(meter, models, space, cfg)    # full-auto: nothing waits for approval
    res = EvalResult(task.id, task.category, model, trial, seed=seed, tier=task.tier,
                     optional_tools={t: [0, 0] for t in OPTIONAL_TOOLS if getattr(base, t)})
    answer: list[str] = []
    edits = _Edits()
    transcript = Transcript(out_dir / "transcripts" / f"{slug}.jsonl")
    answers = out_dir / "answers"
    answers.mkdir(parents=True, exist_ok=True)
    memory = MemoryPeak()
    try:
        with _saved_web(task):
            async with memory:
                if not task.turns:
                    res.seconds = await _send(agent, task.prompt, task.timeout, transcript, res, answer, task, edits)
                for turn in task.turns:
                    await _session_request(turn, agent, meter, task, work, work_root, slug, answers, lib,
                                           transcript, res, answer, edits)
    finally:
        await agent.workspace.stop_all_jobs()    # a server started by one run mustn't hold a port for the next
        transcript.close()
    res.peak_memory_gb = round(memory.peak, 2)
    res.ollama_memory_gb = await _ollama_size_gb(backend, model)
    for key in ("steps", "eval_count", "prompt_eval_count", "invalid_calls", "text_calls", "loops", "repeats",
                "memory_stepdowns"):
        setattr(res, key, int(agent.stats.get(key, 0)))
    for key in ("eval_seconds", "prompt_eval_seconds"):
        setattr(res, key, round(float(agent.stats.get(key, 0.0)), 2))

    answer_file = answers / f"{slug}.txt"
    answer_file.write_text("".join(answer).strip() + "\n", encoding="utf-8")
    res.changed = changed_files(work)
    res.missed = [f for f in task.solution_files() if f not in res.changed]
    res.largest_prompt = max(meter.largest, *(t["largest_prompt"] for t in res.turns), 0)
    measure_changes(task, work, res)
    res.passed, res.check_output = await asyncio.to_thread(run_check, task, work, answer_file, lib)
    return res


async def _send(agent: Agent, prompt: str, timeout: float, transcript: Transcript, res: EvalResult,
                answer: list[str], task: EvalTask, edits: _Edits) -> float:
    """One request to the agent, within its time limit. Returns the seconds it took."""
    start = time.monotonic()
    res.reason = "stopped"
    gen = agent.run(prompt)
    try:
        async with asyncio.timeout(timeout):
            async for ev in gen:
                transcript.add(ev)
                _tally(res, ev, answer, task, edits)
    except TimeoutError:
        res.reason = "timeout"
    finally:
        await gen.aclose()     # the loop's finally answers open tool calls, so the next request can follow
    return round(time.monotonic() - start, 1)


_TURN_STATS = ("steps", "prompt_eval_seconds", "eval_seconds", "memory_stepdowns")


async def _session_request(turn: Turn, agent: Agent, meter: PromptMeter, task: EvalTask, work: Path,
                           work_root: Path, slug: str, answers: Path, lib: Path | None, transcript: Transcript,
                           res: EvalResult, answer: list[str], edits: _Edits) -> None:
    """Request n of a session: send it to the same agent, then run its own check on a copy of the
    working folder (a check adds hidden tests and may restore files: the agent must see neither)."""
    before = {k: agent.stats.get(k, 0) for k in _TURN_STATS}
    trims, summaries, said = res.trims, res.summaries, len(answer)
    res.error = ""      # the session's error is its last request's; each request keeps its own
    meter.largest = 0
    transcript.mark({"type": "eval_request", "n": turn.n, "recall": turn.recall})
    seconds = await _send(agent, turn.prompt, task.timeout, transcript, res, answer, task, edits)
    res.seconds = round(res.seconds + seconds, 1)
    answer_file = answers / f"{slug}--{turn.n}.txt"
    answer_file.write_text("".join(answer[said:]).strip() + "\n", encoding="utf-8")
    copy = work_root / f"{slug}--check"
    _remove_tree(copy)
    shutil.copytree(work, copy, symlinks=True)
    try:
        ok, out = await asyncio.to_thread(run_check, task, copy, answer_file, lib, turn)
        # A failed check stops at the project's tests, so a bug left by an earlier request would
        # hide whether this one built its feature: its own tests run again without them.
        own = ok or (await asyncio.to_thread(run_check, task, copy, answer_file, lib, turn, True))[0]
    finally:
        _remove_tree(copy)
    after = {k: agent.stats.get(k, 0) for k in _TURN_STATS}
    res.turns.append({
        "n": turn.n, "recall": turn.recall, "passed": ok, "own_tests_passed": own, "reason": res.reason,
        "seconds": seconds,
        "steps": int(after["steps"] - before["steps"]),
        "prompt_eval_seconds": round(after["prompt_eval_seconds"] - before["prompt_eval_seconds"], 2),
        "eval_seconds": round(after["eval_seconds"] - before["eval_seconds"], 2),
        "memory_stepdowns": int(after["memory_stepdowns"] - before["memory_stepdowns"]),
        "num_ctx": agent.config.num_ctx,     # a step-down lowers it for the rest of the session
        "largest_prompt": meter.largest, "trims": res.trims - trims, "summaries": res.summaries - summaries,
        "error": res.error, "check_output": out[-600:]})


async def _ollama_version(backend: OllamaBackend) -> str:
    """Ollama's version, recorded with each run: a new Ollama can change speed (and output) on its own."""
    try:
        return await backend.version()
    except (OllamaError, httpx.HTTPError, ValueError):
        return ""


def _run_json(results_file: Path) -> dict[str, Any]:
    try:
        data = json.loads((results_file.parent / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_ollama(results_file: Path) -> str:
    """The Ollama version a run recorded in its run.json, or "" (older runs didn't record it)."""
    return str(_run_json(results_file).get("ollama") or "")


def run_tools(results_file: Path) -> list[str]:
    """The optional tools a run switched on (runs from before --tools had none)."""
    return (_run_json(results_file).get("options") or {}).get("tools") or []


def tools_note(before: list[str], after: list[str]) -> str:
    """For --compare: which optional tools each run had, when they differ."""
    if before == after:
        return ""
    return f"Optional tools: {', '.join(before) or 'none'} before, {', '.join(after) or 'none'} after.\n"


def ollama_note(before: str, after: str) -> str:
    """A warning for --compare when the two runs may have used different Ollama versions."""
    if before and after and before != after:
        return (f"Note: these runs used different Ollama versions ({before} before, {after} after), so "
                "differences may come from Ollama as well as from the change being measured.\n")
    if bool(before) != bool(after):
        return (f"Note: only the {'after' if after else 'before'} run records its Ollama version "
                f"({after or before}), so check that the other used the same one.\n")
    return ""


async def _ollama_size_gb(backend: OllamaBackend, model: str) -> float:
    try:
        running = await backend.running_models()
    except (OllamaError, httpx.HTTPError):
        return 0.0
    size = next((m.get("size") or 0 for m in running if m.get("name") == model), 0)
    return round(size / 1024 ** 3, 2)


def machine_info() -> dict[str, Any]:
    """What the run ran on: results are compared across machines (16 GB, 64 GB…)."""
    ram = system.total_ram_gb()
    return {"os": system.os_label(), "memory_gb": round(ram, 1) if ram else None, "chip": system.chip_name()}


_EDIT_TOOL = default_registry().get("edit_file")


class PromptMeter:
    """The backend, passed through, noting the largest prompt any request sent (Ollama's
    prompt_eval_count counts cached tokens too). The agent and its events are untouched."""

    def __init__(self, backend: OllamaBackend):
        self._backend = backend
        self.largest = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._backend, name)

    async def chat_stream(self, *args: Any, **kwargs: Any):
        async for chunk in self._backend.chat_stream(*args, **kwargs):
            self.largest = max(self.largest, chunk.get("prompt_eval_count") or 0)
            yield chunk


_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.[jt]sx?$")
_TEST_COMMAND = re.compile(r"\b(pytest|unittest|tox|nox|vitest|jest|mocha)\b|\b(npm|pnpm|yarn|bun)( run)? test\b"
                           r"|node --test|manage\.py test|\bmake (test|check)\b|\bgo test\b|\bcargo test\b")


def _text_lines(path: Path | None) -> list[str] | None:
    """A file's lines, [] when it doesn't exist, None when it isn't text."""
    if path is None or not path.is_file():
        return []
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return None


def _lines_between(before: list[str] | None, after: list[str] | None) -> int:
    if before is None or after is None:
        return 0
    return sum(1 for line in difflib.unified_diff(before, after, lineterm="", n=0)
               if line[:1] in "+-" and not line.startswith(("+++", "---")))


def change_size(task: EvalTask, root: Path, files: list[str]) -> int:
    """Lines added plus removed in these files of root, against the task's starting files."""
    hidden = set(task.source.tests) if task.source else set()
    return sum(_lines_between(_text_lines(task.file(f)), _text_lines(root / f)) for f in files if f not in hidden)


_REFERENCE_LINES: dict[Path, int] = {}


def reference_size(task: EvalTask) -> int:
    if task.dir not in _REFERENCE_LINES:
        _REFERENCE_LINES[task.dir] = change_size(task, task.solution_dir, task.solution_files())
    return _REFERENCE_LINES[task.dir]


def measure_changes(task: EvalTask, work: Path, res: EvalResult) -> None:
    """The quality fields that come from the working copy (lines, extra files, tests edited)."""
    hidden = set(task.source.tests) if task.source else set()
    mine = [f for f in res.changed if f not in hidden]
    res.lines_changed = change_size(task, work, mine)
    res.reference_lines = reference_size(task)
    reference = set(task.solution_files())
    res.extra_files = [f for f in mine if f not in reference] if reference else []
    res.tests_edited = [f for f in mine if _TEST_PATH.search(f) and task.file(f) is not None]


# The start of the agent's notices when it fits the context (core/agent/loop.py: _fit_context).
TRIM_NOTICE = "Trimmed "
SUMMARY_NOTICE = "Summarising earlier steps"


def _squash(text: str) -> str:
    return " ".join(text.split())


@dataclass
class _Edits:
    """Well-formed edit_file calls of one run, to count failed edits and edits that undo earlier ones."""
    pending: dict[str, tuple[str, str, str]] = field(default_factory=dict)   # call id → (path, old, new)
    applied: list[tuple[str, str, str]] = field(default_factory=list)


def _tally(res: EvalResult, ev: Event, answer: list[str], task: EvalTask, edits: _Edits) -> None:
    kind = ev.type
    if kind == "content":
        answer.append(ev.text)  # type: ignore[attr-defined]
    elif kind == "tool_call":
        res.tool_calls += 1
        if answer and not answer[-1].endswith("\n"):
            answer.append("\n")
        args = ev.args  # type: ignore[attr-defined]
        path = args.get("path")
        if ev.name == "edit_file" and _EDIT_TOOL and _EDIT_TOOL.validate(args) is None:  # type: ignore[attr-defined]
            edits.pending[ev.id] = (path, _squash(args["old_text"]), _squash(args["new_text"]))  # type: ignore[attr-defined]
        if ev.name == "write_file" and isinstance(path, str) and task.file(path):  # type: ignore[attr-defined]
            res.rewrites += 1
        command = args.get("command")
        if ev.name == "run_command" and isinstance(command, str) and _TEST_COMMAND.search(command):  # type: ignore[attr-defined]
            res.ran_tests = True
    elif kind == "tool_result":
        if used := res.optional_tools.get(ev.name):  # type: ignore[attr-defined]
            used[0] += 1
            used[1] += not ev.ok  # type: ignore[attr-defined]
        edit = edits.pending.pop(ev.id, None)  # type: ignore[attr-defined]
        if edit is None:
            return
        if not ev.ok:  # type: ignore[attr-defined]
            # Only well-formed edits whose old_text didn't match; malformed calls count as invalid_calls.
            res.edit_failures += 1
            return
        path, old, new = edit
        if old != new and (path, new, old) in edits.applied:
            res.undone_edits += 1
        edits.applied.append(edit)
    elif kind == "notice":
        text = ev.text  # type: ignore[attr-defined]
        res.trims += text.startswith(TRIM_NOTICE)
        res.summaries += text.startswith(SUMMARY_NOTICE)
    elif kind == "error":
        res.error = ev.message  # type: ignore[attr-defined]
    elif kind == "done":
        res.reason = ev.reason  # type: ignore[attr-defined]


# ---------------------------------------------------------------- a suite

@dataclass
class EvalOptions:
    models: list[str]
    trials: int = 1
    seed: int | None = 1
    think: bool = False
    num_ctx: int = 16384
    temperature: float = 0.2
    ollama_host: str | None = None
    tier_trials: dict[int, int] = field(default_factory=dict)   # tier → trials, overriding `trials`
    tools: list[str] = field(default_factory=list)              # optional tools to offer (OPTIONAL_TOOLS)

    def trials_for(self, task: EvalTask) -> int:
        return self.tier_trials.get(task.tier, self.trials)


def prompts_fingerprint() -> str:
    """A short hash of every prompt file, so results can be tied to the prompts that produced them."""
    root = Path(prompts_pkg.__file__).parent
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.md")):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:10]


def _commit(folder: Path) -> str:
    """The git commit a folder is checked out at, with "+changes" if it has uncommitted ones; or ""."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", "-C", str(folder), *args],  # noqa: S603
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    head = git("rev-parse", "--short", "HEAD")
    return head + ("+changes" if head and git("status", "--porcelain", "--", ".") else "")


async def tool_models(backend: OllamaBackend) -> list[str]:
    """Installed models that support tool calling."""
    names = []
    for m in await backend.list_models():
        info = await backend.show(m["name"])
        if "tools" in (info.get("capabilities") or []):
            names.append(m["name"])
    return sorted(names)


async def run_suite(tasks: list[EvalTask], opts: EvalOptions, out_dir: Path, lib: Path | None,
                    say: Callable[[str], None], on_result: Callable[[EvalResult], None]) -> list[EvalResult]:
    backend = OllamaBackend(opts.ollama_host)
    models = ModelManager(backend)
    base = Config(mode="full-auto", num_ctx=opts.num_ctx, think=opts.think, temperature=opts.temperature,
                  seed=opts.seed, ollama_host=opts.ollama_host, **dict.fromkeys(opts.tools, True))
    check_fetched(tasks)
    out_dir = out_dir.resolve()   # ANSWER_FILE is read from inside each working copy
    results_file = out_dir / "results.jsonl"
    if results_file.exists() and results_file.stat().st_size:
        raise TaskError(f"{out_dir} already has results; choose another --out")
    work_root = Path(tempfile.mkdtemp(prefix="pumila-eval-"))
    results: list[EvalResult] = []
    with _same_python(work_root):
        try:
            await check_browser(tasks, opts, work_root)
            sandbox, isolation = await _isolated(tasks, out_dir, work_root)
            with _sandboxed(sandbox):
                python = await check_projects(tasks, work_root)
        except BaseException:
            _remove_tree(work_root)
            raise
        if not sandbox:
            say(f"Commands can reach the task folders ({isolation}): scan the transcripts before publishing.")
        await _record_run(tasks, opts, out_dir, lib, backend, python, isolation, say)
        with _sandboxed(sandbox):
            await _run_models(tasks, opts, backend, models, base, work_root, out_dir, lib, results_file, results,
                              say, on_result)
    if any(not r.passed for r in results):
        say(f"Working copies of failed runs are in {work_root}")
    else:
        _remove_tree(work_root)
    return results


async def _record_run(tasks: list[EvalTask], opts: EvalOptions, out_dir: Path, lib: Path | None,
                      backend: OllamaBackend, python: str, isolation: str, say: Callable[[str], None]) -> None:
    """Write run.json: what was measured, and on what."""
    out_dir.mkdir(parents=True, exist_ok=True)
    code = Path(__file__).resolve().parent
    tasks_dir = tasks[0].dir.parent if tasks else None
    ollama = await _ollama_version(backend)
    say(f"Ollama {ollama or '(version unknown)'} at {backend.host}")
    # Where the code, prompts and tasks came from: long runs use a frozen worktree, and this shows it.
    header = {"pumila": __version__, "prompts": prompts_fingerprint(), "started": datetime.now().isoformat(),
              "options": asdict(opts), "tasks": [t.id for t in tasks],
              "code": str(code), "code_commit": _commit(code),
              "tasks_dir": str(tasks_dir), "tasks_commit": _commit(tasks_dir) if tasks_dir else "",
              "lib": str(lib) if lib else "", "machine": machine_info(), "ollama": ollama,
              "python": python, "isolation": isolation,
              "sources": {t.id: t.source.spec() for t in tasks if t.source}}
    (out_dir / "run.json").write_text(json.dumps(header, indent=2) + "\n", encoding="utf-8")


def _base_python() -> Path:
    """The Python this one runs on, outside its virtual environment: tasks use the standard library only."""
    return Path(getattr(sys, "_base_executable", None) or sys.executable).resolve()


@contextlib.contextmanager
def _same_python(work_root: Path):
    """During the run, `python3` in the agent's commands is the Python the checks use, on every machine.
    A Mac's own is 3.9, which can't even import pagekit (E15). On Windows `python3` is at best the
    Microsoft Store's stub, so a `python3` of ours runs that Python. The frozen tasks stay as they are."""
    python = _base_python()
    dirs = [str(python.parent)]
    if sys.platform == "win32":
        shim = work_root / "_bin"
        shim.mkdir()
        (shim / "python3").write_text(f'#!/bin/sh\nexec "{_sh(python)}" "$@"\n', encoding="utf-8", newline="\n")
        (shim / "python3.cmd").write_text(f'@"{python}" %*\r\n', encoding="utf-8", newline="")
        dirs.insert(0, str(shim))
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = os.pathsep.join([*dirs, old])
    try:
        yield
    finally:
        os.environ["PATH"] = old


async def check_projects(tasks: list[EvalTask], work_root: Path) -> str:
    """Before a run: the version of the agent's `python3`. Refuses to start when a shared project's own
    tests fail with it, since every task on that project would then be harder than it's meant to be."""
    folder = work_root / "_check"
    folder.mkdir()
    try:
        asked = await EvalWorkspace(folder).run("python3 -c 'import platform; print(platform.python_version())'", 60)
        version = asked.output.strip()
        if asked.exit_code != 0:
            raise TaskError(f"The agent's commands can't run python3: {version[-300:] or 'no output'}")
        for project in sorted({t.base for t in tasks if t.base}):
            copy = folder / project.name
            shutil.copytree(project, copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
            if not (copy / "tests").is_dir():
                continue
            res = await EvalWorkspace(copy).run("python3 -m unittest discover -s tests -t .", 120)
            if res.exit_code != 0:
                raise TaskError(f"{project.name}'s own tests fail with the agent's python3 ({version}), so its tasks "
                                f"can't be measured here:\n{res.output.strip()[-600:]}")
        return version
    finally:
        _remove_tree(folder)


async def _run_models(tasks: list[EvalTask], opts: EvalOptions, backend: OllamaBackend, models: ModelManager,
                      base: Config, work_root: Path, out_dir: Path, lib: Path | None, results_file: Path,
                      results: list[EvalResult], say: Callable[[str], None],
                      on_result: Callable[[EvalResult], None]) -> None:
    for model in opts.models:
        try:
            info = await backend.show(model)
            if "tools" not in (info.get("capabilities") or []):
                say(f"Skipping {model}: it doesn't support tool calling.")
                continue
            say(f"Loading {model}…")
            loaded = await models.activate(model, opts.num_ctx)
            was = loaded.get("reloaded_from_ctx")
            say(f"Loaded {model} in {loaded.get('load_seconds', '?')} s"
                + (f" (it was loaded at {was} tokens of context by something else)." if was else "."))
        except OllamaError as e:
            say(f"Skipping {model}: {e.message}")
            continue
        for trial in range(max((opts.trials_for(t) for t in tasks), default=0)):
            for task in tasks:
                if trial >= opts.trials_for(task):
                    continue
                res = await run_one(task, model, trial, backend, models, base, work_root, out_dir, lib)
                results.append(res)
                # Rewrite the whole file each time: robust to a sync client replacing it mid-run.
                _write_atomic(results_file, "".join(json.dumps(asdict(r)) + "\n" for r in results))
                on_result(res)
                if res.passed:
                    _remove_tree(work_root / f"{task.id}--{model.replace(':', '_').replace('/', '_')}--{trial}")


def _remove_tree(path: Path) -> None:
    """Delete a working copy, best effort. Git makes its object files read-only, which stops a plain
    rmtree on Windows: make each one writable and retry."""
    def retry(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=retry)
        else:
            shutil.rmtree(path, onerror=retry)
    except OSError:
        pass


def load_results(path: Path) -> list[EvalResult]:
    names = {f.name for f in fields(EvalResult)}
    try:   # results from before seeds were recorded: the seed was options.seed + trial
        base_seed = json.loads((path.parent / "run.json").read_text(encoding="utf-8"))["options"]["seed"]
    except (OSError, ValueError, KeyError, TypeError):
        base_seed = None
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            data = json.loads(line)
            r = EvalResult(**{k: v for k, v in data.items() if k in names})
            if "seed" not in data and base_seed is not None:
                r.seed = base_seed + r.trial
            out.append(r)
    return out


def fill_tiers(results: list[EvalResult], tasks: list[EvalTask]) -> None:
    """Give results recorded before tiers existed the tier their task has now."""
    tiers = {t.id: t.tier for t in tasks}
    for r in results:
        if not r.tier:
            r.tier = tiers.get(r.task, 0)


# ---------------------------------------------------------------- reporting

def _median(xs: list[float]) -> float:
    return statistics.median(xs) if xs else 0.0


def summarize(results: list[EvalResult]) -> dict[str, dict[str, Any]]:
    by_model: dict[str, list[EvalResult]] = defaultdict(list)
    for r in results:
        by_model[r.model].append(r)
    summary = {}
    for model, rs in by_model.items():
        cats: dict[str, list[int]] = {}
        tiers: dict[int, list[int]] = {}
        for r in rs:
            for group, key in ((cats, r.category), (tiers, r.tier)):
                c = group.setdefault(key, [0, 0])  # type: ignore[attr-defined]
                c[0] += r.passed
                c[1] += 1
        gen_s = sum(r.eval_seconds for r in rs)
        summary[model] = {
            "runs": len(rs),
            "passed": sum(r.passed for r in rs),
            "categories": cats,
            "tiers": dict(sorted(tiers.items())),
            "median_seconds": round(_median([r.seconds for r in rs]), 1),
            "mean_steps": round(statistics.mean(r.steps for r in rs), 1),
            "tokens_per_second": round(sum(r.eval_count for r in rs) / gen_s, 1) if gen_s else 0.0,
            "timeouts": sum(r.reason == "timeout" for r in rs),
            "step_limits": sum(r.reason == "step_limit" for r in rs),
            "invalid_calls": sum(r.invalid_calls for r in rs),
            "text_calls": sum(r.text_calls for r in rs),
            "edit_failures": sum(r.edit_failures for r in rs),
            "rewrites": sum(r.rewrites for r in rs),
            "loops": sum(r.loops for r in rs),
            "repeats": sum(r.repeats for r in rs),
            "undone_edits": sum(r.undone_edits for r in rs),
            "peak_memory_gb": max(r.peak_memory_gb for r in rs),
        }
    return summary


def suggest_roles(results: list[EvalResult]) -> dict[str, list[str]]:
    """Per category, models ranked by pass rate, then by median time."""
    summary = summarize(results)
    times: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in results:
        times[(r.model, r.category)].append(r.seconds)
    roles = {}
    for cat in CATEGORIES:
        ranked = [(m, s["categories"][cat]) for m, s in summary.items() if cat in s["categories"]]
        if ranked:
            ranked.sort(key=lambda x: (-x[1][0] / x[1][1], _median(times[(x[0], cat)])))
            roles[cat] = [m for m, _ in ranked]
    return roles


def _gb(x: float) -> str:
    return f"{x:.1f} GB" if x else "–"


def _frac(pn: list[int] | tuple[int, int] | None) -> str:
    return f"{pn[0]}/{pn[1]}" if pn else "–"


def report_markdown(results: list[EvalResult]) -> str:
    summary = summarize(results)
    tiers = sorted({r.tier for r in results if r.tier})
    cats = [c for c in CATEGORIES if any(c in s["categories"] for s in summary.values())]
    groups = [f"Tier {t}" for t in tiers] + cats
    lines = ["| Model | Passed | " + " | ".join(groups) + " | Median time | Steps | tok/s | Edit fails "
             "| Undone edits | Rewrites | Invalid calls | Loops | Repeats | Timeouts | Peak memory |",
             "|---|---|" + "---|" * len(groups) + "---|---|---|---|---|---|---|---|---|---|---|"]
    for model, s in summary.items():
        per = [_frac(s["tiers"].get(t)) for t in tiers] + [_frac(s["categories"].get(c)) for c in cats]
        lines.append(f"| {model} | {s['passed']}/{s['runs']} | " + " | ".join(per) +
                     f" | {s['median_seconds']} s | {s['mean_steps']} | {s['tokens_per_second']} "
                     f"| {s['edit_failures']} | {s['undone_edits']} | {s['rewrites']} | {s['invalid_calls']} "
                     f"| {s['loops']} | {s['repeats']} | {s['timeouts']} "
                     f"| {_gb(s['peak_memory_gb'])} |")
    task_tier = {r.task: r.tier for r in results}
    tasks = sorted(task_tier, key=lambda t: (task_tier[t], t))
    model_names = list(summary)
    lines += ["", "| Task | Tier | " + " | ".join(model_names) + " |", "|---|---|" + "---|" * len(model_names)]
    for t in tasks:
        cells = []
        for m in model_names:
            rs = [r for r in results if r.task == t and r.model == m]
            cells.append(" ".join(("✓" if r.passed else "✗") + f" {r.seconds:.0f}s" for r in rs) or "–")
        lines.append(f"| {t} | {task_tier[t] or '–'} | " + " | ".join(cells) + " |")
    lines += _optional_tools(results)
    lines += _quality(results)
    lines += _sessions(results)
    lines += _by_seed(results)
    lines += _triage(results)
    return "\n".join(lines) + "\n"


def _optional_tools(results: list[EvalResult]) -> list[str]:
    """How much each model used the optional tools it was offered; nothing when none was."""
    rows = []
    for model in dict.fromkeys(r.model for r in results):
        for tool in OPTIONAL_TOOLS:
            rs = [r for r in results if r.model == model and tool in r.optional_tools]
            if rs:
                used = [r for r in rs if r.optional_tools[tool][0]]
                rows.append(f"| {model} | {tool} | {len(used)}/{len(rs)} | {sum(r.passed for r in used)}/{len(used)} "
                            f"| {sum(r.optional_tools[tool][0] for r in used)} "
                            f"| {sum(r.optional_tools[tool][1] for r in used)} |")
    if not rows:
        return []
    return ["", "**Optional tools** (`--tools`).", "",
            "| Model | Tool | Runs that used it | Of those, passed | Calls | Failed calls |",
            "|---|---|---|---|---|---|", *rows]


def _quality(results: list[EvalResult]) -> list[str]:
    """Change size and habits per model, from heuristics; shown once runs record them."""
    if not any(r.largest_prompt or r.lines_changed or r.ran_tests for r in results):
        return []
    lines = ["", "**Change size and habits.** Heuristics from the working copy and the commands run, not a review: "
             "lines are added plus removed against the starting files; tests are recognised by path and command.",
             "", "| Model | Passed runs: median lines (reference) | Extra files | Tests edited | Ran tests "
             "| Largest prompt |", "|---|---|---|---|---|---|"]
    for model in dict.fromkeys(r.model for r in results):
        rs = [r for r in results if r.model == model]
        ok = [r for r in rs if r.passed]
        med = f"{_median([r.lines_changed for r in ok]):.0f} ({_median([r.reference_lines for r in ok]):.0f})" \
            if ok else "–"
        n = len(rs)
        lines.append(f"| {model} | {med} | {sum(bool(r.extra_files) for r in rs)}/{n} "
                     f"| {sum(bool(r.tests_edited) for r in rs)}/{n} | {sum(r.ran_tests for r in rs)}/{n} "
                     f"| {max(r.largest_prompt for r in rs):,} tokens |")
    return lines


def _sessions(results: list[EvalResult]) -> list[str]:
    """Sessions request by request: what passed, what the recall requests did, and what fitting the
    context cost (trims, summaries, step-downs)."""
    runs = [r for r in results if r.turns]
    if not runs:
        return []
    lines = ["", "**Sessions.** Each request's own check ran after it, on a copy; \"Final\" is check.sh on the "
             "last state. Recall requests only make sense with the earlier conversation. \"Own tests\" "
             "counts requests whose own tests passed even if the project's tests failed (a bug left by an "
             "earlier request fails every later check).",
             "", "| Model | Requests passed | Own tests passed | Recall passed | Final passed | Median session "
             "| Trims | Summaries | Step-downs | Largest prompt |", "|---|---|---|---|---|---|---|---|---|---|"]
    for model in dict.fromkeys(r.model for r in runs):
        rs = [r for r in runs if r.model == model]
        turns = [t for r in rs for t in r.turns]
        recall = [t for t in turns if t["recall"]]
        lines.append(f"| {model} | {sum(t['passed'] for t in turns)}/{len(turns)} | {_own(turns)} "
                     f"| {_frac((sum(t['passed'] for t in recall), len(recall)) if recall else None)} "
                     f"| {sum(r.passed for r in rs)}/{len(rs)} | {_median([r.seconds for r in rs]) / 60:.0f} min "
                     f"| {sum(r.trims for r in rs)} | {sum(r.summaries for r in rs)} "
                     f"| {sum(r.memory_stepdowns for r in rs)} "
                     f"| {max(r.largest_prompt for r in rs):,} tokens |")
    lines += ["", "| Session | Model | Seed | Requests (✓ passed, ◐ own tests only, ✗ failed, R recall) | Final |",
              "|---|---|---|---|---|"]
    for r in runs:
        marks = " ".join(("✓" if t["passed"] else "◐" if t.get("own_tests_passed") else "✗")
                         + ("R" if t["recall"] else "") for t in r.turns)
        lines.append(f"| {r.task} | {r.model} | {r.seed if r.seed is not None else '–'} | {marks} "
                     f"| {'✓' if r.passed else '✗'} |")
    return lines


def _own(turns: list[dict[str, Any]]) -> str:
    """Requests whose own tests passed, or – for results recorded before they were checked apart."""
    if any("own_tests_passed" not in t for t in turns):
        return "–"
    return f"{sum(t['own_tests_passed'] for t in turns)}/{len(turns)}"


def _by_seed(results: list[EvalResult]) -> list[str]:
    """Passes per tier for each seed: the spread between seeds is the run-to-run noise."""
    seeds = sorted({r.seed for r in results if r.seed is not None})
    if len(seeds) < 2:
        return []
    lines = ["", "**By seed.** The spread between seeds is run-to-run noise: a change smaller than it "
             "is not evidence.", "",
             "| Model | Tier | " + " | ".join(f"seed {s}" for s in seeds) + " | Spread |",
             "|---|---|" + "---|" * len(seeds) + "---|"]
    for model in dict.fromkeys(r.model for r in results):
        rs = [r for r in results if r.model == model]
        for tier in [*sorted({r.tier for r in rs}), None]:
            cells, passes = [], []
            for seed in seeds:
                sel = [r for r in rs if r.seed == seed and (tier is None or r.tier == tier)]
                if sel:
                    passes.append(sum(r.passed for r in sel))
                    cells.append(f"{passes[-1]}/{len(sel)}")
                else:
                    cells.append("–")
            if len(passes) < 2 and tier is not None:
                continue
            label = "all" if tier is None else (tier or "–")
            lines.append(f"| {model} | {label} | " + " | ".join(cells) + f" | {max(passes) - min(passes)} |")
    return lines


def _check_gist(output: str) -> str:
    """The most telling line of a failed check: the assertion or error, else its last line."""
    lines = [x.strip() for x in output.splitlines() if x.strip()]
    for x in lines:
        if re.match(r"^(\w+\.)*\w*(Error|Exception)\b", x) and not x.startswith("Traceback"):
            return x[:140]
    return lines[-1][:140] if lines else ""


def _signals(r: EvalResult) -> str:
    out = [f"{r.steps} steps"]
    for n, what in ((r.edit_failures, "failed edit"), (r.undone_edits, "undone edit"), (r.rewrites, "rewrite"),
                    (r.invalid_calls, "invalid call"), (r.loops, "loop"), (r.repeats, "repeat"),
                    (r.memory_stepdowns, "memory step-down")):
        if n:
            out.append(f"{n} {what}{'s' if n > 1 else ''}")
    if r.missed:
        out.append("didn't change " + ", ".join(r.missed[:3]) + (" …" if len(r.missed) > 3 else ""))
    if not r.changed and r.category in ("code_edit", "debug"):
        out.append("changed nothing")
    return "; ".join(out)


def _triage(results: list[EvalResult]) -> list[str]:
    failed = [r for r in results if not r.passed]
    if not failed:
        return []
    lines = ["", "**Failed runs.** A starting point for reading the transcripts, not a diagnosis.", "",
             "| Task | Tier | Model | Seed | Ended | Signals | Check says |", "|---|---|---|---|---|---|---|"]
    for r in sorted(failed, key=lambda r: (r.tier, r.task, r.model, r.seed or 0)):
        ended = r.reason + (f": {r.error[:60]}" if r.error else "")
        gist = _check_gist(r.check_output).replace("|", "\\|")
        lines.append(f"| {r.task} | {r.tier or '–'} | {r.model} | {r.seed if r.seed is not None else '–'} "
                     f"| {ended.replace('|', '/')} | {_signals(r)} | {gist} |")
    return lines


def compare_markdown(before: list[EvalResult], after: list[EvalResult]) -> str:
    """Passes before and after a change, on the runs both have (same model, task and seed)."""
    def key(r: EvalResult) -> tuple[str, str, int]:
        return (r.model, r.task, r.seed if r.seed is not None else r.trial)
    old = {key(r): r for r in before}
    new = {key(r): r for r in after}
    both = sorted(old.keys() & new.keys())
    if not both:
        return "No runs in common: compare runs of the same models, tasks and seeds.\n"
    tier = {k: new[k].tier or old[k].tier for k in both}
    lines = ["| Model | Tier | Before | After | Change |", "|---|---|---|---|---|"]
    for model in dict.fromkeys(k[0] for k in both):
        ks = [k for k in both if k[0] == model]
        for t in [*sorted({tier[k] for k in ks}), None]:
            sel = [k for k in ks if t is None or tier[k] == t]
            b, a = sum(old[k].passed for k in sel), sum(new[k].passed for k in sel)
            label = "**all**" if t is None else (t or "–")
            lines.append(f"| {model} | {label} | {b}/{len(sel)} | {a}/{len(sel)} | {a - b:+d} |")
    per_task: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for k in both:
        c = per_task[(k[0], k[1])]
        c[0] += old[k].passed
        c[1] += new[k].passed
        c[2] += 1
    changed = [(m, t, c) for (m, t), c in per_task.items() if c[0] != c[1]]
    lines += ["", "| Task | Model | Before | After |", "|---|---|---|---|"]
    for m, t, (b, a, n) in sorted(changed, key=lambda x: (x[2][1] - x[2][0], x[1])):
        lines.append(f"| {t} | {m} | {b}/{n} | {a}/{n} |")
    if not changed:
        lines.append("| (no task changed) | | | |")
    skipped = len(old) + len(new) - 2 * len(both)
    if skipped:
        lines += ["", f"{skipped} run(s) appear in only one of the two and aren't compared."]
    return "\n".join(lines) + "\n"


def roles_toml(results: list[EvalResult]) -> str:
    roles = suggest_roles(results)
    body = "\n".join(f"{cat} = [{', '.join(json.dumps(m) for m in ms)}]" for cat, ms in roles.items())
    return f"[router.roles]\n{body}\n"
