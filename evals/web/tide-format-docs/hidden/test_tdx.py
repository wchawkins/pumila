import unittest
from datetime import datetime, timedelta, timezone

from tdx import parse


def report(*records, count=None, checksum=None, head="TDX 2"):
    """A report with a right last line, unless told otherwise."""
    heights = [r.split()[2] for r in records if r.startswith("R ")]
    total = sum(int(h.rstrip("e")) for h in heights if h != "----")
    count = len(heights) if count is None else count
    checksum = total % 97 if checksum is None else checksum
    return "\n".join([head, *records, f"Z {count} {checksum:02d}"]) + "\n"


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


START = ("S HBR +0000", "D 2026-08-14")


class TdxTest(unittest.TestCase):
    def test_sample(self):
        with open("samples/harbour.tdx", encoding="utf-8") as f:
            readings = parse(f.read())
        self.assertEqual([r["station"] for r in readings], ["HBR"] * 3 + ["LGT"] * 2)
        self.assertEqual([r["estimated"] for r in readings], [False, False, True, False, False])
        for got, want in zip([r["height_m"] for r in readings], [1.24, -0.085, 1.312, 1.198], strict=False):
            self.assertAlmostEqual(got, want)
        self.assertIsNone(readings[4]["height_m"])
        self.assertEqual(readings[0]["time"], utc(2026, 8, 13, 22, 15))
        self.assertEqual(readings[0]["time"].utcoffset(), timedelta(0))

    def test_offsets_and_a_date_kept_across_stations(self):
        got = parse(report("S A -0330", "D 2026-08-14", "R 2200 10", "S B +0545", "R 0100 20"))
        self.assertEqual([r["time"] for r in got], [utc(2026, 8, 15, 1, 30), utc(2026, 8, 13, 19, 15)])

    def test_midnight_at_the_end_of_the_day(self):
        self.assertEqual(parse(report(*START, "R 2400 5"))[0]["time"], utc(2026, 8, 15))

    def test_comments_blank_lines_and_unknown_records(self):
        got = parse(report("# hello", "", *START, "Q 7 something new", "R  0100   5"))
        self.assertEqual(len(got), 1)

    def test_a_negative_sum(self):
        self.assertEqual(len(parse(report(*START, "R 0100 -100", checksum=94))), 1)

    def test_rejected(self):
        reading = (*START, "R 0100 500")
        bad = {
            "version 1": report(*reading, head="TDX 1"),
            "a wrong count": report(*reading, count=2),
            "a count without missing readings": report(*reading, "R 0200 ----", count=1),
            "a wrong checksum": report(*reading, checksum=(500 + 1) % 97),
            "no Z": "\n".join(["TDX 2", *reading]),
            "a record after Z": report(*reading) + "D 2026-08-15\n",
            "a reading before S": report("D 2026-08-14", "R 0100 500"),
            "a reading before D": report("S HBR +0000", "R 0100 500"),
        }
        for what, text in bad.items():
            with self.subTest(what), self.assertRaises(ValueError):
                parse(text)
