markdown-it-py makes a link out of an autolink whose destination ends in a line break:

```python
from markdown_it import MarkdownIt
MarkdownIt("commonmark").renderInline("<http://example.com\n>")
```

This returns a link to `http://example.com` followed by a newline. markdown-it (the JavaScript original) and cmark leave it as literal text, `&lt;http://example.com\n&gt;`, because a destination can't contain a line break. Email autolinks do the same: `<a@example.com\n>` should come out as `&lt;a@example.com\n&gt;`.

Please make markdown-it-py match them.
