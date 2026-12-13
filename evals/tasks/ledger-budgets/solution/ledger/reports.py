"""Monthly summaries."""
from __future__ import annotations

from .dates import month_bounds
from .models import Expense
from .money import format_amount


def monthly_summary(expenses: list[Expense], month: str, budgets: dict[str, int] | None = None) -> dict:
    """Totals for one month: {"month", "count", "total", "by_category", "budgets"}, amounts in cents.
    Categories are ordered by amount, largest first; budgets by category name."""
    start, end = month_bounds(month)
    rows = [e for e in expenses if start <= e.date < end]
    by_category: dict[str, int] = {}
    for e in rows:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount
    ordered = dict(sorted(by_category.items(), key=lambda kv: (-kv[1], kv[0])))
    budget_rows = {c: {"budget": b, "spent": by_category.get(c, 0), "left": b - by_category.get(c, 0)}
                   for c, b in sorted((budgets or {}).items())}
    return {"month": month, "count": len(rows), "total": sum(e.amount for e in rows), "by_category": ordered,
            "budgets": budget_rows}


def format_summary(summary: dict, symbol: str = "$") -> str:
    n = summary["count"]
    lines = [f"{summary['month']}: {format_amount(summary['total'], symbol)} in {n} expense{'s' if n != 1 else ''}"]
    for category, cents in summary["by_category"].items():
        lines.append(f"  {category}: {format_amount(cents, symbol)}")
    for category, b in summary.get("budgets", {}).items():
        state = f"{format_amount(b['left'], symbol)} left" if b["left"] >= 0 else \
            f"{format_amount(-b['left'], symbol)} over"
        lines.append(f"  {category} budget: {format_amount(b['spent'], symbol)} of "
                     f"{format_amount(b['budget'], symbol)}, {state}")
    return "\n".join(lines)
