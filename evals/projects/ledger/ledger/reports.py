"""Monthly summaries."""
from __future__ import annotations

from .dates import month_bounds
from .models import Expense
from .money import format_amount


def monthly_summary(expenses: list[Expense], month: str) -> dict:
    """Totals for one month: {"month", "count", "total", "by_category"}, amounts in cents.
    Categories are ordered by amount, largest first."""
    start, end = month_bounds(month)
    rows = [e for e in expenses if start <= e.date < end]
    by_category: dict[str, int] = {}
    for e in rows:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount
    ordered = dict(sorted(by_category.items(), key=lambda kv: (-kv[1], kv[0])))
    return {"month": month, "count": len(rows), "total": sum(e.amount for e in rows), "by_category": ordered}


def format_summary(summary: dict, symbol: str = "$") -> str:
    n = summary["count"]
    lines = [f"{summary['month']}: {format_amount(summary['total'], symbol)} in {n} expense{'s' if n != 1 else ''}"]
    for category, cents in summary["by_category"].items():
        lines.append(f"  {category}: {format_amount(cents, symbol)}")
    return "\n".join(lines)
