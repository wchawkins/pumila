"""The Atom feed (feed.xml) of the newest posts."""
from __future__ import annotations

from .config import SiteConfig
from .dates import rfc3339
from .html import escape
from .urls import absolute


def atom_feed(config: SiteConfig, posts: list, title: str | None = None, limit: int | None = None) -> str:
    """posts: newest first. Only the first `limit` are included (build.feed_items by default).
    title: the site's by default."""
    items = posts[:config.build.feed_items if limit is None else limit]
    updated = rfc3339(items[0].date) if items else "1970-01-01T00:00:00Z"
    entries = []
    for post in items:
        link = absolute(config.base_url, post.url)
        entries.append(
            "  <entry>\n"
            f"    <title>{escape(post.title)}</title>\n"
            f'    <link href="{escape(link)}"/>\n'
            f"    <id>{escape(link)}</id>\n"
            f"    <updated>{rfc3339(post.date)}</updated>\n"
            f"    <summary>{escape(post.summary)}</summary>\n"
            "  </entry>\n")
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<feed xmlns="http://www.w3.org/2005/Atom">\n'
            f"  <title>{escape(title or config.title)}</title>\n"
            f'  <link href="{escape(config.base_url)}/"/>\n'
            f"  <id>{escape(config.base_url)}/</id>\n"
            f"  <updated>{updated}</updated>\n"
            f"  <author><name>{escape(config.author)}</name></author>\n"
            + "".join(entries) + "</feed>\n")
