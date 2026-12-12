"""Prices and totals."""

TAX_RATE = 0.08


def compute_total(items, tax_rate=TAX_RATE):
    """Total price of (price, quantity) pairs, including tax, rounded to cents."""
    subtotal = sum(price * qty for price, qty in items)
    return round(subtotal * (1 + tax_rate), 2)
