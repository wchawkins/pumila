import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import notes


class FirstRunTest(unittest.TestCase):
    def test_list_and_add_without_a_notes_file(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "notes.json"
            with mock.patch.object(notes, "DB", db):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(notes.main(["notes.py", "list"]), 0)
                self.assertEqual(out.getvalue().strip(), "")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(notes.main(["notes.py", "add", "first", "#new"]), 0)
                self.assertEqual(notes.load(), [{"id": 1, "text": "first", "tags": ["new"]}])


if __name__ == "__main__":
    unittest.main()
