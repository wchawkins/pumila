Show an estimated reading time on each post.

- Give every post a `reading_time` in whole minutes: the number of words in its Markdown body (the text after the front matter, split on whitespace) divided by the words per minute, rounded up, and at least 1. It's an attribute of the post's Page object, so templates can use `page.reading_time`.
- The words per minute come from a new `words_per_minute` setting in the `[build]` table of site.toml, and are 200 when it isn't set. Set it to 180 in site/site.toml.
- In site/templates/post.html, show the reading time right after the post's date, as ` · N min read`.

Build the site with `python3 -m pagekit build` to check it works, and keep the tests passing.
