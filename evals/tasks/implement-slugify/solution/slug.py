"""URL slugs."""
import re
import unicodedata


def slugify(text, max_length=50):
    """Turn text into a URL slug.

    - only lowercase ASCII letters, digits and single hyphens
    - accented letters lose their accents ("Crème" -> "creme")
    - every run of other characters becomes one hyphen
    - no hyphen at the start or end
    - at most max_length characters, cut without leaving a trailing hyphen
    """
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return slug[:max_length].rstrip("-")
