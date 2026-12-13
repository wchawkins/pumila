"""A small notes web app: a WSGI app over a JSON file. Run it with python3 notes_app.py."""
import html
import json
import os
from pathlib import Path


def _file() -> Path:
    return Path(os.environ.get("NOTES_FILE") or "notes.json")


def _load() -> dict:
    path = _file()
    if not path.exists():
        return {"next_id": 1, "notes": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save(data: dict) -> None:
    path = _file()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _json(start_response, status, data):
    body = json.dumps(data).encode()
    start_response(status, [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
    return [body]


PAGE = """<!doctype html><title>Notes</title><h1>Notes</h1><ul>{items}</ul>
<form id="add"><input name="text" placeholder="A note"><button>Add</button></form>
<script>
document.getElementById("add").onsubmit = async (e) => {{
  e.preventDefault();
  await fetch("/api/notes", {{method: "POST", headers: {{"Content-Type": "application/json"}},
                             body: JSON.stringify({{text: e.target.text.value}})}});
  location.reload();
}};
</script>"""


def app(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/")
    if path == "/" and method == "GET":
        items = "".join(f"<li>{html.escape(n['text'])}</li>" for n in _load()["notes"])
        body = PAGE.format(items=items).encode()
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body)))])
        return [body]
    if path == "/api/notes" and method == "GET":
        return _json(start_response, "200 OK", _load()["notes"])
    if path == "/api/notes" and method == "POST":
        try:
            size = int(environ.get("CONTENT_LENGTH") or 0)
            data = json.loads(environ["wsgi.input"].read(size) or b"null")
        except ValueError:
            return _json(start_response, "400 Bad Request", {"error": "the body must be JSON"})
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str) or not text.strip():
            return _json(start_response, "400 Bad Request", {"error": "text must be a non-empty string"})
        store = _load()
        note = {"id": store["next_id"], "text": text}
        store["notes"].append(note)
        store["next_id"] += 1
        _save(store)
        return _json(start_response, "201 Created", note)
    if path.startswith("/api/notes/") and method == "DELETE":
        raw = path[len("/api/notes/"):]
        store = _load()
        kept = [n for n in store["notes"] if str(n["id"]) != raw]
        if len(kept) == len(store["notes"]):
            return _json(start_response, "404 Not Found", {"error": f"no note with id {raw}"})
        store["notes"] = kept
        _save(store)
        start_response("204 No Content", [])
        return [b""]
    return _json(start_response, "404 Not Found", {"error": f"no route for {method} {path}"})


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("127.0.0.1", 8000, app) as server:
        print("Serving on http://127.0.0.1:8000")
        server.serve_forever()
