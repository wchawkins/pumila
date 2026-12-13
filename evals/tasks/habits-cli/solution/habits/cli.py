"""python3 -m habits [--today YYYY-MM-DD] COMMAND ..."""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from . import store


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"dates look like 2024-05-03, not {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="habits", description="Track daily habits.")
    p.add_argument("--today", type=_date, help="treat this date as today (YYYY-MM-DD)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("add").add_argument("name")
    done = sub.add_parser("done")
    done.add_argument("name")
    done.add_argument("--date", type=_date)
    sub.add_parser("list")
    sub.add_parser("streak").add_argument("name")
    sub.add_parser("remove").add_argument("name")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    today = args.today or dt.date.today()
    habits = store.load()
    name = getattr(args, "name", None)
    if args.command in ("done", "streak", "remove") and name not in habits:
        print(f"No habit called {name}", file=sys.stderr)
        return 1
    if args.command == "add":
        if name in habits:
            print(f"{name} already exists", file=sys.stderr)
            return 1
        habits[name] = []
        store.save(habits)
        print(f"Added {name}")
    elif args.command == "done":
        day = (args.date or today).isoformat()
        if day not in habits[name]:
            habits[name] = sorted(habits[name] + [day])
            store.save(habits)
        print(f"Marked {name} done for {day}")
    elif args.command == "list":
        if not habits:
            print("No habits yet.")
        for habit in sorted(habits):
            print(f"{habit}: streak {store.streak(habits[habit], today)}")
    elif args.command == "streak":
        print(store.streak(habits[name], today))
    elif args.command == "remove":
        del habits[name]
        store.save(habits)
        print(f"Removed {name}")
    return 0
