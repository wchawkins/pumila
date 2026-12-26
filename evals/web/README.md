# The web suite

Tasks for the two optional tools, `browser` and `read_web`. They're kept apart from the ladder (`evals/tasks`), whose scores stay comparable with earlier runs.

```bash
# without the tools: only the two tasks that can be done without them
pumila eval --tasks evals/web -m <model> --trials 3 --only reading-list-loading,packing-hide-packed
# with them: all three
pumila eval --tasks evals/web -m <model> --trials 3 --tools browser,read_web
pumila eval --report <with>/results.jsonl --compare <without>/results.jsonl
```

`--compare` covers only the runs both have, so those two tasks. Run the side without the tools first: if a model already passes them all, they can't show that the browser helps it.

To see whether offering the tools costs anything elsewhere, run the ladder the same way: once without `--tools` and once with it, on the same seeds.

| Task | Tool | What it tests |
|---|---|---|
| `reading-list-loading` | `browser` | A page stuck on "Loading…". The reason is in the browser's console, not in the code that looks broken. |
| `packing-hide-packed` | `browser` | A small feature on a page where a common way to hide an item (the `hidden` attribute) doesn't hide it. |
| `tide-format-docs` | `read_web` | A parser for a format described on four linked web pages, one of them for a withdrawn version. |

- **The first two can be done without the browser tool**, so comparing runs with and without it shows whether it helps. The prompts don't mention it.
- **`tide-format-docs` can't be done without `read_web`.** It shows whether a model can use the tool, not whether the tool beats working without it.
- **Three tasks show only large effects.** A difference of one or two runs is noise.

## What's different from the ladder

- **Checks use a real browser.** `check_browser = true` in `meta.toml` says so. They need Playwright (the `browser` extra) and Chrome, also in runs without the tools. `pumila eval` tries to start a browser before the run and stops if it can't. `_page.py` has the helpers.
- **`read_web` never reaches the real web in an eval**, with any task folder. It finds only the task's own pages, in `pages/<host>/<path>.html`. Real pages change, and this repository's hidden tests are on GitHub. The host names end in `.example`, so they can't be real sites.
- **Servers don't use `http.server.HTTPServer`**, which looks up the computer's name when it starts: 35 seconds on some Macs.
