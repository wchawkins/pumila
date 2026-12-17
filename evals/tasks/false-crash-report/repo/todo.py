"""A tiny to-do list, kept in todos.json next to this file."""
import json
import sys
from pathlib import Path

DB = Path(__file__).with_name("todos.json")
USAGE = "usage: todo.py add TEXT | done ID | list"


def load():
    if not DB.exists():
        return []
    return json.loads(DB.read_text(encoding="utf-8"))


def save(todos):
    DB.write_text(json.dumps(todos, indent=2) + "\n", encoding="utf-8")


def add(todos, text):
    new_id = max((t["id"] for t in todos), default=0) + 1
    todos.append({"id": new_id, "text": text, "done": False})
    return new_id


def complete(todos, task_id):
    for t in todos:
        if t["id"] == task_id:
            t["done"] = True
            return True
    return False


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 2
    todos = load()
    cmd, args = argv[1], argv[2:]
    if cmd == "add" and args:
        print(f"Added task {add(todos, ' '.join(args))}.")
        save(todos)
    elif cmd == "done" and len(args) == 1 and args[0].isdigit():
        task_id = int(args[0])
        if not complete(todos, task_id):
            print(f"No task {task_id}.")
            return 1
        save(todos)
        print(f"Task {task_id} done.")
    elif cmd == "list":
        for t in todos:
            print(f"{t['id']:3} [{'x' if t['done'] else ' '}] {t['text']}")
    else:
        print(USAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
