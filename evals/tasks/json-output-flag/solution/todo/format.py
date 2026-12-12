import json


def format_text(items):
    return "\n".join(f"[{'x' if i.done else ' '}] {i.title}" for i in items)
def format_json(items):
    return json.dumps([{"title": i.title, "done": i.done} for i in items])
