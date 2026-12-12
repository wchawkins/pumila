import unittest

from app.config import describe, get_port


class TestConfig(unittest.TestCase):
    def test_missing(self):
        self.assertEqual(get_port({}), 8080)
        self.assertEqual(get_port({"server": {}}), 8080)

    def test_present(self):
        self.assertEqual(get_port({"server": {"port": "9000"}}), 9000)

    def test_describe(self):
        self.assertEqual(describe({}), "127.0.0.1:8080")
