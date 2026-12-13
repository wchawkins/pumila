import io
import json
import os
import tempfile
import unittest
from wsgiref.util import setup_testing_defaults

from notes_app import app


def call(method, path, body=None):
    environ = {}
    setup_testing_defaults(environ)
    data = b"" if body is None else json.dumps(body).encode()
    environ.update({"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(data)),
                    "wsgi.input": io.BytesIO(data)})
    seen = {}
    out = b"".join(app(environ, lambda status, headers: seen.update(status=status)))
    return int(seen["status"].split()[0]), out


class NotesApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["NOTES_FILE"] = os.path.join(self.tmp.name, "notes.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_list_delete(self):
        self.assertEqual(call("POST", "/api/notes", {"text": "hi"}), (201, b'{"id": 1, "text": "hi"}'))
        self.assertEqual(json.loads(call("GET", "/api/notes")[1]), [{"id": 1, "text": "hi"}])
        self.assertEqual(call("DELETE", "/api/notes/1"), (204, b""))
        self.assertEqual(call("DELETE", "/api/notes/1")[0], 404)

    def test_bad_text(self):
        self.assertEqual(call("POST", "/api/notes", {"text": ""})[0], 400)


if __name__ == "__main__":
    unittest.main()
