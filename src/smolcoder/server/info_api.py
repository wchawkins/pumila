"""Routes that help the web UI explain itself: a folder browser for opening a project, and the
latest release's notes for "What's new".

The folder browser lists folder names only (no files, no contents, hidden folders skipped). A
browser can't hand a page the full path of a folder the user picks, so the server lists them.
Like every route, these sit behind the app's token, Host and Origin checks.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..core.tools.sandbox import too_broad

MAX_DIRS = 500
# Folders kept in sync by a cloud service: they hide and duplicate files under a running program.
SYNCED = ("Mobile Documents", "iCloud Drive", "CloudStorage", "Dropbox", "Google Drive")
PACKAGE_CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"     # copied into the wheel
SOURCE_CHANGELOG = Path(__file__).resolve().parents[3] / "CHANGELOG.md"      # a source checkout


def _private_folder_note() -> str:
    if sys.platform == "darwin":
        return ("Your Mac keeps this folder private from apps started in a terminal. To allow it, turn on "
                "the terminal app under System Settings → Privacy & Security → Files and Folders.")
    return "You don't have permission to read this folder."


def _is_git(p: Path) -> bool:
    try:
        return (p / ".git").exists()
    except OSError:
        return False


def list_dirs(raw: str | None) -> dict:
    if sys.platform == "win32" and raw and raw.replace("/", "\\").startswith("\\\\"):
        # \\server\share: just looking makes Windows contact that machine and offer the user's login.
        raise HTTPException(400, "Network folders can't be browsed. Choose a folder on this computer.")
    p = Path(raw).expanduser() if raw else Path.home()
    if not p.is_absolute():
        raise HTTPException(400, "Use a full path.")
    p = p.resolve()
    if not p.is_dir():
        raise HTTPException(400, f"Not a folder: {p}")
    names: list[str] = []
    error = ""
    at_home = p == Path.home().resolve()
    try:
        with os.scandir(p) as entries:
            for e in entries:
                if e.name.startswith((".", "$")) or (at_home and e.name == "Library"):
                    continue
                try:
                    if e.is_dir():           # follows symlinks: a linked project folder is listed
                        names.append(e.name)
                except OSError:
                    continue
    except PermissionError:
        error = _private_folder_note()
    except OSError:
        error = "Couldn't list this folder."     # no exception text in responses (CodeQL: stack-trace exposure)
    names.sort(key=lambda n: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", n)])   # 2 before 10
    note = ""
    if too_broad(p):
        note = "This is too much for an agent to work in. Choose a project folder inside it."
    elif any(part in SYNCED or part.startswith("OneDrive") for part in p.parts):
        note = ("This folder is kept in sync by a cloud service, which can hide or duplicate files while "
                "the agent works. A folder outside it is safer.")
    crumbs = [{"name": q.name or str(q), "path": str(q)} for q in reversed([p, *p.parents])]
    return {"path": str(p), "parent": None if p.parent == p else str(p.parent), "home": str(Path.home().resolve()),
            "crumbs": crumbs, "can_open": not too_broad(p), "git": _is_git(p), "note": note, "error": error,
            # Not inside home's own folders: on macOS, looking into Documents or Desktop asks the user for
            # permission, several dialogs at once. Opening one of them is the user's own choice.
            "dirs": [{"name": n, "path": str(p / n), "git": not at_home and _is_git(p / n)} for n in names[:MAX_DIRS]],
            "more": max(0, len(names) - MAX_DIRS)}


def latest_release(text: str) -> dict | None:
    """The newest released version's notes (not [Unreleased]): its version, date and sections."""
    m = re.search(r"^## \[(\d[^\]]*)\](?: - (\S+))?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return None
    sections = []
    for title, body in re.findall(r"^### (.+?)\n(.*?)(?=^### |\Z)", m.group(3), re.M | re.S):
        items = [i.strip() for i in re.split(r"^- ", body, flags=re.M) if i.strip()]
        if items:
            sections.append({"title": title.strip(), "items": [" ".join(i.split()) for i in items]})
    return {"version": m.group(1), "date": m.group(2) or "", "sections": sections}


def create_info_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/fs/dirs")
    def dirs(path: str | None = None):
        return list_dirs(path)

    @router.get("/whats-new")
    def whats_new():
        for f in (PACKAGE_CHANGELOG, SOURCE_CHANGELOG):
            if f.is_file():
                notes = latest_release(f.read_text(encoding="utf-8"))
                if notes:
                    return notes
        return {"version": "", "date": "", "sections": []}

    return router
