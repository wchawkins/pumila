def normalize_phone(raw, country="1"):
    """Normalize a phone number for storage."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if raw.strip().startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return "+" + country + digits
    return digits
