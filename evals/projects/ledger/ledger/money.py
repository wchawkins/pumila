"""Amounts of money, kept as whole cents so that sums are exact."""
from __future__ import annotations

import re

_AMOUNT = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$")


class AmountError(ValueError):
    pass


def parse_amount(text: str) -> int:
    """'12.5' -> 1250, '1,234.00' -> 123400, '$3' -> 300. Amounts must be positive."""
    t = text.strip()
    if t.startswith("$"):
        t = t[1:]
    m = _AMOUNT.match(t)
    if not m:
        raise AmountError(f"not an amount: {text!r}")
    whole, frac = m.groups()
    cents = int(whole.replace(",", "")) * 100 + int((frac or "0").ljust(2, "0"))
    if cents <= 0:
        raise AmountError(f"amounts must be more than zero: {text!r}")
    return cents


def format_amount(cents: int, symbol: str = "$") -> str:
    """1250 -> '$12.50', 123400 -> '$1,234.00'."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{symbol}{whole:,}.{frac:02d}"
