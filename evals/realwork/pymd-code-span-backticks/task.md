Python-Markdown gets code spans wrong when a run of backticks has no closing run of the same length: some inputs lose a code span, others pair the wrong backticks. These should all hold:

```python
import markdown

assert markdown.markdown("``a```b```c") == "<p>``a<code>b</code>c</p>"
assert markdown.markdown("``a```b`") == "<p><code>`a```b</code></p>"
assert markdown.markdown("``a`b```") == "<p><code>`a</code>b```</p>"
assert markdown.markdown("`a`\n\n`bcd") == "<p><code>a</code></p>\n<p>`bcd</p>"
```

It is also very slow on text with many unmatched openings. This should finish quickly:

```python
assert markdown.markdown("\\``" * 20000) == "<p>" + "``" * 20000 + "</p>"
```
