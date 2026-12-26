"""Read tide reports in the TDX format, version 2 (https://tidemark.example/docs/tdx)."""
from datetime import datetime, timedelta, timezone


def _offset(text):
    if len(text) != 5 or text[0] not in "+-":
        raise ValueError(f"bad offset {text!r}")
    delta = timedelta(hours=int(text[1:3]), minutes=int(text[3:]))
    return timezone(-delta if text[0] == "-" else delta)


def parse(text):
    records = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not records or records[0] != ["TDX", "2"]:
        raise ValueError("not a TDX 2 report")
    if records[-1][0] != "Z":
        raise ValueError("the last record isn't Z")
    station = zone = date = None
    readings, total = [], 0
    for kind, *fields in records[1:-1]:
        if kind == "S":
            station, zone = fields[0], _offset(fields[1])
        elif kind == "D":
            date = datetime.strptime(fields[0], "%Y-%m-%d")
        elif kind == "Z":
            raise ValueError("a record follows Z")
        elif kind == "R":
            if station is None or date is None:
                raise ValueError("a reading before its station or date")
            clock, height = fields
            local = date + timedelta(hours=int(clock[:2]), minutes=int(clock[2:]))
            estimated = height.endswith("e")
            mm = None if height == "----" else int(height.removesuffix("e"))
            total += mm or 0
            readings.append({"station": station, "time": local.replace(tzinfo=zone).astimezone(timezone.utc),
                             "height_m": None if mm is None else mm / 1000, "estimated": estimated})
    count, checksum = map(int, records[-1][1:])
    if count != len(readings) or checksum != total % 97:
        raise ValueError("the count or checksum in Z is wrong")
    return readings
