import json
import sys

from .config import describe


def main(path):
    with open(path) as f:
        cfg = json.load(f)
    print(f"Listening on {describe(cfg)}")


if __name__ == "__main__":
    main(sys.argv[1])
