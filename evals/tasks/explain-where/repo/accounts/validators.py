import re

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)


def is_valid_email(address):
    return bool(_EMAIL.match(address))


def is_strong_password(password):
    return len(password) >= 12 and any(c.isdigit() for c in password)
