import unittest
from pathlib import Path

from tdx import parse

SAMPLE = (Path(__file__).resolve().parent.parent / "samples" / "harbour.tdx").read_text(encoding="utf-8")


class ParseTest(unittest.TestCase):
    def test_sample(self):
        readings = parse(SAMPLE)
        self.assertEqual([r["height_m"] for r in readings], [1.24, -0.085, 1.312, 1.198, None])
        self.assertEqual(readings[0]["time"].isoformat(), "2026-08-13T22:15:00+00:00")

    def test_wrong_version(self):
        with self.assertRaises(ValueError):
            parse(SAMPLE.replace("TDX 2", "TDX 1"))


if __name__ == "__main__":
    unittest.main()
