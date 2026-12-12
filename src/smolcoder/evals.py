"""Evals: run the agent on a suite of small tasks and score each one with a check script.

A task is a folder:

    evals/tasks/<id>/
      task.md      the prompt, sent to the agent as written
      meta.toml    category = one of the router's categories; optional timeout (s), max_steps
      check.sh     exit code 0 means pass; runs in the agent's copy of repo/
      repo/        the starting files (no .git: the runner makes a fresh repo)
      hidden/      optional files the agent never sees (e.g. hidden tests)
      solution/    a reference solution: files that replace repo/ files, and ANSWER.md
                   for questions. tests/test_eval_tasks.py checks that every check.sh fails
                   on the untouched repo and passes with the solution.

check.sh runs with these environment variables:
    TASK_DIR     the task folder (for hidden/ and the original repo/)
    ANSWER_FILE  everything the agent wrote as text (for questions)
    PYTHON       the Python running smolcoder
    EVALS_LIB    shell helpers to source (evals/lib.sh), if present

Every run gets a fresh copy of repo/ in a temp folder, full-auto mode and
the same settings for every model, so results compare like with like.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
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

from . import __version__
from .core import prompts as prompts_pkg
from .core.agent import Agent, Event
from .core.config import Config
from .core.llm import OllamaBackend, OllamaError
from .core.models import ModelManager
from .core.router import CATEGORIES
from .core.tools import Workspace, default_registry

CHECK_TIMEOUT = 120.0
# The user's git config may sign commits or run hooks; the fixture repos need neither.
GIT = ["git", "-c", "user.name=smolcoder-eval", "-c", "user.email=eval@localhost",
       "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "init.defaultBranch=main"]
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


def load_task(d: Path) -> EvalTask:
    d = d.resolve()     # check.sh runs in the working copy, so every path it gets must be absolute
    for name in ("task.md", "meta.toml", "check.sh"):
        if not (d / name).is_file():
            raise TaskError(f"{d.name}: missing {name}")
    if not (d / "repo").is_dir():
        raise TaskError(f"{d.name}: missing repo/")
    if (d / "repo" / ".git").exists():
        raise TaskError(f"{d.name}: repo/ must not contain .git")
    copies = sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if _SYNC_COPY.search(p.name))
    if copies:
        raise TaskError(f"{d.name}: looks like sync-conflict copies (e.g. from iCloud); remove them: "
                        + ", ".join(copies[:5]) + (" …" if len(copies) > 5 else ""))
    try:
        meta = tomllib.loads((d / "meta.toml").read_text())
    except tomllib.TOMLDecodeError as e:
        raise TaskError(f"{d.name}: meta.toml: {e}") from e
    category = meta.get("category")
    if category not in CATEGORIES:
        raise TaskError(f"{d.name}: category must be one of {', '.join(CATEGORIES)}")
    prompt = (d / "task.md").read_text().strip()
    if not prompt:
        raise TaskError(f"{d.name}: task.md is empty")
    return EvalTask(d.name, d, prompt, category, float(meta.get("timeout", 300)), int(meta.get("max_steps", 30)))


def load_tasks(root: Path, only: list[str] | None = None) -> list[EvalTask]:
    if not root.is_dir():
        raise TaskError(f"No tasks folder at {root}")
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    if only:
        missing = set(only) - {d.name for d in dirs}
        if missing:
            raise TaskError(f"Unknown task(s): {', '.join(sorted(missing))}")
        dirs = [d for d in dirs if d.name in only]
    if not dirs:
        raise TaskError(f"No tasks in {root}")
    return [load_task(d) for d in dirs]


# ---------------------------------------------------------------- one run

@dataclass
class EvalResult:
    task: str
    category: str
    model: str
    trial: int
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
    edit_failures: int = 0         # edit_file calls whose old_text didn't match
    rewrites: int = 0              # write_file over a file that already existed (often an edit fallback)
    changed: list[str] = field(default_factory=list)
    error: str = ""
    check_output: str = ""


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
                          stdin=subprocess.DEVNULL).stdout


def prepare_workdir(task: EvalTask, work: Path) -> None:
    """A fresh copy of the task's repo/, committed, so checkpoints work and changes can be listed."""
    shutil.copytree(task.dir / "repo", work)
    _git(work, "init", "-q")
    (work / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (work / ".git" / "info" / "exclude").write_text(GIT_EXCLUDE)
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "--allow-empty", "-m", "start")


