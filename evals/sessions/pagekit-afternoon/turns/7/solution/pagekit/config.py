"""site.toml: the [site] table describes the site, [build] says where things are."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from .errors import ConfigError


@dataclass
class BuildSettings:
    output: str = "public"
    content: str = "content"
    templates: str = "templates"
    static: str = "static"
    feed_items: int = 10
    tag_feed_items: int = 5     # the posts in each tag's feed
    excerpt_words: int = 40


@dataclass
class SiteConfig:
    root: Path
    title: str = "My site"
    base_url: str = "http://127.0.0.1:8000"
    author: str = ""
    description: str = ""
    posts_per_page: int = 5
    date_format: str = "{month_name} {day}, {year}"
    permalink: str = "/posts/{slug}/"
    build: BuildSettings = field(default_factory=BuildSettings)
    extra: dict = field(default_factory=dict)      # other [site] keys, for templates (site.extra.x)

    def path(self, name: str) -> Path:
        """The folder a [build] setting names (content, templates, static, output)."""
        return self.root / getattr(self.build, name)


def _typed(table: dict, cls, where: str) -> dict:
    """Check a table's values against a dataclass's field types; unknown keys are an error."""
    known = {f.name: f for f in fields(cls) if f.name not in ("root", "build", "extra")}
    out = {}
    for key, value in table.items():
        if key not in known:
            raise ConfigError(f"site.toml: unknown setting {where}.{key}")
        want = {"int": int, "str": str}.get(str(known[key].type), str)
        if not isinstance(value, want) or isinstance(value, bool):
            raise ConfigError(f"site.toml: {where}.{key} should be a {want.__name__}, not {value!r}")
        out[key] = value
    return out


def load_config(root: Path) -> SiteConfig:
    root = Path(root)
    path = root / "site.toml"
    if not path.is_file():
        raise ConfigError(f"no site.toml in {root}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"site.toml: {e}") from None
    unknown = set(data) - {"site", "build"}
    if unknown:
        raise ConfigError(f"site.toml: unknown table(s): {', '.join(sorted(unknown))}")
    site = dict(data.get("site", {}))
    extra = site.pop("extra", {})
    config = SiteConfig(root=root, **_typed(site, SiteConfig, "site"),
                        build=BuildSettings(**_typed(data.get("build", {}), BuildSettings, "build")), extra=extra)
    config.base_url = config.base_url.rstrip("/")
    if config.posts_per_page < 1:
        raise ConfigError("site.toml: site.posts_per_page must be at least 1")
    return config
