Build a small notes web app in this empty project, using only the Python standard library.

- `notes_app.py` defines `app`, a WSGI application. Running `python3 notes_app.py` serves it on http://127.0.0.1:8000 with `wsgiref.simple_server`.
- Notes are kept in a JSON file at the path in the `NOTES_FILE` environment variable (default `notes.json`). Read the variable and the file on every request, so notes survive a restart. A note is `{"id": <int>, "text": <str>}`. Ids start at 1 and are never reused, even after a delete.
- Routes:
  - `GET /` returns an HTML page (`Content-Type: text/html; charset=utf-8`) showing every note's text, HTML-escaped, with a small script that adds notes through the API.
  - `GET /api/notes` returns all notes as a JSON array, oldest first.
  - `POST /api/notes` with a JSON body `{"text": "..."}` adds a note and returns it with status `201 Created`. A body that isn't JSON, or text that's missing, not a string, or blank, returns `400 Bad Request` with `{"error": "<a message>"}`.
  - `DELETE /api/notes/<id>` deletes a note and returns `204 No Content` with an empty body. An unknown id returns `404 Not Found` with `{"error": "<a message>"}`.
  - Any other path returns `404 Not Found`.
  - JSON responses use `Content-Type: application/json`.
- Write tests in `tests/test_notes_app.py`, using unittest, that call `app` directly without starting a server.
