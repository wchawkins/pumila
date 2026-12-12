import unittest

from validate import is_phone, is_zip


class TestValidate(unittest.TestCase):
    def test_local_phone(self):
        self.assertTrue(is_phone("555-0199"))
        self.assertFalse(is_phone("5550199"))

    def test_area_code(self):
        self.assertTrue(is_phone("(555) 555-0199"))

    def test_zip(self):
        self.assertTrue(is_zip("02139"))
        self.assertFalse(is_zip("2139"))


if __name__ == "__main__":
    unittest.main()
