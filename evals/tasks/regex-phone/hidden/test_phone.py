import unittest

from validate import is_phone, is_zip


class TestPhone(unittest.TestCase):
    def test_area_code(self):
        self.assertTrue(is_phone("(555) 555-0199"))
        self.assertTrue(is_phone("(212) 867-5309"))

    def test_local_still_ok(self):
        self.assertTrue(is_phone("555-0199"))

    def test_rejects(self):
        for bad in ["(55) 555-0199", "(555) 555-019", "555-01999", "abc", "(555 555-0199"]:
            self.assertFalse(is_phone(bad), bad)

    def test_zip_unchanged(self):
        self.assertTrue(is_zip("02139"))
        self.assertFalse(is_zip("0213"))
