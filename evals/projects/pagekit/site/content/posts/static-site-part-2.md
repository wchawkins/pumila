---
title: "Building a static site, part 2: templates"
date: 2024-02-17
tags: [python, web]
series: Building a static site
---
A template is HTML with holes in it. The generator fills the holes with values: the post's title, its date, its rendered body. Mine uses two kinds of markers.

Values go in double braces:

```html
<h1>{{ page.title }}</h1>
<time>{{ page.date | date }}</time>
```

Logic goes in brace-percent tags, for loops and conditions:

```html
{% for post in posts %}
  <a href="{{ post.url }}">{{ post.title }}</a>
{% endfor %}
```

## Escaping

The first version printed values as they were, so a post titled `Fish & chips` produced broken HTML. Now every value is escaped unless the template says it's already HTML, with `| safe`. Only the rendered body uses it.

## Errors

The second lesson: when a template asks for a name that doesn't exist, fail loudly and say which template and which line. Silently printing nothing cost me an hour of staring at an empty page.

> A template language should be boring. The interesting part is the content.

Next time: feeds and sitemaps, the parts nobody sees but everybody's software reads.
