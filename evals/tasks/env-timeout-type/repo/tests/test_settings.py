import unittest

import settings


class TestSettings(unittest.TestCase):
    def test_default(self):
        self.assertEqual(settings.deadline(100), 130)


if __name__ == "__main__":
    unittest.main()
