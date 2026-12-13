"""URL slugs."""
from __future__ import annotations

import re
import unicodedata


def slugify(text: str) -> str:
    """'Crème Brûlée: a recipe!' -> 'creme-brulee-a-recipe'."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
