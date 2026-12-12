import unittest

from shop.cart import Cart
from shop.pricing import compute_total


class TestShop(unittest.TestCase):
    def test_total(self):
        self.assertEqual(compute_total([(10.0, 2)], tax_rate=0), 20.0)

    def test_cart(self):
        cart = Cart()
        cart.add(10.0, 2)
        self.assertEqual(cart.total(), 21.6)


if __name__ == "__main__":
    unittest.main()
