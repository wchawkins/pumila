# pagekit

A small static site generator: Markdown posts and pages in, plain HTML out.

```
python3 -m pagekit build             # builds site/ into site/public/
python3 -m pagekit serve             # builds, then serves it on http://127.0.0.1:8000
python3 -m pagekit new "A title" --tags python,web
python3 -m pagekit list              # posts, newest first
python3 -m pagekit check             # looks for broken internal links
```

Every command works on the site in `./site`; `--site DIR` picks another.

## A site

```
site/
  site.toml        [site] title, base_url, author, description, posts_per_page, date_format, permalink
                   [build] output, content, templates, static, feed_items, excerpt_words
  content/         Markdown with front matter; content/posts/*.md are posts, the rest are pages
  templates/       post.html, page.html, index.html, tag.html (+ header.html, footer.html)
  static/          copied into the output as is
```

Front matter keys pagekit uses: `title`, `date` (`2024-05-02` or `2024-05-02 14:30`), `tags`, `slug`,
`summary`, `template`. Other keys are kept in `page.meta` for templates.

## Code

| Module | What it does |
|---|---|
| `build.py` | `Site`: loads content, renders every page, index page, tag page, the feed and the sitemap |
| `content.py` | `Page`, and loading pages and posts from the content folder |
| `config.py` | reading and checking `site.toml` |
| `templates.py` | the template language (`{{ }}`, `{% if %}`, `{% for %}`, `{% include %}`, filters) |
| `markdown.py` | the Markdown renderer |
| `frontmatter.py`, `dates.py`, `slugs.py`, `urls.py`, `html.py` | small helpers |
| `pagination.py`, `taxonomy.py`, `feeds.py`, `sitemap.py`, `links.py`, `assets.py` | one output each |
| `plugins.py` | hooks: `page_loaded`, `page_rendered`, `build_done` |
| `cli.py`, `server.py` | the command line and the dev server |

Tests: `python3 -m unittest discover -s tests -t .`
