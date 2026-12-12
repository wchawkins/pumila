import argparse

from . import store
from .format import format_json, format_text


def main(argv=None):
    parser = argparse.ArgumentParser(prog="todo")
    sub = parser.add_subparsers(dest="command", required=True)
    lst = sub.add_parser("list", help="show all items")
    lst.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    if args.command == "list":
        items = store.load()
        print(format_json(items) if args.json else format_text(items))
    return 0
