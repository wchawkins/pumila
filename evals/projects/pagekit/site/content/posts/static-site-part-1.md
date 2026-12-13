---
title: "Building a static site, part 1: why bother"
date: 2024-02-03
tags: [python, web]
series: Building a static site
---
Every few years I move my notes to a new blogging platform, and every time I lose something: formatting, images, or the posts themselves. This time I want files I own, in a format that will still open in twenty years.

A static site generator fits that. It reads a folder of Markdown files, runs them through templates, and writes plain HTML. There's no database, no server code, and nothing to patch at two in the morning.

## What it has to do

1. Turn Markdown into HTML, with code blocks and links.
2. Put each post into a template with a header and footer.
3. List the posts, newest first, a few to a page.
4. Make a feed, so people can follow along.

## What it doesn't

It won't have comments, search or analytics. Those can come later, or never.

I could use an existing tool, and you probably should. I'm writing my own because I want to understand every line, and because it's a good excuse to practise. The next post covers templates, which turned out to be the most interesting part.
