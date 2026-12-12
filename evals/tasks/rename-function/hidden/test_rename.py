import unittest

from shop import pricing
from shop.cart import Cart
from shop.pricing import compute_total
from shop.report import receipt


class TestRename(unittest.TestCase):
    def test_new_name(self):
        self.assertEqual(compute_total([(10.0, 1)], tax_rate=0.5), 15.0)

    def test_old_name_gone(self):
        self.assertFalse(hasattr(pricing, "calc_total"))

    def test_users(self):
        cart = Cart()
        cart.add(5.0, 1)
        self.assertEqual(cart.total(), 5.4)
        self.assertTrue(receipt([(5.0, 1)]).endswith("Total: 5.40"))
