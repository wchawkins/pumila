"""Series: posts that share a `series` front matter value, read in date order."""
from __future__ import annotations

from .slugs import slugify


def series_url(name: str) -> str:
    return f"/series/{slugify(name)}/"


def collect_series(posts: list) -> dict[str, list]:
    """name -> its posts, oldest first; sorted by name."""
    groups: dict[str, list] = {}
    for post in posts:
        if post.series:
            groups.setdefault(post.series, []).append(post)
    return {name: sorted(parts, key=lambda p: p.date) for name, parts in sorted(groups.items())}


def link_series(posts: list) -> dict[str, list]:
    """Set each post's series_part, series_total, series_prev and series_next."""
    groups = collect_series(posts)
    for parts in groups.values():
        for i, post in enumerate(parts):
            post.series_part, post.series_total = i + 1, len(parts)
            post.series_prev = parts[i - 1] if i > 0 else None
            post.series_next = parts[i + 1] if i + 1 < len(parts) else None
    return groups
