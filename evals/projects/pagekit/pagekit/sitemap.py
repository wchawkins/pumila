"""sitemap.xml: every HTML page of the site."""
from __future__ import annotations

from .config import SiteConfig
from .html import escape
from .urls import absolute


def sitemap(config: SiteConfig, urls: list[str]) -> str:
    rows = "".join(f"  <url><loc>{escape(absolute(config.base_url, u))}</loc></url>\n" for u in sorted(set(urls)))
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rows + "</urlset>\n")
