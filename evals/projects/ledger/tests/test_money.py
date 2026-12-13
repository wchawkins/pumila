import unittest

from ledger.money import AmountError, format_amount, parse_amount


class ParseAmount(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_amount("12.50"), 1250)
        self.assertEqual(parse_amount("12.5"), 1250)
        self.assertEqual(parse_amount("7"), 700)
        self.assertEqual(parse_amount("$3.05"), 305)
        self.assertEqual(parse_amount("1,234.00"), 123400)

    def test_rejects(self):
        for bad in ("", "abc", "12.505", "-3", "0", "1,23"):
            with self.subTest(bad=bad), self.assertRaises(AmountError):
                parse_amount(bad)


class FormatAmount(unittest.TestCase):
    def test_format(self):
        self.assertEqual(format_amount(1250), "$12.50")
        self.assertEqual(format_amount(123400, "€"), "€1,234.00")
        self.assertEqual(format_amount(5), "$0.05")
        self.assertEqual(format_amount(-250), "-$2.50")
