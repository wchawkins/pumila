"""Checking a built site for internal links that go nowhere."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_REF = re.compile(r'(?:href|src)="([^"#?]*)[^"]*"')


@dataclass
class BrokenLink:
    page: str       # the file with the link, relative to the output folder
    target: str


def _exists(output: Path, target: str) -> bool:
    path = output / target.lstrip("/")
    return path.is_file() or (path / "index.html").is_file()


def check_links(output: Path) -> list[BrokenLink]:
    broken = []
    for page in sorted(output.rglob("*.html")):
        for target in _REF.findall(page.read_text(encoding="utf-8")):
            if target.startswith("/") and not target.startswith("//") and not _exists(output, target):
                broken.append(BrokenLink(page.relative_to(output).as_posix(), target))
    return broken
