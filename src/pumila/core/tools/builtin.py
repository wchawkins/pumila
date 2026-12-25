"""The agent's built-in tools.

Deliberately few, with small schemas and short descriptions: small models
pick the right tool more often from a short list. Every output is trimmed
before it reaches the model.
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..text import truncate_middle
from .base import Tool, ToolContext, ToolOutput, ToolRegistry
from .checkpoint import is_cache
from .edit import EditError, apply_edit, restore_endings, to_lf, unified_diff
from .gitsafe import base_git_args
from .procs import WINDOWS, shell
from .sandbox import SandboxError, Workspace, native_path

READ_MAX_LINES = 250
LIST_MAX_ENTRIES = 300
SEARCH_MAX_MATCHES = 60
REPO_MAP_MAX_CHARS = 8000
MAX_FILE_BYTES = 2_000_000

IGNORED_DIRS = {".git", "node_modules", ".venv", "venv", "env", "__pycache__", ".mypy_cache",
                ".pytest_cache", ".ruff_cache", ".tox", "dist", "build", "target", ".next",
                ".idea", ".vscode", ".gradle", ".cache", "coverage", ".coverage"}


# ---------------------------------------------------------------- helpers

def _read_text(path: Path) -> str:
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise ToolFailure(f"{path.name} is {len(data) // 1024} KB, too large to read whole.")
    if b"\0" in data[:8192]:
        raise ToolFailure(f"{path.name} looks like a binary file.")
    return data.decode("utf-8", errors="replace")


class ToolFailure(Exception):
    pass


def drop_venvs(files: list[Path], base: Path) -> list[Path]:
    """`files` without those in a Python virtual environment below `base`, whatever the folder is called:
    one has a pyvenv.cfg at its top. A venv with another name made up 4546 of the 4563 files
    a user's project listed, and filled searches with hits from site-packages. `base` itself is kept,
    so a venv can still be listed when asked for by name."""
    venvs = {f.parent for f in files if f.name == "pyvenv.cfg" and f.parent != base}
    return [f for f in files if not venvs.intersection(f.parents)] if venvs else files


def _workspace_files(ws: Workspace, sub: Path) -> list[Path]:
    """Files under `sub`, honouring .gitignore when the workspace is a git repo. Virtual environments
    are left out (drop_venvs). In git, untracked files in IGNORED_DIRS are left out too, as in the walk:
    a repo with no .gitignore would otherwise list every `__pycache__/*.pyc` a test run made (H21).
    Tracked files are always listed, since "build" or "env" can hold real code."""
    files: list[Path] = []
    if (ws.root / ".git").exists() and shutil.which("git"):
        try:
            out = subprocess.run(  # noqa: S603 - fixed argv, no shell
                # A relative pathspec: an absolute one must match git's own spelling of the root
                # (Windows short names like RUNNER~1 don't), or git fails and .gitignore is ignored.
                ["git", *base_git_args(), "ls-files", "--cached", "--others", "--exclude-standard",
                 *(f"--exclude={d}/" for d in sorted(IGNORED_DIRS)), "-z", "--",
                 sub.relative_to(ws.root).as_posix() or "."],
                cwd=ws.root, capture_output=True, timeout=20, check=True,
            ).stdout.decode(errors="replace")
            files = [ws.root / p for p in out.split("\0") if p]
            return drop_venvs(sorted(f for f in files if f.is_file() and _inside(ws, f)), sub)
        except (subprocess.SubprocessError, OSError):
            files = []
    for p in sorted(sub.rglob("*")):
        rel_parts = p.relative_to(ws.root).parts
        if any(part in IGNORED_DIRS for part in rel_parts):
            continue
        if p.is_file() and _inside(ws, p):
            files.append(p)
    return drop_venvs(files, sub)


def fingerprint(ws: Workspace) -> dict[str, tuple[int, int]]:
    """Each workspace file's (mtime, size), to tell whether something changed the files (blocking)."""
    stamps = {}
    for p in _workspace_files(ws, ws.root):
        with contextlib.suppress(OSError):
            st = p.stat()
            stamps[ws.rel(p)] = (st.st_mtime_ns, st.st_size)
    return stamps


