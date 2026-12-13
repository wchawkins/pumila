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

Results: `evals/results/baseline-t12`, `baseline-t3` and `ladder-validate` (tiers 3–5, seed 1). gemma4 was first run on the ladder with cycle 1's fixes (below), so it has no baseline of its own.

## Cycle 1 (2026-12-13)

Approved: E2, E1, E6, E5 and H1. Each fix is on its own branch. The kept fixes were stacked (`fix-cycle-1`) and the full ladder rerun on the baseline's seeds.

| Fix | Issue | Branch | Outcome |
|---|---|---|---|
| 1 | E2 | `fix-background-processes` | **Kept.** A command's process group is killed when the shell exits; the result says if something was left running. No eval run left a server behind (the baseline left several on ports 8000 and 8765). |
| 2 | E1 | `fix-exact-requirements` | **Deferred** after 2 attempts. Targeted check (`traceback-keyerror`, `ledger-budgets`, `add-version-flag`; seeds 1–3): baseline 2/9, attempt 1 ("check the task word for word") 1/9, attempt 2 ("let a test do the comparing") 2/9. qwen reports output it never produced; treated as mostly M. |
| 3 | E6 | `fix-wrong-cd` | **Kept.** A leading `cd` to a missing folder or one outside the root is refused before running, with a hint. Fired 2 times in the regression; no "Not a git repository" derailments. |
| 4 | E5 | `fix-noop-edit-repeats` | **Kept.** From the second no-op edit to the same file, the result tells the model to stop editing it. Escalated 1 time (qwen) and 5 times (gemma). |
| 5 | H1 | `fix-dev-servers` | **Kept.** `run_command` takes `background: true` for servers and watchers (stopped with `/jobs` or on quit); `agent.md` stays within budget (443 words, `main` 444). Targeted check (`implement-slugify`, `json-output-flag`): qwen 4/6 (baseline 5/6), gemma 6/6; the regression settled qwen's dip (`json-output-flag` 3/3). qwen used `background: true` 4 times. |

Fixes 1, 3 and 4 are tool changes with unit tests; their eval evidence is the regression run.

**Regression, qwen3.5:9b** (`evals/results/cycle1-qwen`, same seeds as the baseline):

| Tier | Baseline | Cycle 1 |
|---|---|---|
| 1 | 20/21 | 20/21 |
| 2 | 25/30 | 27/30 |
| 3 | 8/12 | 8/12 |
| 4 | 0/3 | 2/3 |
| 5 | 0/2 | 0/2 |
| Total | 53/68 | 57/68 |

Up: `add-version-flag`, `regex-phone`, `ledger-delete-endpoint` (each 2/3 → 3/3), `pagekit-date-crash` and `pagekit-reading-time` (0/1 → 1/1; one trial each). Down: `ledger-missing-money` 3/3 → 2/3, within the noise. No tier fell, so no bisecting. Still failing: `traceback-keyerror` 0/3 and `ledger-budgets` 0/3 (E1, E3).

**gemma4:12b-it-qat, 1 trial, seed 1** (`evals/results/cycle1-gemma`): tier 1 6/7, tier 2 10/10, tier 3 0/4, tier 4 1/3, tier 5 1/2; 18/26. Five of its 8 failures are timeouts (`ledger-budgets`, `ledger-delete-endpoint`, `ledger-extract-csv`, `notes-web-app`, `pagekit-series`): gemma is slower per step, so the tier 3–5 limits bind it first.

**Still open:** E1 (deferred), E3, E4, E7, H2. E8 and E9 are M.

**Check before 0.2.0** (2026-12-13, `evals/results/pre020-qwen`): tiers 1–2 on `main` after Windows support and the editor adapter, qwen3.5:9b, seeds 1–3: tier 1 21/21, tier 2 26/30, 47/51 in all, the same as cycle 1. Spread between seeds: 1. Only `implement-slugify` (+1) and `add-version-flag` (−1) moved; `traceback-keyerror` still fails 0/3 (E1). An earlier tiers 1–2 check (`xplat-qwen`, 44/51) didn't hold up.

## From the evals

| # | Issue | Class | Evidence | Effort |
|---|---|---|---|---|
| E1 | **Misses exact requirements, then reports success.** It changes a required output format, drops an existing conversion, or calls the spec's example "just illustrative". | P / M | `traceback-keyerror` 0/3, `ledger-budgets` 0/3, `add-version-flag` 1 failure, `pagekit-date-crash` (dropped the post's time). 8 failed runs, the largest group. | M |
| E2 | **Background processes outlive the command.** `python3 -m ledger serve &` keeps running after the run ends and holds port 8000, despite the prompt's "never start servers" rule. **Fixed in cycle 1** (fix 1). | T | `ledger-budgets`: 3 of 3 runs started a server; it was still running hours later, twice. | S |
| E3 | **Step budget spent on manual trial runs.** Up to 25 commands in a 40-step run, poking the CLI by hand instead of finishing the spec. | P / M | `ledger-budgets` hit the step limit 3/3. | M |
| E4 | **Loses track after the context is condensed.** It redoes a fix it already made and undid. | T / M | Tiers 3–5 trim or summarise 2–3 times a run. `ledger-delete-endpoint` seed 1 redid the same routing change after a summary. | L |
| E5 | **Repeats edits that change nothing.** "old_text and new_text are identical" 3 times, with other calls in between, so the repeat guard doesn't fire. **Fixed in cycle 1** (fix 4). | T | `pagekit-reading-time` (ran out of steps). | S |
| E6 | **`cd` into a wrong absolute path.** Commands already run in the project root, but qwen prefixes most of them with `cd <root>` and sometimes gets the path wrong. **Fixed in cycle 1** (fix 3). | T / P | 10 of 327 commands; it derailed `pagekit-reading-time` ("Not a git repository"). 203 more `cd`s were right but unneeded. | S |
| E7 | **Changes its own tests to fit its bugs** instead of fixing the code. | P / M | `habits-cli`, `notes-web-app`. | M |
| E8 | **Reasoning loops on encoding and escaping**, with many `python3 -c` probes. | M | `implement-slugify` timeout (20 commands, Unicode), `regex-phone` 1 failure (an undone edit). | — |
| E9 | **Half-fixes:** removes the symptom but loses data. | M | `pagekit-date-crash`. | — |

Tiers 4–5 mark the ceiling. They improve only as a side effect.

## Hands-on (ranked by the user)

| # | Issue | Class | Notes |
|---|---|---|---|
| H1 | smolcoder can't show the web apps it builds. | T | **Fixed in cycle 1** (fix 5): background jobs. Related to E2. |
| H2 | Replies are Markdown-heavy. | P | The writing-style rule is held. It counts against the `agent.md` budget. |

Session logs (local only) now record real use, so more hands-on issues will come from them.

## Known before the ladder, not seen this time

- gemma's edit oscillation, plans written without reading the code, and channel-marker leaks. These need a gemma run.
- Prefill takes 23–30% of wall time.
