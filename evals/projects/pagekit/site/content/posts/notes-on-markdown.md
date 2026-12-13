---
title: Notes on Markdown
date: 2024-04-11
tags: [writing, web]
summary: The subset of Markdown this site supports, and why it stops there.
---
Markdown has dozens of dialects, and every one adds something: tables, footnotes, task lists. My renderer supports only what my posts use, and that turns out to be a short list.

- Paragraphs, headings and horizontal rules.
- Lists, numbered or not.
- Quotes, code blocks and inline `code`.
- Links, images, **bold** and *italic*.

Everything is escaped before it's formatted, so a stray `<div>` in a post shows up as text instead of breaking the layout. That rules out embedding raw HTML, which I'm fine with.

When I need a table, I'll add tables. Not before.
