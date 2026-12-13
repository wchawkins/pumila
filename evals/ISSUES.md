# Issues

What stops smolcoder from finishing tasks, from the eval ladder and from hands-on use. Each issue says where it was seen and how often. Fixes follow the cycle in [README.md](README.md#measuring-a-change): at most 5 per cycle, each measured on the same seeds.

**Cause classes:** **T**, a tool, guard or runner problem (fixable in code); **P**, a prompt problem (fixable, measured carefully); **M**, the model's ceiling (recorded, not worked on).

## Baseline (2026-12-12)

qwen3.5:9b, thinking off, 16K context. Code: `main`'s agent (the ladder commit `0517898` changes only the eval runner). Tasks: the frozen ladder at `0517898`.

| Tier | Seeds | Passed |
|---|---|---|
| 1 Single spot | 1–3 | 20/21 |
| 2 Find and fix, small project | 1–3 | 25/30 |
| 3 Multi-file, medium project | 1–3 | 8/12 |
| 4 Larger project, or an app from scratch | 1 | 0/3 |
| 5 Long-horizon | 1 | 0/2 |

Results: `evals/results/baseline-t12`, `baseline-t3` and `ladder-validate` (tiers 3–5, seed 1). gemma4 hasn't been run on the ladder yet.

## From the evals

| # | Issue | Class | Evidence | Effort |
|---|---|---|---|---|
| E1 | **Misses exact requirements, then reports success.** It changes a required output format, drops an existing conversion, or calls the spec's example "just illustrative". | P / M | `traceback-keyerror` 0/3, `ledger-budgets` 0/3, `add-version-flag` 1 failure, `pagekit-date-crash` (dropped the post's time). 8 failed runs, the largest group. | M |
| E2 | **Background processes outlive the command.** `python3 -m ledger serve &` keeps running after the run ends and holds port 8000, despite the prompt's "never start servers" rule. | T | `ledger-budgets`: 3 of 3 runs started a server; it was still running hours later, twice. | S |
| E3 | **Step budget spent on manual trial runs.** Up to 25 commands in a 40-step run, poking the CLI by hand instead of finishing the spec. | P / M | `ledger-budgets` hit the step limit 3/3. | M |
| E4 | **Loses track after the context is condensed.** It redoes a fix it already made and undid. | T / M | Tiers 3–5 trim or summarise 2–3 times a run. `ledger-delete-endpoint` seed 1 redid the same routing change after a summary. | L |
| E5 | **Repeats edits that change nothing.** "old_text and new_text are identical" 3 times, with other calls in between, so the repeat guard doesn't fire. | T | `pagekit-reading-time` (ran out of steps). | S |
| E6 | **`cd` into a wrong absolute path.** Commands already run in the project root, but qwen prefixes most of them with `cd <root>` and sometimes gets the path wrong. | T / P | 10 of 327 commands; it derailed `pagekit-reading-time` ("Not a git repository"). 203 more `cd`s were right but unneeded. | S |
| E7 | **Changes its own tests to fit its bugs** instead of fixing the code. | P / M | `habits-cli`, `notes-web-app`. | M |
| E8 | **Reasoning loops on encoding and escaping**, with many `python3 -c` probes. | M | `implement-slugify` timeout (20 commands, Unicode), `regex-phone` 1 failure (an undone edit). | — |
| E9 | **Half-fixes:** removes the symptom but loses data. | M | `pagekit-date-crash`. | — |

Tiers 4–5 mark the ceiling. They improve only as a side effect.

## Hands-on (ranked by the user)

| # | Issue | Class | Notes |
|---|---|---|---|
| H1 | smolcoder can't show the web apps it builds. | T | The `background-servers` branch is held: tiers 1–2 fell from 16/17 to 14/17 with it. It must be measured under the cycle's rules, with gemma included. Related to E2. |
| H2 | Replies are Markdown-heavy. | P | The writing-style rule is held. It counts against the `agent.md` budget. |

Session logs (local only) now record real use, so more hands-on issues will come from them.

## Known before the ladder, not seen this time

- gemma's edit oscillation, plans written without reading the code, and channel-marker leaks. These need a gemma run.
- Prefill takes 23–30% of wall time.
