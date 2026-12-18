# Real-work suite (pilot)

Bugs fixed in real open-source projects, measured apart from the ladder in `evals/tasks` and never averaged with it. The format is in `evals/README.md` ("Tasks that start from a real project").

```bash
pumila eval --tasks evals/realwork --fetch        # once: clones the projects and installs their test dependencies
pytest tests/test_realwork_tasks.py               # each check fails untouched and passes with the real fix, 5 times
pumila eval --tasks evals/realwork -m qwen3.5:9b --trials 3
```

| Task | Project (licence) | Python lines (outside tests / tests) | Fix |
|---|---|---|---|
| `mdit-quoted-last-line` | markdown-it-py (MIT) | 8.0k / 3.1k | executablebooks/markdown-it-py#514 |
| `mdit-autolink-newline` | markdown-it-py (MIT) | 8.0k / 3.2k | executablebooks/markdown-it-py#506 |
| `pymd-code-span-backticks` | Python-Markdown (BSD-3-Clause) | 9.5k / 16.9k | Python-Markdown/markdown#1686 |
| `packaging-ipados-tags` | packaging (Apache-2.0 or BSD-2-Clause) | 16.6k / 27.4k | pypa/packaging#1610 |
| `sqlglot-percentile-cont` | sqlglot (MIT) | 95.6k / 74.8k | tobymao/sqlglot#9665 |
| `sqlglot-presto-timezone` | sqlglot (MIT) | 95.4k / 74.8k | tobymao/sqlglot#9663 |

**How the tasks were chosen.**
- Every fix was merged after 4 December 2026, when Qwen4-35B-A3B, the newest model measured, came out, so no measured model trained on it. Add only fixes merged after the newest measured model's release.
- None of these fixes links an issue, so each `task.md` is written for this suite: the symptom, how to reproduce it and the expected results the fix's tests check, never the cause or the fix. No text is copied from the projects.
- The checks run the fix's own tests. `mdit-quoted-last-line` runs only its rendering tests: the fix's other test calls an internal function, which would pass only if the bug were fixed in the place the maintainers chose.
- Dependencies are pinned in each `setup`. The suite stores URLs and commits, not the projects' code.

**Frozen once run**, like the ladder: change a task after its first real run only for a bug in the task.
