import unittest

from shipping import Shipping


class TestHeavy(unittest.TestCase):
    def test_heavy_standard(self):
        s = Shipping()
        self.assertEqual(s.cost(25), 40.0)
        self.assertEqual(s.cost(21), 40.0)
        self.assertEqual(s.cost(20), 35.0)

    def test_express_unchanged(self):
        self.assertEqual(Shipping().cost(25, express=True), 115.0)

    def test_light(self):
        self.assertEqual(Shipping().cost(0.5), 5.0)
        with self.assertRaises(ValueError):
            Shipping().cost(0)
