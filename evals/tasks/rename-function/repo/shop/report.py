from . import pricing


def receipt(items):
    lines = [f"{qty} x {price:.2f}" for price, qty in items]
    lines.append(f"Total: {pricing.calc_total(items):.2f}")
    return "\n".join(lines)
