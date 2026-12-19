"""Loading pages and posts from the content folder.

Files under content/posts/ are posts: dated, tagged, listed on the index and in the feed.
Other .md files are pages (content/about.md -> /about/). Files starting with _ are skipped.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from . import frontmatter, log, markdown, plugins
from .config import SiteConfig
from .dates import parse_date
from .errors import BuildError, FrontMatterError
from .html import excerpt
from .slugs import slugify
from .urls import output_file, permalink


@dataclass
class Page:
    source: str                 # path relative to the content folder, e.g. "posts/hello.md"
    kind: str                   # "post" or "page"
    title: str
    slug: str
    url: str
    body: str                   # the Markdown source, without front matter
    content: str = ""           # the body rendered as HTML
    summary: str = ""
    date: dt.datetime | None = None
    tags: list[str] = field(default_factory=list)
    template: str = ""
    meta: dict = field(default_factory=dict)     # all front matter, including keys pagekit doesn't use
    draft: bool = False         # left out of builds unless they ask for drafts
    related: list = field(default_factory=list)  # posts sharing tags with this one (set by Site.load)

    @property
    def output(self) -> str:
        return output_file(self.url)


def _tags(value, name: str) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(t, str) for t in value):
        raise FrontMatterError(f"{name}: tags should be a list like [python, web]")
    return [t.strip() for t in value if t.strip()]


def _is_draft(meta: dict) -> bool:
    """`draft: true`, or `status: draft` as some other generators write it."""
    return meta.get("draft") is True or str(meta.get("status", "")).strip().lower() == "draft"


def load_page(path: Path, config: SiteConfig) -> Page:
    content_dir = config.path("content")
    rel = path.relative_to(content_dir).as_posix()
    meta, body = frontmatter.split(path.read_text(encoding="utf-8"), rel)
    kind = "post" if rel.startswith("posts/") else "page"
    slug = str(meta.get("slug") or slugify(path.stem))
    date = None
    if "date" in meta:
        try:
            date = parse_date(meta["date"])
        except ValueError as e:
            raise FrontMatterError(f"{rel}: {e}") from None
    elif kind == "post":
        # A post without a date gets its file's modification time, so a new draft sorts first.
        date = dt.datetime.fromtimestamp(path.stat().st_mtime).replace(second=0, microsecond=0)
        log.debug(f"{rel} has no date; using {date:%Y-%m-%d %H:%M}")
    url = permalink(config.permalink, slug, date) if kind == "post" else f"/{slug}/"
    page = Page(source=rel, kind=kind, title=str(meta.get("title") or path.stem.replace("-", " ").capitalize()),
                slug=slug, url=url, body=body, date=date, tags=_tags(meta.get("tags"), rel),
                template=str(meta.get("template") or f"{kind}.html"), meta=meta, draft=_is_draft(meta))
    page.content = markdown.render(body)
    page.summary = str(meta.get("summary") or excerpt(page.content, config.build.excerpt_words))
    plugins.run("page_loaded", page, config)
    return page


def load_content(config: SiteConfig) -> list[Page]:
    content_dir = config.path("content")
    if not content_dir.is_dir():
        raise BuildError(f"no content folder at {content_dir}")
    pages = [load_page(p, config) for p in sorted(content_dir.rglob("*.md"))
             if not any(part.startswith("_") for part in p.relative_to(content_dir).parts)]
    seen: dict[str, str] = {}
    for page in pages:
        if page.url in seen:
            raise BuildError(f"{page.source} and {seen[page.url]} both want the URL {page.url}")
        seen[page.url] = page.source
    return pages
