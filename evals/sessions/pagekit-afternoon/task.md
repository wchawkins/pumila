I'm writing a post I don't want published yet, site/content/posts/shop-lighting.md, so pagekit needs drafts:

- A post with `draft: true` in its front matter is a draft. A build leaves drafts out entirely: no page of their own, and not on the index, the tag pages, the feed or the sitemap.
- `python3 -m pagekit build --drafts` builds them like any other post.
- `python3 -m pagekit list` still lists drafts, with ` (draft)` after the title: `2024-05-10  Lighting the shop (draft)  [woodwork]`.
- Page objects get a `draft` attribute, True or False.

Keep the tests passing.
