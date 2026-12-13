"""Expenses as CSV."""
from __future__ import annotations

import csv
import io

from .models import Expense


def to_csv(expenses: list[Expense]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["id", "date", "amount", "category", "note"])
    for e in expenses:
        writer.writerow([e.id, e.date.isoformat(), "%d.%02d" % divmod(e.amount, 100), e.category, e.note])
    return out.getvalue()
