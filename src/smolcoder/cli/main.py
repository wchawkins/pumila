"""`smolcoder` command-line entry point."""
from __future__ import annotations

import argparse
import sys
import threading
import webbrowser

from .. import __version__


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from ..server.app import create_app

    url = f"http://{args.host}:{args.port}"
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Refusing to bind to a non-local address: the web UI has no remote access protection.",
              file=sys.stderr)
        return 2
    print(f"smolcoder web UI → {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="smolcoder", description="An on-prem code agent for small local models.")
    p.add_argument("--version", action="version", version=f"smolcoder {__version__}")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("serve", help="start the web UI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    s.set_defaults(func=_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
