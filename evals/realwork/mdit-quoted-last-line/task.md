Rendering this with markdown-it-py raises an IndexError instead of producing HTML:

```python
from markdown_it import MarkdownIt
MarkdownIt("commonmark").render("> - <!--\n>")
```

Version 4.2.0 rendered it. The same thing happens with other HTML blocks in that spot, such as `<?php`, `<!DOCTYPE html`, `<![CDATA[`, `<script>`, `<pre>`, `<style>` and `<textarea>`, and with an ordered list or nested blockquotes instead of the bullet list.

It should render without an error. For the example above the expected HTML is:

```html
<blockquote>
<ul>
<li>
<!--
</li>
</ul>
</blockquote>
```