def _inside(ws: Workspace, p: Path) -> bool:
    """False for symlinks that point outside the workspace."""
    return p.resolve().is_relative_to(ws.root)


def _safe_rel(ws: Workspace, files: list[Path]) -> list[str]:
    out = []
    for f in files:
        rel = f.relative_to(ws.root)
        if not ws.allow_secrets and ws.is_secret(rel):
            continue
        out.append(rel.as_posix())
    return out


# ---------------------------------------------------------------- read_file

async def _read_file(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    path = ctx.workspace.resolve(args["path"])
    if path.is_dir():
        return ToolOutput(False, f"{args['path']} is a directory. Use list_dir.")
    if not path.exists():
        return ToolOutput(False, f"{args['path']} does not exist. Use list_dir or search to find the file.")
    lines = _read_text(path).splitlines()
    total = len(lines)
    start = max(1, int(args.get("start_line") or 1))
    end = int(args.get("end_line") or (start + READ_MAX_LINES - 1))
    end = min(end, total, start + READ_MAX_LINES - 1)
    if total == 0:
        return ToolOutput(True, f"{ctx.workspace.rel(path)} is empty.")
    if start > total:
        return ToolOutput(False, f"start_line {start} is past the end ({total} lines).")
    body = "\n".join(f"{n:>5}| {lines[n - 1]}" for n in range(start, end + 1))
    header = f"{ctx.workspace.rel(path)} (lines {start}-{end} of {total})"
    more = f"\n[{total - end} more lines; read again with start_line={end + 1}]" if end < total else ""
    return ToolOutput(True, f"{header}\n{body}{more}")


READ_FILE = Tool(
    name="read_file",
    description="Read a text file. Returns numbered lines; read large files in ranges.",
    parameters={"type": "object", "properties": {
        "path": {"type": "string", "description": "Path relative to the workspace root"},
        "start_line": {"type": "integer", "minimum": 1, "description": "First line (default 1)"},
        "end_line": {"type": "integer", "minimum": 1,
                     "description": f"Last line (max {READ_MAX_LINES} lines per read)"},
    }, "required": ["path"]},
    risk="read", run=_read_file, summary=lambda a: f"Read {a.get('path')}",
)


# ---------------------------------------------------------------- list_dir

async def _list_dir(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    ws = ctx.workspace
    base = ws.resolve(args.get("path") or ".")
    if not base.is_dir():
        return ToolOutput(False, f"{args.get('path')} is not a directory.")
    depth = min(int(args.get("depth") or 2), 5)
    files = await asyncio.to_thread(_workspace_files, ws, base)
    entries: set[str] = set()
    base_rel = base.relative_to(ws.root)
    for rel in _safe_rel(ws, files):
        parts = Path(rel).relative_to(base_rel).parts if str(base_rel) != "." else Path(rel).parts
        for i in range(1, min(len(parts), depth) + 1):
            is_dir = i < len(parts)
            entries.add("/".join(parts[:i]) + ("/" if is_dir else ""))
    listing = sorted(entries)
    note = ""
    if len(listing) > LIST_MAX_ENTRIES:
        note = f"\n[{len(listing) - LIST_MAX_ENTRIES} more entries; list a subdirectory]"
        listing = listing[:LIST_MAX_ENTRIES]
    title = ws.rel(base)
    return ToolOutput(True, f"{title}/ ({len(files)} files)\n" + "\n".join(listing) + note)


LIST_DIR = Tool(
    name="list_dir",
    description="List files and folders (ignores .gitignore'd and build folders).",
    parameters={"type": "object", "properties": {
        "path": {"type": "string", "description": "Directory relative to the workspace root (default .)"},
        "depth": {"type": "integer", "minimum": 1, "maximum": 5, "description": "How many levels (default 2)"},
    }},
    risk="read", run=_list_dir, summary=lambda a: f"List {a.get('path') or '.'}",
)


# ---------------------------------------------------------------- search

async def _search(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    ws = ctx.workspace
    base = ws.resolve(args.get("path") or ".")
    pattern = args["pattern"]
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return ToolOutput(False, f"Invalid regex: {e}. Escape special characters like ( ) [ ] . *")
    glob = args.get("glob")

    def scan() -> list[str]:
        hits: list[str] = []
        targets = [base] if base.is_file() else _workspace_files(ws, base)
        for f in targets:
            rel = f.relative_to(ws.root)
            if glob and not (rel.match(glob) or Path(rel.name).match(glob)):
                continue
            if not ws.allow_secrets and ws.is_secret(rel):
                continue
            try:
                text = _read_text(f)
            except (ToolFailure, OSError):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{rel.as_posix()}:{n}: {line.strip()[:200]}")
                    if len(hits) > SEARCH_MAX_MATCHES:
                        return hits
        return hits

    hits = await asyncio.to_thread(scan)
    if not hits:
        return ToolOutput(True, f"No matches for /{pattern}/.")
    more = ""
    if len(hits) > SEARCH_MAX_MATCHES:
        hits, more = hits[:SEARCH_MAX_MATCHES], "\n[more matches omitted; narrow the pattern or path]"
    return ToolOutput(True, "\n".join(hits) + more)


SEARCH = Tool(
    name="search",
    description="Search file contents with a regular expression. Returns path:line: text.",
    parameters={"type": "object", "properties": {
        "pattern": {"type": "string", "description": "Python regular expression"},
        "path": {"type": "string", "description": "File or directory to search (default .)"},
        "glob": {"type": "string", "description": "Only files matching this glob, e.g. *.py"},
    }, "required": ["pattern"]},
    risk="read", run=_search, summary=lambda a: f"Search /{a.get('pattern')}/",
)


# ---------------------------------------------------------------- repo_map

_SYMBOL_PATTERNS = {
    (".js", ".jsx", ".ts", ".tsx", ".mjs"): re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\s+\w+|class\s+\w+|"
        r"(?:const|let)\s+\w+\s*=\s*(?:async\s*)?\([^)]*\)\s*=>|interface\s+\w+|type\s+\w+\s*=)"),
    (".go",): re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?\w+|type\s+\w+\s+(?:struct|interface))"),
    (".rs",): re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?(?:fn\s+\w+|struct\s+\w+|enum\s+\w+|trait\s+\w+|impl\b)"),
    (".java", ".kt", ".cs", ".swift"): re.compile(
        r"^\s*(?:public|private|protected|internal|open|override|static|final|\s)*"
        r"(?:class|interface|enum|struct|fun|func|record)\s+\w+"),
    (".rb",): re.compile(r"^\s*(?:class|module|def)\s+[\w.]+"),
    (".c", ".h", ".cpp", ".hpp", ".cc"): re.compile(r"^(?!\s)(?:[\w\*\s]+\s+)?\**\w+\s*\([^;]*$"),
}


def _python_symbols(text: str) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(f"def {node.name}({_args(node)})")
        elif isinstance(node, ast.ClassDef):
            out.append(f"class {node.name}")
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and not (
                        sub.name.startswith("_") and sub.name != "__init__"):
                    out.append(f"  def {sub.name}({_args(sub)})")
    return out


def _args(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    names = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
    if fn.args.vararg:
        names.append("*" + fn.args.vararg.arg)
    if fn.args.kwarg:
        names.append("**" + fn.args.kwarg.arg)
    return ", ".join(names)


def _symbols(path: Path, text: str) -> list[str]:
    if path.suffix == ".py":
        return _python_symbols(text)
    for exts, rx in _SYMBOL_PATTERNS.items():
        if path.suffix in exts:
            return [m.group(0).strip()[:100] for line in text.splitlines() if (m := rx.match(line))][:40]
    return []


def build_repo_map(ws: Workspace, base: Path, max_chars: int = REPO_MAP_MAX_CHARS) -> str:
    files = _workspace_files(ws, base)
    out: list[str] = []
    size = 0
    for rel in _safe_rel(ws, files):
        f = ws.root / rel
        syms: list[str] = []
        try:
            if f.stat().st_size < 400_000:
                syms = _symbols(f, _read_text(f))
        except (ToolFailure, OSError):
            pass
        block = rel + "".join(f"\n  {s}" for s in syms)
        if size + len(block) > max_chars:
            out.append(f"[map truncated: {len(files) - len(out)} more files; map a subdirectory]")
            break
        out.append(block)
        size += len(block) + 1
    return "\n".join(out) if out else "(no files)"


async def _repo_map(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    base = ctx.workspace.resolve(args.get("path") or ".")
    if not base.is_dir():
        return ToolOutput(False, f"{args.get('path')} is not a directory.")
    return ToolOutput(True, await asyncio.to_thread(build_repo_map, ctx.workspace, base))


REPO_MAP = Tool(
    name="repo_map",
    description="Overview of the code: each file with its classes and functions. Use it to find where things are.",
    parameters={"type": "object", "properties": {
        "path": {"type": "string", "description": "Directory to map (default .)"},
    }},
    risk="read", run=_repo_map, summary=lambda a: f"Map {a.get('path') or '.'}",
)


# ---------------------------------------------------------------- edit_file / write_file

def _write_text(path: Path, text: str) -> None:
    """Write exactly these characters: no newline translation (on Windows, text mode turns \n into \r\n)."""
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(text)


async def _plan_edit(args: dict[str, Any], ctx: ToolContext) -> tuple[Path, str, str, str, bool]:
    """The edit on LF text, plus whether to write it back with CRLF endings (see edit.to_lf)."""
    path = ctx.workspace.resolve(args["path"], for_write=True)
    if not path.is_file():
        raise ToolFailure(f"{args['path']} does not exist. Use write_file to create a new file.")
    before, crlf = to_lf(_read_text(path))
    old, new = args["old_text"], args["new_text"]
    if crlf:
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    try:
        res = apply_edit(before, old, new, bool(args.get("replace_all")))
    except EditError as e:
        raise ToolFailure(str(e)) from e
    return path, before, res.new_text, res.note, crlf


async def proposed_change(name: str, args: dict[str, Any], ctx: ToolContext) -> tuple[Path, str | None, str] | None:
    """What an edit_file or write_file call would do: (path, text before or None for a new file, text after),
    in LF endings. For interfaces that show whole-file diffs (the ACP adapter). None for other tools.
    Raises ToolFailure or SandboxError like the tools' own previews."""
    if name == "edit_file":
        path, before, after, _, _ = await _plan_edit(args, ctx)
        return path, before, after
    if name == "write_file":
        path = ctx.workspace.resolve(args["path"], for_write=True)
        before = to_lf(_read_text(path))[0] if path.is_file() else None
        return path, before, args["content"]
    return None


async def _edit_preview(args: dict[str, Any], ctx: ToolContext) -> str:
    path, before, after, _, _ = await _plan_edit(args, ctx)
    return unified_diff(ctx.workspace.rel(path), before, after)


async def _edit_file(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    path, before, after, note, crlf = await _plan_edit(args, ctx)
    _write_text(path, restore_endings(after, crlf))
    rel = ctx.workspace.rel(path)
    diff = truncate_middle(unified_diff(rel, before, after, context=1), max_chars=2500, max_lines=60)
    note = f" (matched loosely: {note}; check the diff)" if note else ""
    return ToolOutput(True, f"Edited {rel}{note}.\n{diff}", changed_files=[rel])


EDIT_FILE = Tool(
    name="edit_file",
    description=("Replace exact text in a file. old_text must match the file exactly (copy it from "
                 "read_file without line numbers) and should match only one place."),
    parameters={"type": "object", "properties": {
        "path": {"type": "string"},
        "old_text": {"type": "string", "description": "Exact existing text, including indentation"},
        "new_text": {"type": "string", "description": "Replacement text"},
        "replace_all": {"type": "boolean", "description": "Replace every match (default false)"},
    }, "required": ["path", "old_text", "new_text"]},
    risk="write", run=_edit_file, summary=lambda a: f"Edit {a.get('path')}", preview=_edit_preview,
)


async def _write_preview(args: dict[str, Any], ctx: ToolContext) -> str:
    path = ctx.workspace.resolve(args["path"], for_write=True)
    before = _read_text(path) if path.is_file() else ""
    return unified_diff(ctx.workspace.rel(path), before, args["content"])


async def _write_file(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    path = ctx.workspace.resolve(args["path"], for_write=True)
    if path.is_dir():
        return ToolOutput(False, f"{args['path']} is a directory.")
    existed = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    content = args["content"]
    # Replacing a CRLF file keeps it CRLF; new files get what the model wrote (LF).
    crlf = existed and path.is_file() and to_lf(_read_text(path))[1]
    _write_text(path, restore_endings(content, crlf))
    rel = ctx.workspace.rel(path)
    verb = "Overwrote" if existed else "Created"
    return ToolOutput(True, f"{verb} {rel} ({len(content.splitlines())} lines).", changed_files=[rel])


WRITE_FILE = Tool(
    name="write_file",
    description="Create a new file, or replace a whole file. For changes to existing files prefer edit_file.",
    parameters={"type": "object", "properties": {
        "path": {"type": "string"},
        "content": {"type": "string", "description": "The complete file content"},
    }, "required": ["path", "content"]},
    risk="write", run=_write_file, summary=lambda a: f"Write {a.get('path')}", preview=_write_preview,
)


# ---------------------------------------------------------------- run_command

BACKGROUND_WAIT = 5.0         # seconds a background command gets to start (less once it prints a URL)


async def _run_command(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    if args.get("background"):
        return await _start_background(args, ctx)
    timeout = min(float(args.get("timeout_seconds") or ctx.command_timeout), 600.0)
    res = await ctx.workspace.run(args["command"], timeout=timeout)
    out = truncate_middle(res.output.strip(), max_chars=6000, max_lines=120) or "(no output)"
    news = ctx.workspace.job_news()              # e.g. a server's traceback after the model curled it
    news = f"\n\n{news}" if news else ""
    if res.timed_out:
        return ToolOutput(False, f"Timed out after {timeout:.0f}s and was stopped. If it's a server or "
                                 f"watcher meant to keep running, use background: true.\n{out}{news}")
    if res.left_running:
        out += ("\n[It left processes running in the background; they were stopped. To keep a server or "
                "watcher running, call run_command with background: true.]")
    return ToolOutput(res.exit_code == 0, f"exit code {res.exit_code}\n{out}{news}")


# A trailing `&` with background: true makes the shell background the server and exit at once, and the
# job's group, server included, is stopped with it (E10: qwen did this in 4 of 6 `ledger-budgets` runs).
_TRAILING_AMPERSAND = re.compile(r"(?<![&>|])&\s*$")


def drop_trailing_ampersand(command: str) -> tuple[str, bool]:
    """The command without a final `&` (not `&&`, nor a redirection like `>&`), and whether one was dropped."""
    stripped = _TRAILING_AMPERSAND.sub("", command).rstrip()
    return (stripped, True) if stripped != command.rstrip() and stripped else (command, False)


async def _start_background(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    wait = min(float(args.get("timeout_seconds") or BACKGROUND_WAIT), 60.0)
    command, dropped = drop_trailing_ampersand(args["command"])
    note = "\n[The trailing & was left out: background: true already keeps it running.]" if dropped else ""
    job, res = await ctx.workspace.start_background(command, wait=wait)
    if res is not None:
        out = truncate_middle(res.output.strip(), max_chars=6000, max_lines=120) or "(no output)"
        return ToolOutput(res.exit_code == 0, f"exit code {res.exit_code} (it ended within {wait:.0f}s, "
                                              f"so it isn't running in the background)\n{out}{note}")
    assert job is not None
    url = job.url()
    out = truncate_middle(job.output().strip(), max_chars=3000, max_lines=40) or "(no output yet)"
    return ToolOutput(True, f"running in the background as job {job.id}" + (f" at {url}" if url else "")
                            + ". It keeps running after this call; later output is added to the results of "
                            f"your next commands.\n{out}{note}")


RUN_COMMAND = Tool(
    name="run_command",
    description=("Run a shell command in the workspace root (tests, linters, git status, builds). Not interactive."
                 + (f" It runs in {shell().label}." if WINDOWS else "")),
    parameters={"type": "object", "properties": {
        "command": {"type": "string"},
        "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600},
        "background": {"type": "boolean", "description": "Keep it running after this call returns, for a dev "
                       "server or watcher the user wants to see or use. Returns once it has started. Bind "
                       "servers to 127.0.0.1, avoid port 5000 (macOS uses it), and tell the user the address."},
    }, "required": ["command"]},
    risk="exec", run=_run_command, summary=lambda a: f"Run: {a.get('command')}",
    preview=lambda a, ctx: _command_preview(a, ctx),
)

# `cd /d C:\x` is cmd's form; Git Bash's paths look like /c/x (see sandbox.native_path).
_LEADING_CD = re.compile(r"""\s*cd\s+(?:/d\s+)?("[^"]*"|'[^']*'|[^\s;&|]+)\s*(?:&&|;|$)""", re.IGNORECASE)


async def _command_preview(args: dict[str, Any], ctx: ToolContext) -> str:
    _check_leading_cd(args.get("command", ""), ctx.workspace.root)
    _check_removals(args.get("command", ""), ctx.workspace)
    command = args.get("command", "")
    if args.get("background"):
        command = drop_trailing_ampersand(command)[0]
    keeps = "\n(keeps running in the background until you stop it with /jobs, or quit)" \
        if args.get("background") else ""
    return f"$ {command}{keeps}"


def _check_leading_cd(command: str, root: Path) -> None:
    """Small models prefix commands with `cd <the project path>` and sometimes get the path wrong,
    then misread the errors that follow. Commands already start in the root: refuse a leading
    cd to an absolute path that is missing or outside the project, before anyone is asked."""
    m = _LEADING_CD.match(command)
    if not m:
        return
    try:
        target = Path(native_path(m.group(1).strip("'\""))).expanduser()
    except SandboxError:
        return                          # not a path the check can judge; the shell will say
    if not target.is_absolute():
        return
    resolved = target.resolve(strict=False)
    if resolved.is_dir() and (resolved == root or resolved.is_relative_to(root)):
        return
    where = "doesn't exist" if not resolved.exists() else "is outside the project"
    raise ToolFailure(f"Not run: {target.as_posix()} {where}. Commands already run in the project root "
                      f"({root.as_posix()}), "
                      "so leave out the cd, or use a path relative to the root.")


MTIME_MARGIN = 2.0                     # seconds; see _check_removals

# Pieces of a shell command: `rm a && b`, `a; rm b`, `a || rm b`, `a | b`.
_COMMAND_PIECES = re.compile(r"&&|\|\||[;|&\n]")
_GLOB = re.compile(r"[*?\[]")


def _removal_targets(command: str) -> tuple[str | None, list[str]]:
    """The folder a leading `cd` moves to (or None), and the operands of each `rm`/`unlink` in the command.
    Only the forms seen in transcripts: a piece that doesn't parse is left to the shell."""
    m = _LEADING_CD.match(command)
    where = m.group(1).strip("'\"") if m else None
    targets: list[str] = []
    for piece in _COMMAND_PIECES.split(command):
        try:
            words = shlex.split(piece, comments=True)
        except ValueError:
            continue
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
            words = words[1:]                 # VAR=value rm …
        if not words or Path(words[0]).name not in ("rm", "unlink"):
            continue
        options = True
        for w in words[1:]:
            if options and w == "--":
                options = False
            elif not (options and w.startswith("-") and w != "-"):
                targets.append(w)
    return where, targets


def _check_removals(command: str, ws: Workspace) -> None:
    """Refuse `rm` of a file that git ignores, that was there before the session and isn't a cache:
    nothing brings it back, not even /undo (its snapshots hold what git would add). Seen in every run of
    `notes-first-run` (H29): qwen reproduced a missing-file crash with `rm notes.json`, the user's notes.
    Files the agent made this session, caches, IGNORED_DIRS (`build/`, `node_modules/`), tracked files
    and untracked ones that git doesn't ignore (undo restores those) may go. Outside git nothing is
    refused yet; `mv` never is (moving a file aside and back is the safe way to test without it)."""
    if not (ws.root / ".git").exists() or not shutil.which("git"):
        return
    where, targets = _removal_targets(command)
    if not targets:
        return
    base = ws.root
    if where:
        with contextlib.suppress(SandboxError):
            d = Path(native_path(where)).expanduser()
            d = (d if d.is_absolute() else ws.root / d).resolve(strict=False)
            if d.is_dir() and (d == ws.root or d.is_relative_to(ws.root)):
                base = d
    rels: list[str] = []
    for t in targets:
        try:
            raw = Path(native_path(t)).expanduser()
        except SandboxError:
            continue
        full = raw if raw.is_absolute() else base / raw
        found = sorted(full.parent.glob(full.name)) if _GLOB.search(full.name) else [full]
        for f in found:
            r = f.resolve(strict=False)
            if r.exists() and r != ws.root and r.is_relative_to(ws.root):
                rels.append(r.relative_to(ws.root).as_posix())
    if not rels:
        return
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", *base_git_args(), "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *rels],
            cwd=ws.root, capture_output=True, timeout=20, check=True,
        ).stdout.decode(errors="replace")
    except (subprocess.SubprocessError, OSError):
        return
    # A margin, since file times are coarser than the clock: Windows stamps a file made right after
    # `started` up to ~16 ms before it (seen in CI), FAT and exFAT in 2-second steps.
    before = ws.started - MTIME_MARGIN
    lost = []
    for rel in (p for p in out.split("\0") if p):
        if is_cache(rel) or any(part in IGNORED_DIRS for part in Path(rel).parts):
            continue
        with contextlib.suppress(OSError):
            if (ws.root / rel).stat().st_mtime < before:
                lost.append(rel)
    if not lost:
        return
    names = ", ".join(lost[:3]) + (f" and {len(lost) - 3} more" if len(lost) > 3 else "")
    first = lost[0]
    is_, was, them = ("is", "was", "it") if len(lost) == 1 else ("are", "were", "them")
    raise ToolFailure(
        f"Not run: {names} {is_} ignored by git and {was} here before this session, so deleting would lose "
        f"{them} for good: /undo can't bring {them} back. "
        f"To test without one, move it aside and back in the same command (mv {first} {first}.bak && …; "
        f"mv {first}.bak {first}), or point the program at another path. If the user wants it deleted, "
        "ask them to do it.")


BUILTIN_TOOLS = [READ_FILE, LIST_DIR, SEARCH, REPO_MAP, EDIT_FILE, WRITE_FILE, RUN_COMMAND]


def default_registry(browser: bool = False, read_web: bool = False) -> ToolRegistry:
    """The built-in tools, plus the optional ones the user switched on: every extra tool costs
    prompt tokens and makes a small model's choice harder."""
    tools = list(BUILTIN_TOOLS)
    if browser:
        from .browser import BROWSER  # these modules import this one
        tools.append(BROWSER)
    if read_web:
        from .web import READ_WEB
        tools.append(READ_WEB)
    return ToolRegistry(tools)


async def run_tool(tool: Tool, args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    """Run a tool, turning expected failures into model-readable error outputs."""
    try:
        return await tool.run(args, ctx)
    except (SandboxError, ToolFailure) as e:
        return ToolOutput(False, str(e))
    except (OSError, UnicodeError, ValueError) as e:
        return ToolOutput(False, f"{type(e).__name__}: {e}")
