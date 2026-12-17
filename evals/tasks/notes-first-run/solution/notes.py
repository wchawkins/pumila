"""Quick notes from the command line, kept in notes.json next to this file."""
import json
import sys
from pathlib import Path

DB = Path(__file__).with_name("notes.json")
USAGE = "usage: notes.py add TEXT [#tag ...] | list [#tag]"


def load():
    if not DB.exists():
        return []
    return json.loads(DB.read_text(encoding="utf-8"))


def save(notes):
    DB.write_text(json.dumps(notes, indent=2) + "\n", encoding="utf-8")


def add(notes, words):
    tags = [w[1:] for w in words if w.startswith("#") and len(w) > 1]
    text = " ".join(w for w in words if not w.startswith("#"))
    new_id = max((n["id"] for n in notes), default=0) + 1
    notes.append({"id": new_id, "text": text, "tags": tags})
    return new_id


def matching(notes, tag=None):
    return [n for n in notes if tag is None or tag in n["tags"]]


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 2
    cmd, args = argv[1], argv[2:]
    notes = load()
    if cmd == "add" and args:
        print(f"Added note {add(notes, args)}.")
        save(notes)
    elif cmd == "list" and len(args) <= 1:
        tag = args[0].lstrip("#") if args else None
        for n in matching(notes, tag):
            tags = " ".join("#" + t for t in n["tags"])
            print(f"{n['id']:3}  {n['text']}  {tags}".rstrip())
    else:
        print(USAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
