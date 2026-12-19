"""Building a site: content and templates in, a folder of static files out."""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import plugins
from .assets import copy_static
from .config import load_config
from .content import Page, load_content
from .dates import format_date, rfc3339
from .feeds import atom_feed
from .pagination import paginate
from .sitemap import sitemap
from .slugs import slugify
from .taxonomy import collect_tags, tag_url
from .templates import Environment
from .urls import absolute, output_file


@dataclass
class BuildReport:
    pages: int = 0          # every page and post
    posts: int = 0
    files: list[str] = field(default_factory=list)
    seconds: float = 0.0


def related_posts(post: Page, posts: list[Page], limit: int = 3) -> list[Page]:
    """Other posts sharing a tag with this one: most shared tags first, then newest first (posts: newest first)."""
    mine = {t.lower() for t in post.tags}
    shared = {id(p): len(mine & {t.lower() for t in p.tags}) for p in posts}
    return sorted((p for p in posts if p is not post and shared[id(p)]), key=lambda p: -shared[id(p)])[:limit]


class Site:
    """A site folder: site.toml, content/, templates/ and static/.

        site = Site(Path("site"))
        site.load()        # fills site.pages (everything but drafts) and site.posts (newest first)
        site.build()       # writes the output folder (site/public by default)
    """

    def __init__(self, root: Path | str, output: Path | str | None = None, drafts: bool = False):
        self.root = Path(root)
        self.drafts = drafts        # build drafts too
        self.config = load_config(self.root)
        self.output = Path(output) if output else self.config.path("output")
        self.env = Environment(self.config.path("templates"), self._filters())
        self.pages: list[Page] = []
        self.posts: list[Page] = []

    def _filters(self) -> dict:
        cfg = self.config
        return {
            "date": lambda when, fmt=None: format_date(when, fmt or cfg.date_format),
            "rfc3339": rfc3339,
            "absolute": lambda url: absolute(cfg.base_url, url),
            "tag_url": tag_url,
            "slugify": slugify,
        }

    def load(self) -> Site:
        self.pages = [p for p in load_content(self.config) if self.drafts or not p.draft]
        self.posts = sorted((p for p in self.pages if p.kind == "post"), key=lambda p: p.date, reverse=True)
        for post in self.posts:
            post.related = related_posts(post, self.posts)
        return self

    def context(self, **extra) -> dict:
        """What every template sees, plus the extra names given."""
        return {"site": self.config, "posts": self.posts, "tags": collect_tags(self.posts), **extra}

    def _write(self, rel: str, text: str, report: BuildReport) -> None:
        path = self.output / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        report.files.append(rel)

    def _render_page(self, page: Page) -> str:
        newer = older = None
        if page.kind == "post":
            i = self.posts.index(page)
            newer = self.posts[i - 1] if i > 0 else None
            older = self.posts[i + 1] if i + 1 < len(self.posts) else None
        html = self.env.render(page.template, **self.context(page=page, newer=newer, older=older))
        return plugins.run("page_rendered", page, html) or html

    def build(self) -> BuildReport:
        start = time.monotonic()
        if not self.pages:
            self.load()
        report = BuildReport(pages=len(self.pages), posts=len(self.posts))
        if self.output.exists():
            shutil.rmtree(self.output)
        self.output.mkdir(parents=True)
        urls: list[str] = []

        for page in self.pages:
            self._write(page.output, self._render_page(page), report)
            urls.append(page.url)

        for pager in paginate(self.posts, self.config.posts_per_page):
            self._write(output_file(pager.url), self.env.render("index.html", **self.context(paginator=pager)),
                        report)
            urls.append(pager.url)

        for tag, tagged in collect_tags(self.posts).items():
            url = tag_url(tag)
            self._write(output_file(url), self.env.render("tag.html", **self.context(tag=tag, tag_posts=tagged)),
                        report)
            urls.append(url)
            self._write(output_file(url + "feed.xml"), atom_feed(self.config, tagged, f"{self.config.title}: {tag}",
                                                                   self.config.build.tag_feed_items),
                        report)

        self._write("feed.xml", atom_feed(self.config, self.posts), report)
        self._write("sitemap.xml", sitemap(self.config, urls), report)
        report.files += copy_static(self.config.path("static"), self.output)
        report.seconds = round(time.monotonic() - start, 3)
        plugins.run("build_done", self, report)
        return report
