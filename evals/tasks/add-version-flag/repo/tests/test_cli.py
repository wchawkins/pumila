import contextlib
import io
import unittest

from greet.cli import main


class TestGreet(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(argv))
        return code, out.getvalue()

    def test_default(self):
        self.assertEqual(self.run_cli(), (0, "Hello, world!\n"))

    def test_name_and_shout(self):
        self.assertEqual(self.run_cli("--name", "Bo", "--shout"), (0, "HELLO, BO!\n"))


if __name__ == "__main__":
    unittest.main()
