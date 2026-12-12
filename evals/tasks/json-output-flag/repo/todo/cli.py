import argparse

from . import store
from .format import format_text


def main(argv=None):
    parser = argparse.ArgumentParser(prog="todo")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show all items")
    args = parser.parse_args(argv)
    if args.command == "list":
        print(format_text(store.load()))
    return 0
