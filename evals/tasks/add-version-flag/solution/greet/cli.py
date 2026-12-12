import argparse

from . import __version__


def build_parser():
    parser = argparse.ArgumentParser(prog="greet", description="Print a greeting.")
    parser.add_argument("--name", default="world", help="who to greet")
    parser.add_argument("--version", action="version", version=f"greet {__version__}")
    parser.add_argument("--shout", action="store_true", help="print in capitals")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    message = f"Hello, {args.name}!"
    if args.shout:
        message = message.upper()
    print(message)
    return 0
