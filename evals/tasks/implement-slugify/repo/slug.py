"""URL slugs."""


def slugify(text, max_length=50):
    """Turn text into a URL slug.

    - only lowercase ASCII letters, digits and single hyphens
    - accented letters lose their accents ("Crème" -> "creme")
    - every run of other characters becomes one hyphen
    - no hyphen at the start or end
    - at most max_length characters, cut without leaving a trailing hyphen
    """
    raise NotImplementedError