def changed_files(work: Path) -> list[str]:
    out = _git(work, "status", "--porcelain", "--untracked-files=all")
    return sorted(line[3:] for line in out.splitlines() if line.strip())


def apply_solution(task: EvalTask, work: Path) -> str:
    """Copy the task's reference solution over a working copy. Returns the expected answer text."""
    sol = task.dir / "solution"
    answer = ""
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


def run_check(task: EvalTask, work: Path, answer_file: Path, lib: Path | None) -> tuple[bool, str]:
    env = dict(os.environ, TASK_DIR=str(task.dir), ANSWER_FILE=str(answer_file), PYTHON=sys.executable,
               PYTHONDONTWRITEBYTECODE="1")
    if lib is not None:
        env["EVALS_LIB"] = str(lib)
    try:
        # check.sh comes from the eval suite itself, never from the model.
        p = subprocess.run(["/bin/sh", str(task.dir / "check.sh")], cwd=work, env=env, capture_output=True,  # noqa: S603
                           text=True, timeout=CHECK_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, f"check.sh timed out after {CHECK_TIMEOUT:.0f}s"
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
    agent = Agent(backend, models, Workspace(work), cfg)    # full-auto: nothing waits for approval
    res = EvalResult(task.id, task.category, model, trial)
    answer: list[str] = []
    valid_edits: set[str] = set()
    transcript = Transcript(out_dir / "transcripts" / f"{slug}.jsonl")
    start = time.monotonic()
    gen = agent.run(task.prompt)
    try:
        async with asyncio.timeout(task.timeout):
            async for ev in gen:
                transcript.add(ev)
                _tally(res, ev, answer, task, valid_edits)
    except TimeoutError:
        res.reason = "timeout"
    finally:
        await gen.aclose()
        await agent.workspace.stop_all_jobs()    # a server started by one run mustn't hold a port for the next
        transcript.close()
    res.seconds = round(time.monotonic() - start, 1)
    for key in ("steps", "eval_count", "prompt_eval_count", "invalid_calls", "text_calls", "loops", "repeats"):
        setattr(res, key, int(agent.stats.get(key, 0)))
    for key in ("eval_seconds", "prompt_eval_seconds"):
        setattr(res, key, round(float(agent.stats.get(key, 0.0)), 2))

    answer_file = out_dir / "answers" / f"{slug}.txt"
    answer_file.parent.mkdir(parents=True, exist_ok=True)
    answer_file.write_text("".join(answer).strip() + "\n", encoding="utf-8")
    res.changed = changed_files(work)
    res.passed, res.check_output = await asyncio.to_thread(run_check, task, work, answer_file, lib)
    return res


_EDIT_TOOL = default_registry().get("edit_file")


def _tally(res: EvalResult, ev: Event, answer: list[str], task: EvalTask, valid_edits: set[str]) -> None:
    kind = ev.type
    if kind == "content":
        answer.append(ev.text)  # type: ignore[attr-defined]
    elif kind == "tool_call":
        res.tool_calls += 1
        if answer and not answer[-1].endswith("\n"):
            answer.append("\n")
        path = ev.args.get("path")  # type: ignore[attr-defined]
        if ev.name == "edit_file" and _EDIT_TOOL and _EDIT_TOOL.validate(ev.args) is None:  # type: ignore[attr-defined]
            valid_edits.add(ev.id)  # type: ignore[attr-defined]
        if ev.name == "write_file" and isinstance(path, str) and (task.dir / "repo" / path).is_file():  # type: ignore[attr-defined]
            res.rewrites += 1
    elif kind == "tool_result":
        # Only well-formed edits whose old_text didn't match; malformed calls count as invalid_calls.
        if ev.id in valid_edits and not ev.ok:  # type: ignore[attr-defined]
            res.edit_failures += 1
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


def prompts_fingerprint() -> str:
    """A short hash of every prompt file, so results can be tied to the prompts that produced them."""
    root = Path(prompts_pkg.__file__).parent
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.md")):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:10]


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
                  seed=opts.seed, ollama_host=opts.ollama_host)
    out_dir = out_dir.resolve()   # ANSWER_FILE is read from inside each working copy
    results_file = out_dir / "results.jsonl"
    if results_file.exists() and results_file.stat().st_size:
        raise TaskError(f"{out_dir} already has results; choose another --out")
    out_dir.mkdir(parents=True, exist_ok=True)
    header = {"smolcoder": __version__, "prompts": prompts_fingerprint(), "started": datetime.now().isoformat(),
              "options": asdict(opts), "tasks": [t.id for t in tasks]}
    (out_dir / "run.json").write_text(json.dumps(header, indent=2) + "\n")
    work_root = Path(tempfile.mkdtemp(prefix="smolcoder-eval-"))
    results: list[EvalResult] = []
    for model in opts.models:
        try:
            info = await backend.show(model)
            if "tools" not in (info.get("capabilities") or []):
                say(f"Skipping {model}: it doesn't support tool calling.")
                continue
            say(f"Loading {model}…")
            loaded = await models.activate(model, opts.num_ctx)
            say(f"Loaded {model} in {loaded.get('load_seconds', '?')} s.")
        except OllamaError as e:
            say(f"Skipping {model}: {e.message}")
            continue
        for trial in range(opts.trials):
            for task in tasks:
                res = await run_one(task, model, trial, backend, models, base, work_root, out_dir, lib)
                results.append(res)
                # Rewrite the whole file each time: robust to a sync client replacing it mid-run.
                _write_atomic(results_file, "".join(json.dumps(asdict(r)) + "\n" for r in results))
                on_result(res)
                if res.passed:
                    shutil.rmtree(work_root / f"{task.id}--{model.replace(':', '_').replace('/', '_')}--{trial}",
                                  ignore_errors=True)
    if any(not r.passed for r in results):
        say(f"Working copies of failed runs are in {work_root}")
    else:
        shutil.rmtree(work_root, ignore_errors=True)
    return results


