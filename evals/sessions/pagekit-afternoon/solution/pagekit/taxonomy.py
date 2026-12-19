"""Tags: a page per tag listing its posts."""
from __future__ import annotations

from collections import Counter

from .slugs import slugify


def tag_url(tag: str) -> str:
    return f"/tags/{slugify(tag)}/"


def collect_tags(posts: list) -> dict[str, list]:
    """tag -> posts with that tag (in the order given), sorted by tag name, case-insensitively.

    Tags with the same URL (Python, python) are one tag, named as most of its posts spell it:
    otherwise each would write its own page to the same file, and the last would win."""
    groups: dict[str, list] = {}
    spellings: dict[str, Counter] = {}
    for post in posts:
        for tag in post.tags:
            key = slugify(tag)
            group = groups.setdefault(key, [])
            if not any(p is post for p in group):
                group.append(post)
            spellings.setdefault(key, Counter())[tag] += 1
    tags = {spellings[key].most_common(1)[0][0]: group for key, group in groups.items()}
    return dict(sorted(tags.items(), key=lambda kv: kv[0].lower()))
