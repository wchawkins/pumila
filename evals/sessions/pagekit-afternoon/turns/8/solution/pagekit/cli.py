"""The command line: python3 -m pagekit <command> [--site DIR]."""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path

from . import __version__, log
from .build import Site
from .errors import PagekitError
from .links import check_links
from .slugs import slugify
from .taxonomy import collect_tags


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--site", default="site", help="the site folder (default: site)")
    common.add_argument("-v", "--verbose", action="store_true", help="show debug messages")
    p = argparse.ArgumentParser(prog="pagekit", description="Build a static site from Markdown.")
    p.add_argument("--version", action="version", version=f"pagekit {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", parents=[common], help="build the site")
    b.add_argument("--out", help="output folder (default: the site's build.output)")
    b.add_argument("--drafts", action="store_true", help="build drafts too")
    s = sub.add_parser("serve", parents=[common], help="build, then serve the site on 127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    n = sub.add_parser("new", parents=[common], help="start a new post")
    n.add_argument("title")
    n.add_argument("--tags", default="", help="comma-separated")
    sub.add_parser("list", parents=[common], help="list posts, newest first")
    sub.add_parser("tags", parents=[common], help="list tags with how many posts each has")
    c = sub.add_parser("check", parents=[common], help="build into a temp folder and look for broken links")
    c.add_argument("--drafts", action="store_true", help="check drafts too")
    return p


def _new_post(site_dir: Path, title: str, tags: str) -> Path:
    site = Site(site_dir)
    path = site.config.path("content") / "posts" / f"{slugify(title)}.md"
    if path.exists():
        raise PagekitError(f"{path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    tag_list = ", ".join(t.strip() for t in tags.split(",") if t.strip())
    escaped = title.replace('"', '\\"')
    path.write_text(f'---\ntitle: "{escaped}"\ndate: {dt.datetime.now():%Y-%m-%d %H:%M}\n'
                    f"tags: [{tag_list}]\n---\n\nWrite something.\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log.VERBOSE = args.verbose
    site_dir = Path(args.site)
    try:
        if args.command == "build":
            site = Site(site_dir, args.out, drafts=args.drafts)
            report = site.build()
            pages = report.pages - report.posts
            print(f"Built {report.posts} post{'s' if report.posts != 1 else ''} and {pages} "
                  f"page{'s' if pages != 1 else ''} into {site.output} ({len(report.files)} files, "
                  f"{report.seconds:.2f} s)")
        elif args.command == "serve":
            from .server import serve
            site = Site(site_dir)
            site.build()
            serve(site.output, args.port)
        elif args.command == "new":
            print(f"Created {_new_post(site_dir, args.title, args.tags)}")
        elif args.command == "list":
            site = Site(site_dir, drafts=True).load()
            for post in site.posts:
                tags = f"  [{', '.join(post.tags)}]" if post.tags else ""
                draft = " (draft)" if post.draft else ""
                print(f"{post.date:%Y-%m-%d}  {post.title}{draft}{tags}")
        elif args.command == "tags":
            for tag, posts in collect_tags(Site(site_dir).load().posts).items():
                print(f"{tag} ({len(posts)} post{'s' if len(posts) != 1 else ''})")
        elif args.command == "check":
            with tempfile.TemporaryDirectory() as tmp:
                Site(site_dir, tmp, drafts=args.drafts).build()
                broken = check_links(Path(tmp))
            for link in broken:
                print(f"{link.page}: broken link to {link.target}")
            print(f"{len(broken)} broken link{'s' if len(broken) != 1 else ''}." if broken else "No broken links.")
            return 1 if broken else 0
    except PagekitError as e:
        print(f"pagekit: {e}", file=sys.stderr)
        return 1
    return 0
