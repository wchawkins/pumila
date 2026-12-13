"""Copying the static folder (CSS, images) into the output as is."""
from __future__ import annotations

import shutil
from pathlib import Path


def copy_static(static_dir: Path, output_dir: Path) -> list[str]:
    """Returns the copied files, relative to the output folder."""
    if not static_dir.is_dir():
        return []
    copied = []
    for src in sorted(static_dir.rglob("*")):
        if src.is_file() and not src.name.startswith("."):
            rel = src.relative_to(static_dir)
            dest = output_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            copied.append(rel.as_posix())
    return copied
