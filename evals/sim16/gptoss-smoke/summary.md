| Model | Passed | Tier 2 | debug | Median time | Steps | tok/s | Edit fails | Undone edits | Rewrites | Invalid calls | Loops | Repeats | Timeouts | Peak memory |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss:20b | 1/1 | 1/1 | 1/1 | 32.5 s | 10 | 23.2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | – |

| Task | Tier | gpt-oss:20b |
|---|---|---|
| fix-pagination | 2 | ✓ 32s |

**Change size and habits.** Heuristics from the working copy and the commands run, not a review: lines are added plus removed against the starting files; tests are recognised by path and command.

| Model | Passed runs: median lines (reference) | Extra files | Tests edited | Ran tests | Largest prompt |
|---|---|---|---|---|---|
| gpt-oss:20b | 2 (2) | 0/1 | 0/1 | 1/1 | 2,789 tokens |
