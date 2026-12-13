"""Minimal logging: info to stdout, warnings to stderr, debug only with --verbose."""
from __future__ import annotations

import sys

VERBOSE = False


def info(message: str) -> None:
    print(message)


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def debug(message: str) -> None:
    if VERBOSE:
        print(f"debug: {message}", file=sys.stderr)
