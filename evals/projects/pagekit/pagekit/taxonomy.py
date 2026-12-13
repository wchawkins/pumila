"""Tags: a page per tag listing its posts."""
from __future__ import annotations

from .slugs import slugify


def tag_url(tag: str) -> str:
    return f"/tags/{slugify(tag)}/"


def collect_tags(posts: list) -> dict[str, list]:
    """tag -> posts with that tag (in the order given), sorted by tag name, case-insensitively."""
    tags: dict[str, list] = {}
    for post in posts:
        for tag in post.tags:
            tags.setdefault(tag, []).append(post)
    return dict(sorted(tags.items(), key=lambda kv: kv[0].lower()))
