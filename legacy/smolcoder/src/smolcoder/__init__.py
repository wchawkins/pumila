"""smolcoder is now pumila (pumila-ai on PyPI). The `smolcoder` command runs pumila."""
from __future__ import annotations

import sys

NOTICE = ("smolcoder is now pumila. This command still works; to get the new name, run "
          "`uv tool install pumila-ai` (or `pipx install pumila-ai`) and use `pumila`.")


def main() -> int | None:
    # Only to a person at a terminal: an editor reads `smolcoder acp`'s stdout as protocol messages.
    if sys.stderr.isatty() and sys.argv[1:2] != ["acp"]:
        print(NOTICE, file=sys.stderr)
    from pumila.cli.main import main as pumila_main
    return pumila_main()
