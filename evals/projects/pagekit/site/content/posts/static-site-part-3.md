---
title: "Building a static site, part 3: feeds and sitemaps"
date: 2024-03-09
tags: [python, web]
series: Building a static site
---
Feeds are how people follow a site without visiting it. An Atom feed is a small XML file listing the newest posts, each with a title, a link, an id and a date. Feed readers check it now and then and show what's new.

The details that matter:

- The id of an entry must never change, or readers show the post again. I use the post's full URL.
- Dates must be in RFC 3339 format, like `2024-03-09T00:00:00Z`.
- Escape everything. A title with an ampersand will break the whole feed, not just one entry.

A sitemap is even simpler: one `<url>` per page, so search engines find pages that nothing links to.

## Checking links

The last piece is a link checker. After a build, it reads every HTML file, collects each `href` and `src` that points inside the site, and checks that a file exists there. It caught three broken links on the first run, all mine.

That's the whole generator. It's about two thousand lines, and I understand all of them, which was the point.
