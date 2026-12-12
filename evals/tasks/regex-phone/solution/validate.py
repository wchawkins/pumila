"""Input validation for the signup form."""
import re

PHONE_RE = re.compile(r"^(\(\d{3}\) )?\d{3}-\d{4}$")
ZIP_RE = re.compile(r"^\d{5}$")


def is_phone(value):
    """True if value looks like a phone number, e.g. 555-0199."""
    return bool(PHONE_RE.match(value.strip()))


def is_zip(value):
    """True for a 5-digit US ZIP code."""
    return bool(ZIP_RE.match(value.strip()))
