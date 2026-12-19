"""Import expenses from a bank's CSV export: date,amount,category,note,tags (with a header row;
note and tags are optional, and tags are separated by ";")."""
from __future__ import annotations

import csv
import datetime as dt
import io

from .dates import parse_date
from .models import check_category
from .money import AmountError, parse_amount


class CsvError(ValueError):
    pass


def read_csv(text: str) -> list[tuple[dt.date, int, str, str, list[str]]]:
    # Excel and many banks start UTF-8 files with a byte order mark, which would stick to "date".
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff")))
    missing = {"date", "amount", "category"} - set(reader.fieldnames or [])
    if missing:
        raise CsvError(f"the CSV needs these columns: {', '.join(sorted(missing))}")
    rows = []
    for line, row in enumerate(reader, start=2):
        try:
            rows.append((parse_date(row["date"]), parse_amount(row["amount"]), check_category(row["category"]),
                         (row.get("note") or "").strip(),
                         [t for t in (row.get("tags") or "").split(";") if t.strip()]))
        except (ValueError, AmountError) as e:
            raise CsvError(f"line {line}: {e}") from None
    return rows
