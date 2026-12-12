import unittest

from shipping import Shipping


class TestShipping(unittest.TestCase):
    def test_standard(self):
        self.assertEqual(Shipping().cost(2), 8.0)

    def test_heavy(self):
        self.assertEqual(Shipping().cost(25), 40.0)

    def test_express(self):
        self.assertEqual(Shipping().cost(2, express=True), 23.0)


if __name__ == "__main__":
    unittest.main()