def load_results(path: Path) -> list[EvalResult]:
    names = {f.name for f in fields(EvalResult)}
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            data = json.loads(line)
            out.append(EvalResult(**{k: v for k, v in data.items() if k in names}))
    return out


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
        for r in rs:
            c = cats.setdefault(r.category, [0, 0])
            c[0] += r.passed
            c[1] += 1
        gen_s = sum(r.eval_seconds for r in rs)
        summary[model] = {
            "runs": len(rs),
            "passed": sum(r.passed for r in rs),
            "categories": cats,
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


def report_markdown(results: list[EvalResult]) -> str:
    summary = summarize(results)
    cats = [c for c in CATEGORIES if any(c in s["categories"] for s in summary.values())]
    lines = ["| Model | Passed | " + " | ".join(cats) + " | Median time | Steps | tok/s | Edit fails "
             "| Rewrites | Invalid calls | Loops | Repeats | Timeouts |",
             "|---|---|" + "---|" * len(cats) + "---|---|---|---|---|---|---|---|---|"]
    for model, s in summary.items():
        per = [("{}/{}".format(*s["categories"][c]) if c in s["categories"] else "–") for c in cats]
        lines.append(f"| {model} | {s['passed']}/{s['runs']} | " + " | ".join(per) +
                     f" | {s['median_seconds']} s | {s['mean_steps']} | {s['tokens_per_second']} "
                     f"| {s['edit_failures']} | {s['rewrites']} | {s['invalid_calls']} | {s['loops']} | {s['repeats']} "
                     f"| {s['timeouts']} |")
    tasks = sorted({r.task for r in results})
    model_names = list(summary)
    lines += ["", "| Task | " + " | ".join(model_names) + " |", "|---|" + "---|" * len(model_names)]
    for t in tasks:
        cells = []
        for m in model_names:
            rs = [r for r in results if r.task == t and r.model == m]
            cells.append(" ".join(("✓" if r.passed else "✗") + f" {r.seconds:.0f}s" for r in rs) or "–")
        lines.append(f"| {t} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def roles_toml(results: list[EvalResult]) -> str:
    roles = suggest_roles(results)
    body = "\n".join(f"{cat} = [{', '.join(json.dumps(m) for m in ms)}]" for cat, ms in roles.items())
    return f"[router.roles]\n{body}\n"
