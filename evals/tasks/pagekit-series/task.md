Add support for post series. Three posts in site/content/posts already have `series: Building a static site` in their front matter, which pagekit ignores so far.

- Posts with the same `series` value form a series, ordered by date, oldest first.
- Page objects get these attributes, which templates can use: `series` (the series name, or "" for a post outside any series), `series_part` (its 1-based position), `series_total`, and `series_prev` and `series_next` (the neighbouring posts in the series, or None).
- In site/templates/post.html, a post in a series shows `Part N of M in SERIES NAME`, with the series name linking to the series page, plus a link `← Previous: TITLE` to the previous part and `Next: TITLE →` to the next part, when there is one.
- Each series gets a page at the URL /series/SLUG/, where SLUG is `pagekit.slugs.slugify(name)`, so it's written to series/SLUG/index.html. Render it with a new template, site/templates/series.html, which gets `series` (the name) and `posts` (the series' posts, in order). It shows the name in an `<h1>` and links to each post, in order.
- sitemap.xml includes every series page.
- A new command, `python3 -m pagekit series`, prints one line per series, sorted by name, like `Building a static site (3 posts)`.

Keep the tests passing, and check the result with `python3 -m pagekit build` and `python3 -m pagekit check`.
