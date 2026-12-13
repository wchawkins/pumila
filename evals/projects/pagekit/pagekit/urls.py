"""Site URLs (always starting and ending with /) and the files they're written to."""
from __future__ import annotations

import datetime as dt

from .errors import ConfigError


def permalink(pattern: str, slug: str, date: dt.datetime | None) -> str:
    """'/posts/{slug}/' or '/{year}/{month}/{slug}/' -> a URL."""
    values = {"slug": slug, "year": "", "month": ""}
    if date is not None:
        values.update(year=f"{date.year:04d}", month=f"{date.month:02d}")
    try:
        url = pattern.format(**values)
    except KeyError as e:
        raise ConfigError(f"site.toml: permalink can use {{slug}}, {{year}} and {{month}}, not {e}") from None
    url = "/" + "/".join(part for part in url.split("/") if part) + "/"
    return url.replace("//", "/")


def output_file(url: str) -> str:
    """'/posts/hello/' -> 'posts/hello/index.html'; '/feed.xml' -> 'feed.xml'."""
    path = url.strip("/")
    if not path:
        return "index.html"
    return path if "." in path.rsplit("/", 1)[-1] else f"{path}/index.html"


def absolute(base_url: str, url: str) -> str:
    return base_url.rstrip("/") + "/" + url.lstrip("/")
