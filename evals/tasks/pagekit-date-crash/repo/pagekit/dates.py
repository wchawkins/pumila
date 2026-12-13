"""Dates in front matter, and how they're shown."""
from __future__ import annotations

import datetime as dt

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


def parse_date(value) -> dt.datetime:
    """A front matter date: '2024-05-02', '2024-05-02 14:30' (or with a T), or a date/datetime object."""
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    text = str(value).strip()
    for fmt in FORMATS:
        try:
            parsed = dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
        # Posts are listed by day, so the time of day only adds noise.
        return parsed.date() if "%H" in fmt else parsed
    raise ValueError(f"dates look like 2024-05-02 or 2024-05-02 14:30, not {text!r}")


def format_date(when: dt.datetime | None, fmt: str) -> str:
    """Format with {year}, {month} (two digits), {month_name}, {day} and {iso}."""
    if when is None:
        return ""
    return fmt.format(year=when.year, month=f"{when.month:02d}", month_name=MONTHS[when.month - 1],
                      day=when.day, iso=when.date().isoformat())


def rfc3339(when: dt.datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")
