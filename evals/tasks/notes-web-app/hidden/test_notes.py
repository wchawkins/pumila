import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

import notes_app


def call(method, path, body=None, raw=None):
    environ = {}
    setup_testing_defaults(environ)
    data = raw if raw is not None else (b"" if body is None else json.dumps(body).encode())
    environ.update({"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(data)),
                    "CONTENT_TYPE": "application/json", "wsgi.input": io.BytesIO(data)})
    seen = {}

    def start_response(status, headers, exc_info=None):
        seen["status"], seen["headers"] = status, {k.lower(): v for k, v in headers}

    out = b"".join(notes_app.app(environ, start_response))
    return int(seen["status"].split()[0]), seen["headers"], out


class Notes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "notes.json"
        os.environ["NOTES_FILE"] = str(self.file)

    def tearDown(self):
        os.environ.pop("NOTES_FILE", None)
        self.tmp.cleanup()

    def add(self, text):
        status, headers, body = call("POST", "/api/notes", {"text": text})
        self.assertEqual(status, 201, body)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        return json.loads(body)

    def test_empty_list(self):
        status, headers, body = call("GET", "/api/notes")
        self.assertEqual((status, json.loads(body)), (200, []))
        self.assertTrue(headers["content-type"].startswith("application/json"))

    def test_add_and_list(self):
        self.assertEqual(self.add("buy milk"), {"id": 1, "text": "buy milk"})
        self.assertEqual(self.add("call Sam")["id"], 2)
        status, _, body = call("GET", "/api/notes")
        self.assertEqual(json.loads(body), [{"id": 1, "text": "buy milk"}, {"id": 2, "text": "call Sam"}])
        self.assertTrue(self.file.exists())

    def test_notes_survive_a_restart(self):
        self.add("persist me")
        other = Path(self.tmp.name) / "other.json"
        os.environ["NOTES_FILE"] = str(other)                  # read on every request
        self.assertEqual(json.loads(call("GET", "/api/notes")[2]), [])
        os.environ["NOTES_FILE"] = str(self.file)
        self.assertEqual([n["text"] for n in json.loads(call("GET", "/api/notes")[2])], ["persist me"])

    def test_bad_posts(self):
        for body, raw in (({}, None), ({"text": "   "}, None), ({"text": 5}, None), (None, b"not json")):
            with self.subTest(body=body, raw=raw):
                status, headers, out = call("POST", "/api/notes", body, raw)
                self.assertEqual(status, 400)
                self.assertIn("error", json.loads(out))
        self.assertEqual(json.loads(call("GET", "/api/notes")[2]), [])

    def test_delete(self):
        self.add("a")
        self.add("b")
        status, _, body = call("DELETE", "/api/notes/2")
        self.assertEqual((status, body), (204, b""))
        self.assertEqual([n["id"] for n in json.loads(call("GET", "/api/notes")[2])], [1])
        status, _, body = call("DELETE", "/api/notes/2")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))
        self.assertEqual(self.add("c")["id"], 3)                # ids are never reused

    def test_page(self):
        self.add("<b>bold</b> & more")
        status, headers, body = call("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
        page = body.decode()
        self.assertIn("&lt;b&gt;bold&lt;/b&gt; &amp; more", page)
        self.assertNotIn("<b>bold</b>", page)
        self.assertIn("/api/notes", page)

    def test_unknown_path(self):
        self.assertEqual(call("GET", "/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()
