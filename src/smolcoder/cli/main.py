"""`smolcoder` command-line entry point.

  smolcoder                 interactive session in the current folder
  smolcoder run "task"      run one task and exit
  smolcoder serve           web UI
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import threading
import webbrowser
from pathlib import Path

from .. import __version__
from ..core.tools import MODES


def _agent_options(p: argparse.ArgumentParser, sub: bool = False) -> None:
    # On subcommands, SUPPRESS keeps an option given before the subcommand from being reset to None.
    d = argparse.SUPPRESS if sub else None
    p.add_argument("-C", "--cwd", metavar="DIR", default=d, help="project folder (default: current folder)")
    p.add_argument("-m", "--model", default=d,
                   help="Ollama model, or 'auto' to route each task (default from config, else qwen3.5:9b)")
    p.add_argument("--mode", choices=MODES, default=d,
                   help="approvals: read-only | ask (default) | auto-edit | full-auto")
    p.add_argument("--think", action=argparse.BooleanOptionalAction, default=d,
                   help="let the model reason before answering")
    p.add_argument("--num-ctx", type=int, default=d, help="context window in tokens (default 16384)")
    p.add_argument("--max-steps", type=int, default=d, help="maximum tool-call steps per task (default 30)")


def _load(args: argparse.Namespace):
    from rich.console import Console

    from ..core.config import load_config
    from .session import check_workspace

    root = Path(args.cwd or ".").expanduser().resolve()
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        return None
    problem = check_workspace(root)
    if problem:
        print(problem, file=sys.stderr)
        return None
    cfg = load_config(root, {"model": args.model, "mode": args.mode, "think": args.think,
                             "num_ctx": args.num_ctx, "max_steps": args.max_steps})
    if cfg.mode not in MODES:
        print(f"Invalid mode in config: {cfg.mode!r}", file=sys.stderr)
        return None
    return cfg, root, Console(highlight=False)


def _interactive(args: argparse.Namespace) -> int:
    from .session import Session

    loaded = _load(args)
    if not loaded:
        return 2
    cfg, root, console = loaded
    if not sys.stdin.isatty():
        print("The interactive session needs a terminal. Use: smolcoder run \"task\"", file=sys.stderr)
        return 2
    return asyncio.run(Session(cfg, root, console, interactive=True).repl())


def _run(args: argparse.Namespace) -> int:
    from .session import EXIT_CODES, Session

    loaded = _load(args)
    if not loaded:
        return 2
    cfg, root, console = loaded
    task = " ".join(args.task).strip()
    if task == "-":
        task = sys.stdin.read().strip()
    if not task:
        print("No task given.", file=sys.stderr)
        return 2
    interactive = sys.stdin.isatty() and task and args.task != ["-"]
    if not interactive and cfg.mode == "ask":
        console.print("[yellow]› No terminal for approvals: edits and commands will be declined. "
                      "Use --mode auto-edit or --mode full-auto to allow them.[/]")

    async def go() -> int:
        session = Session(cfg, root, console, interactive=bool(interactive))
        reason = await session.run_task(task)
        return EXIT_CODES.get(reason, 1)

    return asyncio.run(go())


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from ..server.app import create_app

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Refusing to bind to a non-local address: the web UI is for this machine only.", file=sys.stderr)
        return 2
    app = create_app()
    url = f"http://{'[::1]' if args.host == '::1' else args.host}:{args.port}/?token={app.state.token}"
    print(f"smolcoder web UI → {url}\n(this link signs your browser in; Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="smolcoder", description="An on-prem code agent for small local models.")
    p.add_argument("--version", action="version", version=f"smolcoder {__version__}")
    _agent_options(p)
    p.set_defaults(func=_interactive)
    sub = p.add_subparsers(dest="command")

    r = sub.add_parser("run", help="run one task and exit")
    r.add_argument("task", nargs="+", help='the task, e.g. "add a --version flag"; use - to read it from stdin')
    _agent_options(r, sub=True)
    r.set_defaults(func=_run)

    s = sub.add_parser("serve", help="start the web UI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    s.set_defaults(func=_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
