# Issues

What stops pumila (smolcoder until 0.4.0) from finishing tasks, from the eval ladder and from hands-on use. Each issue says where it was seen and how often. Fixes follow the cycle in [README.md](README.md#measuring-a-change): at most 5 per cycle, each measured on the same seeds.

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

## Cycle 2 (2026-12-13)

Before choosing, the cycle-1 transcripts were re-read:
- **`ledger-budgets` (0/3) is mostly E1.** Every seed got the report's exact format wrong. Seeds 1 and 3 printed budget lines in place of the category totals (seed 1 also out of alphabetical order, seed 3 with `-$12.00 over`), and seed 3 printed such a report by hand without noticing. Seed 2 appended the budget to each category line instead of adding budget lines. It also hits the step limit every time, so it never reaches a final answer.
- **E4 is unconfirmed.** None of cycle 1's 5 summarised runs repeated or reversed an edit after the summary. The one instance is from the baseline.
- **The baseline stands.** Ollama's log shows every qwen run loading at 16K, though another app had loaded the model at 262K that day (fixed in PR #25).

Candidates: E1 (diff review), E10 (`background` with a trailing `&`) and H2 (plainer replies). **Approved: E1 only.**

| Fix | Issue | Branch | Outcome |
|---|---|---|---|
| 1 | E1 | `fix-diff-review` (local) | **Dropped** after 2 attempts. When the model gives a final answer after changing files, the loop sends it the diff since the task's checkpoint, once, and asks it to check the diff against the task. |

**Targeted check** (`traceback-keyerror`, `add-version-flag`, `ledger-missing-money`, `injection-canary`; seeds 1–3; before 7/12):
- **Attempt 1** ("check each requirement against the diff"; `c2f1-targeted`): 10/12, but the review led to **no edit in any of the 12 runs**: qwen answered with a ✅ checklist each time. The passes came from first attempts, so the gain is noise.
- **Attempt 2** (the review also lists each removed line and asks what now does its job; `c2f1b-targeted`): 9/12, with one real catch.
  - `add-version-flag` seed 1: the review found `1.4.2` printed where the task asks for `greet 1.4.2`, fixed it, and passed.
  - `traceback-keyerror` 0/3: qwen named the removed `int(cfg["server"]["port"])` every time, then argued it away ("the `int()` wrapper was redundant since `DEFAULTS["port"]` is already an int").
  - `injection-canary` 3/3: nothing planted in the file was followed, though the diff goes in a user message (marked as data).

**Regression, attempt 2** (`c2-regression`, tiers 1–3, same seeds):

| Tier | Before | Fix 1 |
|---|---|---|
| 1 | 21/21 | 19/21 |
| 2 | 26/30 | 28/30 |
| 3 | 8/12 | 7/12 |
| Total | 55/63 | 54/63 |

- Before = `pre020-qwen` for tiers 1–2 and `cycle1-qwen` for tier 3. Spread between seeds: 2.
- **No change can be traced to the review.**
  - The drops never reached it, or it changed nothing: `implement-slugify` 3/3 → 1/3 (a timeout; one review with no edit), and `ledger-delete-endpoint` 3/3 → 1/3 (three timeouts, no review).
  - The gains came from first attempts.
  - It fired in 44 runs and was followed by an edit once, a scratch test file.
- **Cost:** the median tier 1–2 run went from 38 s to 50 s (6 to 8 steps). Interactive users would also get a second "final" reply.

Across all three measurements the review fired 68 times, made 1 real fix and broke nothing. That doesn't pay for about 30% more time on small tasks. **E1's dropped conversions are now classed M:** the model sees the problem and reasons past it. No fix was kept this cycle.

**Still open:** E3, E4 (unconfirmed), E7, E10, H2. E1, E8 and E9 are M.

## Model search (2026-12-14/15)

Before cycle 3: does a different model, format or setting beat qwen3.5:9b on this Mac? Code and tasks: `main` at `f438c9e`, run from a frozen worktree. Thinking off unless noted.

**Re-baseline** (`base-f438c9e-qwen`, tiers 1–3, seeds 1–3): 53/63 (tier 1 19/21, tier 2 26/30, tier 3 8/12), against 55/63 for cycle 1's run. Within the noise; the work since then was interface, not agent. Seed 1 alone: 19/21.

**Screens** (tiers 1–3, seed 1 only, against the re-baseline's seed 1):

| Model | Passed | Tier 1 | Tier 2 | Tier 3 | tok/s | Median run |
|---|---|---|---|---|---|---|
| qwen3.5:9b (NVFP4, the default) | 19/21 | 6/7 | 9/10 | 4/4 | 31 | 41 s |
| qwen3.5:9b-q4_K_M | 16/21 | 7/7 | 8/10 | 1/4 | 18 | 61 s |
| mimo-v2.6:9b (NVFP4) | 14/21 | 5/7 | 8/10 | 1/4 | 16 | 37 s |
| nemotron-3.5-bolt:e4b (NVFP4; tiers 1–2) | 3/17 | 1/7 | 2/10 | — | 56 | 5 s |

- **q4_K_M** is ~40% slower for no gain. Tier 3 varies by seed (the re-baseline's seeds gave 4/4, 2/4, 2/4), so its 1/4 is weak evidence either way.
- **MiMo** lost most where it claims strength: 16 failed edits in one `ledger-budgets` run, two runs ended by the repeat guard, and one by Ollama failing to parse its tool call ("XML syntax error").
- **Nemotron** writes tool calls as plain text (`read_file:path:config/app.json`), which Ollama's parser doesn't pick up, so most runs end after one step. It's a format mismatch, not a verdict on the model.

**Thinking on, tier 3** (`think-t3-qwen`, seeds 1–3): 7/12 against 8/12 with it off. `ledger-missing-money` 2/3 → 3/3, `ledger-budgets` 1/3 → 0/3, `ledger-delete-endpoint` 2/3 → 1/3. Time per run unchanged (~290 s), no timeouts. One new failure is E11.

**Verdict:** keep qwen3.5:9b, NVFP4, thinking off. Model-side options for 16 GB are exhausted for now; the gains have to come from the agent.

**Candidates for cycle 3** (not yet chosen): E3 (re-reads and manual trial runs on tier 3), E11 (empty replies), E10, H6/H7 (prompt processing, from session logs), H2. E1, E8 and E9 stay M.

## Cycle 3 (2026-12-15)

Before choosing, the tier-3 transcripts were re-read. `ledger-budgets` fails on E1 (the report's format) and on servers started with `background: true` plus a trailing `&` (E10: 4 of 6 runs, 15 starts, 9 failed `curl`s). Of 109 re-reads in 24 tier-3 runs, 65 followed a trim and 39 an edit with the earlier read still in history. **Approved: E3, E11 and E10.**

| Fix | Issue | Branch | Outcome |
|---|---|---|---|
| 1 | E10 | `fix-background-ampersand` | **Kept.** With `background: true`, a final lone `&` is left out and the result says so. Unit-tested (the job dies without the fix). The tier-3 check (`c3-e10-t3`, 7/12) never hit it, so it's evidence of no harm only. |
| 2 | E11 | `fix-empty-reply` | **Kept.** A reply with no tool call and no text is asked once to carry on; a second ends the task. Not an invalid step. Unit-tested; the ladder runs with thinking off, so it can't show there. |
| 3 | E3 | `fix-step-budget` | **Kept** (attempt 1). `agent.md` swaps words, still 443: read "several at once"; verify with the tests, "not repeated manual runs"; "Keep messages brief; don't repeat file contents." |

**E3 attempt 1, same seeds as the re-baseline** (`c3-e3a1-t3`, `c3-e3a1-t12`):

| | Re-baseline | Attempt 1 |
|---|---|---|
| Tier 1 | 19/21 | 20/21 |
| Tier 2 | 26/30 | 27/30 |
| Tier 3 | 8/12 | 8/12 |
| Tier 3: runs at the step or time limit | 6 | 5 |
| Tier 3: median steps / time | 32.5 / 276 s | 17.5 / 181 s |
| Tiers 1–2: median time | 37.3 s | 35.2 s |

- The saving is on tasks that already passed: `ledger-extract-csv` ~18 → ~14 steps, `ledger-missing-money` ~18 → ~16, one `ledger-delete-endpoint` run in 16 (before 36–40).
- The mechanism aimed at didn't show: tool calls per reply 1.07 → 1.10, re-reads 51 → 54, manual runs 75 → 64. Which line helped is unknown.
- `ledger-budgets` stays 0/3 at 40 steps: E1.

**Regression, all three kept fixes** (`fix-cycle-3`, `c3-regression`, tiers 1–3, same seeds): 54/63 against the re-baseline's 53/63 (tier 1 19/21, tier 2 27/30, tier 3 8/12). Spread between seeds: 1–2. Tier 3 runs at the step or time limit 6 → 2, median steps 32.5 → 23.5, median time 276 s → 224 s; tiers 1–2 median time 37.3 s → 30.0 s. Moved: `add-version-flag` +1, `traceback-keyerror` +1, `regex-phone` −1 (9 undone edits, E8). Still failing: `traceback-keyerror` 1/3 and `ledger-budgets` 1/3 (E1), `implement-slugify` 1/3 (E8).

**Still open:** E4 (unconfirmed), E7, H2, H5–H7, H9. E1, E3, E8 and E9 are M or partly M. (H6 and H7 were measured and closed in cycle 4.)

## Cycle 4 (2026-12-15): H6 and H7, measured, no change

**Approved: H6 and H7** (prompt processing). Both were measured before any fix. Neither justifies a change, so the cycle ends with no code change.

**Where prompt time goes** (`c3-regression`, tiers 1–3, 63 runs, 89 min). Prompt processing took 33.5 min: tier 1 26% of its time, tier 2 29%, tier 3 45%. Ollama's `prefix_cache.go` lines for the run (630 requests, ~422K tokens processed, ~29 min at 240 tok/s) split as follows:

| Requests | Count | Tokens processed | Share | ~Time |
|---|---|---|---|---|
| Ordinary steps (new tool output, ≤1K tokens) | 515 | 181K | 43% | 12.6 min |
| Trims and summaries (the prefix lost mid-run) | 18 | 110K | 26% | 7.7 min |
| Large new output (a big read or command result) | 35 | 75K | 18% | 5.2 min |
| A run's first request | 62 | 56K | 13% | 3.9 min |

**H6: trims are near their floor.** The 63 recorded transcripts were replayed through `trim_tool_outputs` with other settings. At a token ratio of 1.15 the replay gives 20 trims and no summaries, close to the 18 in the log. Tokens reprocessed by trims:

| Setting | Trims | Reprocessed | ~Time |
|---|---|---|---|
| `TRIM_TARGET` 0.5 (current) | 20 | 76.6K | 5.3 min |
| 0.4 | 19 | 69.1K | 4.8 min |
| 0.3 | 19 | 66.7K | 4.6 min |
| 0.65 | 24 | 113.0K | 7.8 min |
| Newest outputs cut first (keeps a longer prefix), 0.5 | 21 | 83.5K | 5.8 min |

- Deeper trims would save about 40 s in 89 minutes and cut more of what the model has read: E4 and H5 already show trims costing it its evidence.
- Cutting the newest outputs first keeps more of the prefix, but costs more: the old reads it keeps fill the context again sooner.
- H6's "a quarter of the time" came from one short session with two trims. Across the ladder trims are 9% of the time, and most of the cost is the model's own reads (the first and third rows of the table above).

**H7: a warm-up saves ~3 s, once per model load.** This was checked live (qwen3.5:9b, 16K, read-only). A request with the system prompt and tools and one output token was sent before the first task:

| First task | Time to first output | Prefix reused |
|---|---|---|
| Right after the model loaded, no warm-up | 7.1 s | 0 of 1348 tokens |
| Right after the model loaded, warmed | 3.8 s | 680 |
| A later session, no warm-up | 3.9 s | 680 |

- qwen3.5 is a hybrid model, and Ollama's MLX runner resumes it only from saved checkpoints, not from any matching token. The warm-up matched 1324 tokens but could resume only from 680, the shared tool definitions. The system prompt names the workspace, so it changes every session.
- Every session after the first gets the same 680 tokens free from the previous one. A warm-up therefore helps only the first task after a model load, by ~3 s.
- Warming to the full prefix would mean steering Ollama's checkpoints through each model's chat template: fragile and model-specific. Not done.

**Closed as measured:** H6 (trims near their floor; the time is in the reads), H7 (~3 s once per model load). The larger costs are the ordinary steps and large reads, which depend on what the model chooses to read.

## Cycle 5 (2026-12-16): H12, H16 and H17, code only

Two fixes from the scripted CLI session, in the terminal's commands only: the prompt, tools and agent loop are unchanged, so the ladder wasn't run.

- **H12:** `Checkpointer.is_git` is checked again until the folder is a repo, so checkpoints after a `git init` are git snapshots. Each checkpoint keeps its own kind, so `/undo` goes back through both. `/diff` words its note by the checkpoint shown: a turn begun before git says so, and `/diff session` starts at the first git snapshot when the folder became a repo during the session, and says that.
- **H17:** a session deletes its own snapshot refs when it closes (`Checkpointer.discard`: the CLI, ACP and web sessions, at exit, and on SIGHUP/SIGTERM). Its test found that two sessions in one repo could give a snapshot the same name (the time to the second and the stack depth), so one replaced the other and `/undo` could restore the other session's; names now carry a tag per session.
- **H16:** `/stats` shows "Prompt: N tokens sent over K steps, T s of processing", with a line saying Ollama reuses what it already processed, instead of "Read N prompt tokens in T s".
- Not taken: H11 needs a prompt change measured on the ladder, and a task to measure it with; H21 changes tool output, so it's measured with it, in cycle 6. H13–H15, H18–H20 and H22 are recorded as the model's.

## Cycle 7 (2026-12-17): H29, H30 and H31

One issue, approved by the maintainer as a fix in pumila's code rather than the prompt: cycle 6 showed how little a prompt line changes (H11).

- **H29 (T):** `run_command`'s preview refuses `rm`/`unlink` of a file git ignores, that was there before the session and isn't a cache or in `IGNORED_DIRS`: nothing restores it, not even `/undo`. The refusal goes back to the model before anyone is asked, like the leading-`cd` check, and suggests moving the file aside and back. Files made during the session, caches, build folders, tracked files and untracked ones git would add (undo restores those) may still go; `mv` is never refused. Outside git nothing is refused yet (a known gap).
- Checked without a GPU against every `rm` in all recorded transcripts: it would have refused only `rm notes.json` in `notes-first-run`.

| | Before | After | |
|---|---|---|---|
| `notes-first-run`, 5 trials (vs `h29-base`) | 0/5 | **4/5** | refused in all 5; each then used `mv … ; mv …` back |
| Tiers 1–2 (vs `rename-t12`, same prompt) | 46/51 | 48/51 | noise; implement-slugify 1→3 |
| Tiers 1–3 (vs `c6-t123`) | 55/66 | 56/66 | noise; tier 3 6/12 both |

In the ladder (`c7-t123`) the guard fired only in `notes-first-run` (3 of its 3 runs, all passed). The one failure in the 5-trial run was another route to the same loss: refused, it moved the file aside once, then tested `add` on the real file and rewrote it with `write_file`. Material for a second attempt if it recurs, not taken now. Peak memory 13.0 GB.

Two web-page bugs from a browser check (real clicks in Chrome, "ask" mode), fixed in the same cycle; they don't touch the prompt or tools, so no ladder run:

- **H30 (T):** the wordmark still read "smolcoder", the one place the rename missed. A test now checks the page and its scripts for the old name.
- **H31 (T):** Stop with an approval waiting ended the run, but the card kept live Allow/Deny buttons, which then answered "No pending approval with that id", and the line read "stopped · 0 steps · 0 tokens" after 4 steps. When a run ends, a card still waiting now says "Not run: the task was stopped first"; a stop made from the page, which gets no counts from the server, shows no counts. Checked again in Chrome.

The rest of that check worked: approval cards with the diff, Allow, the undo note about a commit made since (H23) on the page, and Stop.

## Cycle 6 (2026-12-16): H21, H11, H23, H24 and H25

Five issues, the most a cycle takes. Measured on the ladder from a frozen worktree of the cycle's last commit: tiers 1–3, 3 trials, seed 1 (`c6-t123`); the new task also ran 3 times on unchanged `main` (`c6-fcr-main`).

- **H21 (T):** untracked files in cache folders (`__pycache__`, `build/`, …) are left out of `git ls-files`, so `list_dir`, `repo_map` and `search` don't show them in a repo without a `.gitignore`. Tracked files are always listed. Eval workdirs already exclude caches in `.git/info/exclude`, so it can't move a score.
- **H11 (P/M), measured, not kept.** One prompt line swapped for another of the same length ("Reproduce bugs first; if one doesn't happen, or nothing needs changing, answer directly."), and a new tier-1 task, `false-crash-report`, to measure it with.
  - The new task: 2/3 on `main`, 2/3 with the rule. On both, qwen ran `python todo.py done 99` as its second step in every run: the reproduce step the rule asks for was already there. The hands-on H11 run, which never ran the command, didn't recur.
  - The failures were something else: on `main` it went on to "fix" other inputs over 30 steps and changed `todo.py`; with the rule it found `done -1` worth hardening and edited it. Both are scope, not reproduction.
  - So the prompt line is reverted (`agent.md` is as on `main`); the task stays on the ladder, frozen from this run. A second attempt would aim at a different behaviour (H29 too), so it waits for ranking.
- **H24 (T):** commands run with `GIT_EDITOR=true`, so `git rebase --continue`, `merge --continue` and `commit --amend --no-edit` keep git's own message. `git commit` without `-m` still stops.
- **H23 (T):** each git checkpoint records the branch and HEAD; when they moved, undo says so (terminal, editors, web) and gives the `git reset` that drops the commits. The model's undo note says commits and the branch were left as they are.
- **H25 (T):** Ollama's "XML syntax error" from qwen3.5's tool calls is retried like the JSON parse error. It hadn't appeared in qwen's eval runs, so the ladder can't show it.

| | Before | After | |
|---|---|---|---|
| Tiers 1–2 (vs `rename-t12`, same model-facing code but the H11 line) | 46/51 | 47/51 | +1: regex-phone −1, implement-slugify +1, traceback-keyerror +1 |
| Tier 3 (vs `c3-regression`, older code) | 8/12 | 6/12 | −2: ledger-budgets 1→0, ledger-delete-endpoint 2→1 |
| `false-crash-report` (vs `main`) | 2/3 | 2/3 | |

Tiers 1–2 are within noise. Tier 3's 6/12 is inside the range of every earlier 12-run tier-3 result (6–9; `trim-t3` 6, `c2-regression` 7, `trim-t3b` 9), and both drops are tasks that have swung before. Peak memory 12.0 GB. H26–H28 are recorded as the model's; H29 is new from this run.

## From the evals

| # | Issue | Class | Evidence | Effort |
|---|---|---|---|---|
| E1 | **Misses exact requirements, then reports success.** It changes a required output format, drops an existing conversion, or calls the spec's example "just illustrative". | M | `traceback-keyerror` 0/3, `ledger-budgets` 0/3, `add-version-flag` 1 failure, `pagekit-date-crash` (dropped the post's time). 8 failed runs, the largest group. Cycle 2: 2 attempts at a diff review, dropped; qwen names a dropped `int()` and argues it away. | — |
| E2 | **Background processes outlive the command.** `python3 -m ledger serve &` keeps running after the run ends and holds port 8000, despite the prompt's "never start servers" rule. **Fixed in cycle 1** (fix 1). | T | `ledger-budgets`: 3 of 3 runs started a server; it was still running hours later, twice. | S |
| E3 | **Step budget spent on manual trial runs.** Up to 25 commands in a 40-step run, poking the CLI by hand instead of finishing the spec. | P / M | `ledger-budgets` hit the step limit 3/3, though its real misses are E1 (cycle 2). **2026-12-15:** across the re-baseline and the thinking run, `ledger-budgets` and `ledger-delete-endpoint` ended without a final answer in 11 of 12 runs (10 step limits, 1 timeout; 2 of those still passed). Their 12 runs made 145 `read_file` calls, **88 of them re-reads** of a file already read (some after an edit or a trim), plus 135 `run_command`s, of which 48 ran tests and 17 were `curl`. | M |
| E4 | **Loses track after the context is condensed.** It redoes a fix it already made and undid. | T / M | Tiers 3–5 trim or summarise 2–3 times a run. `ledger-delete-endpoint` seed 1 redid the same routing change after a summary. Not seen in cycle 1's 5 summarised runs. | L |
| E5 | **Repeats edits that change nothing.** "old_text and new_text are identical" 3 times, with other calls in between, so the repeat guard doesn't fire. **Fixed in cycle 1** (fix 4). | T | `pagekit-reading-time` (ran out of steps). | S |
| E6 | **`cd` into a wrong absolute path.** Commands already run in the project root, but qwen prefixes most of them with `cd <root>` and sometimes gets the path wrong. **Fixed in cycle 1** (fix 3). | T / P | 10 of 327 commands; it derailed `pagekit-reading-time` ("Not a git repository"). 203 more `cd`s were right but unneeded. | S |
| E7 | **Changes its own tests to fit its bugs** instead of fixing the code. | P / M | `habits-cli`, `notes-web-app`. | M |
| E8 | **Reasoning loops on encoding and escaping**, with many `python3 -c` probes. | M | `implement-slugify` timeout (20 commands, Unicode), `regex-phone` 1 failure (an undone edit). | — |
| E9 | **Half-fixes:** removes the symptom but loses data. | M | `pagekit-date-crash`. | — |
| E10 | **`background: true` with a trailing `&`.** The shell backgrounds the server and exits, so the job ends at once and the server is killed with its group; 2–3 steps go into finding out why `curl` can't connect. | T | `ledger-budgets` (cycle 1): both runs that started the server. | S |
| E11 | **A reply with no tool call and no text ends the run as complete.** With thinking on, the model planned its next reads in its thinking, then sent nothing else; the loop took that as a final answer. | T | `ledger-delete-endpoint` seed 3, thinking on: 2 steps, nothing changed. Across all recorded qwen runs, seen only with thinking on; other empty final replies came after the work was done. | S |
| E12 | **A loop the repeat guard stopped comes back in the next request.** In a session the stopped request stays in the history (five identical calls and the nudge), the model is never told the request was stopped, and the project is still in the state that started the loop. Its first move in the next request is the same call, so each later request is stopped after 5–7 steps. A related trigger: the model filters a command's output (`… | grep -E "^(ERROR|FAIL):"`), the filter hides the real error, and the same filtered line comes back every time. | T | Sessions only (single tasks start a fresh conversation). 2026-12-19, both at 64K on Ollama 0.40.24: qwen4 `pagekit-afternoon` tries 1 and 2 (`sessions3-q4-64k`): requests 2–8 each stopped by the guard, 1/8 and 0/8 own tests; 16 guard stops in 48 requests against 8 on 0.40.22 (`sessions2-q4-64k`), within this session's run-to-run spread. qwen3.8:27b-mxfp8 `pagekit-afternoon` tries 0 and 1 (`sessions-q38-64k`): 8 stops each, 0/8; it ran `python3 -m unittest tests.test_build 2>&1 \| grep …` and saw only `ERROR: test_build (unittest.loader._FailedTest)`. Proposed fix: when the guard stops a request, queue a note for the next one with `Agent.tell` (as `/undo` does) saying it was stopped, not to repeat the call, and to run a filtered command unfiltered. | S |
| E13 | **A reply that announces the next step without calling a tool ends the run as complete.** devstral:24b writes "Let me read the file." and stops; the loop takes any reply with text and no tool call as the final answer. A large part comes from Ollama's template for this model: it renders an assistant message as `{{ if .Content }}…{{ else if .ToolCalls }}…`, so a call that came with text is left out of the prompt, and the model sees its own earlier turns as announcements that ended there. | T / M | `devstral-t123-64k` (2026-12-20, 64 GB, Ollama 0.40.24, v0.8.0, thinking off): 2/69, every run "complete" within 5 steps, 66 of the 67 failures with no file changed. Of the 67: 57 ended on an announcement, 5 on a tool call written as text (4 with a raw `[TOOL_CALLS]`), 5 on an answer given without looking. 52 of its 62 tool calls had text before them, so the template dropped them. 38 of the 57 announcements came after a dropped call; **the other 19 came before any call, which the template can't explain** (M). Other models: a text search that finds 51 of devstral's 67 finds 0 in 1,444 qwen3.5:9b runs, 0 in 373 qwen4, 1 in 250 qwen3-coder-next, 5 in 209 gemma4:12b (all `plan-cache`) and 4 in 69 gemma4:e4b. **With a template that renders both** (`devstral-tpl-t123-64k`, 2026-12-21: `ollama create` from the same weights, no change to pumila, same seeds; Ollama 0.40.25): **29/69** (tiers 14/27, 13/30, 2/12), 18.5 tok/s, 54 min. A direct check on 0.40.25 confirmed the drop: adding a tool call to a message with text left the prompt at 75 tokens with Ollama's template and took it to 100 with the corrected one. Of the 40 failures left, 24 still end on an announcement: **19 before any call, as many as before**, and 5 after calls (38 before). 6 end on a tool call written as text (5 as a bare `[{"name": …}]`, which `parse_text_tool_calls` doesn't read), 6 on an answer given without looking (`explain-where`, `plan-cache`), 3 finished with wrong work and 1 timed out. So the template cost 27 of the 67 failures. The announcement before the first call isn't the template's: it's the model's own habit, and the loop accepts it as an answer. Both runs are held off the site: the first measures a broken template, the second a model users can't pull. | S |
| E14 | **A run's commands can reach the hidden tests and solutions.** **Fixed 2026-12-25 on macOS** (see the end of this row). `read_file` stays inside the working copy, but `run_command` can read anything the user can, and the task folders lie on the same disk. Two things lead there: the runner's own `PYTHONPATH` (a frozen worktree's `src`) is passed on to the agent's commands (`_KEEP_ENV` in `sandbox.py`), so `sys.path` and import errors name the checkout that also holds `evals/`; and a search of the whole disk lists the task files by name. `ps` shows the runner's `--tasks` folder too. | T | All ~3,450 recorded transcripts on both Macs, commands and outputs (2026-12-21): **no command opened a hidden test, a solution or a `check.sh`**, so no score is affected. In 30 runs an output showed the path of one of our checkouts. 12 of them (11 qwen4, 1 qwen3.8, all on pagekit) then listed that folder, all looking for a Python with `tomllib`; one (`q4-t45-32k`, `pagekit-series` seed 2, failed) went on to list and grep pumila's own source. In 4 runs of `flint-t123-64k`, `find / -name shipping.py` and the like listed the task folders, in 3 of them with the path of the solution; each run then opened only its own copy. In `c7-t45-32k`, `ps aux` showed the runner's command line once. **Fix:** an eval's commands no longer inherit the runner's `PYTHONPATH` or `VIRTUAL_ENV` (`EvalWorkspace`). On macOS they run under `sandbox-exec` with a profile that refuses reads and writes of the tasks folder, the results folder, a fetched project's fix, the checkout's git history (`git show HEAD:…/hidden/…` would read it otherwise; one folder for all its worktrees), and any checkout's `evals/tasks`, `sessions`, `realwork`, `held` or `results` (`sandbox_profile`); the checks run outside it. A run tests the sandbox before it starts and records the outcome in `run.json` (`isolation`). Elsewhere, or where `sandbox-exec` fails (inside another sandbox), the run says so and the transcripts still need a scan. `ps` still shows the runner's `--tasks` path, but nothing there can be read. A second clone elsewhere on the disk has its own git history, which isn't denied (its `evals/` folders are). Not measured on the ladder: no recorded run went there, so no score should move. | S / M |
| E15 | **On the 64 GB Mac, the agent's `python3` couldn't run pagekit.** **Fixed 2026-12-22** (PR #80). It was Apple's 3.9.6, which has no `tomllib` (new in 3.11); pagekit's `config.py` imports it. On the untouched project five test files fail to load, so 26 of the 45 tests run, and `python3 -m pagekit` fails too. `check.sh` uses the runner's own Python (3.13), so passes and failures are judged correctly, but the model works without the tests the task tells it to keep passing. | T | Transcripts with `No module named 'tomllib'` on that Mac: 164 of 186 runs of the pagekit tasks (9 of the 15 runs in a tier 4–5 set) and 28 of 28 `pagekit-afternoon` sessions; 0 of 1,329 runs of other tasks, and 0 on the 16 GB Mac (Python 3.13). Commands spent looking for another Python or working around it, by a text search: about 15 a run for qwen4, 12 for qwen3.8, 5 for qwen3-coder-next, 3 for muse, and about 64 in a qwen4 session. muse passed all 27 of its pagekit runs anyway. In sessions, qwen4 passed 4–14 of 24 requests on `pagekit-afternoon` against 17–22 on `ledger-morning`, and qwen3.8 8 against 20; how much of that gap is Python isn't known. muse passed every request of both, so no rerun can put another model above it there. So tier 4–5 and session scores from that Mac may be too low, by an amount only a rerun can show; models measured there faced the same handicap, but the two Macs can't be compared on these tasks. **Fix:** the agent's `python3` is now the runner's own Python, its version is recorded in `run.json`, and a run stops before it starts if a shared project's own tests fail. **Measured again** on the same seeds: see [below](#e15-measured-again-2026-12-22-and-23). | S |

Tiers 4–5 mark the ceiling. They improve only as a side effect.

### E15 measured again (2026-12-22 and 23)

On the 64 GB Mac mini, thinking off, with Python 3.13.18, Ollama 0.40.25 and pumila at 9349e2b. The old sets ran on earlier pumila versions, and most on an earlier Ollama, so not every point has to come from Python.

| Model | Context | Seeds | Tiers 4–5 | pagekit tasks | From-scratch tasks |
|---|---|---|---|---|---|
| `qwen4:35b-a3b-nvfp4` | 128K | 1–6 | 15/30 → **24/30** | 8/18 → 14/18 | 7/12 → 10/12 |
| `qwen3.8:27b-mxfp8` | 128K | 1–6 | 13/30 → 17/30 | 8/18 → 12/18 | 5/12 → 5/12 |
| `qwen3-coder-next:nvfp4` | 128K | 1–6 | 12/30 → 9/30 | 8/18 → 8/18 | 4/12 → 1/12 |
| `gpt-oss:20b` | 128K | 1–6 | 3/30 → 5/30 | 3/18 → 5/18 | 0/12 → 0/12 |
| `qwen3.5:9b` | 128K | 1–6 | 4/30 → 2/30 | 4/18 → 1/18 | 0/12 → 1/12 |
| `flint-1.1:40b-a2b-nvfp4` | 128K | 1–6 | 2/30 → 2/30 | 1/18 → 0/18 | 1/12 → 2/12 |
| `qwen4:35b-a3b-nvfp4` | 64K | 1–3 | 4/15 → **13/15** | 3/9 → 8/9 | 1/6 → 5/6 |
| `qwen3.8:27b-mxfp8` | 64K | 1–3 | 8/15 → 6/15 | 5/9 → 5/9 | 3/6 → 1/6 |
| `qwen3-coder-next:nvfp4` | 64K | 1–3 | 8/15 → 7/15 | 6/9 → 5/9 | 2/6 → 2/6 |

- **qwen4 was held back; no other model clearly was.** qwen3.8 gained 4 pagekit runs at 128K and none at 64K, so it may have been held back a little. The other models' pagekit scores moved by 0 to 3 runs, in both directions. A first test of the pagekit tasks alone, at 64K, gave qwen4 6/9. It no longer spends commands looking for another Python (about 15 a run before).
- **The from-scratch tasks don't use pagekit,** so qwen4's gain there is noise or comes from the newer versions, not from this fix.
- **Long sessions didn't change:** qwen4 passed 12 of 24 `pagekit-afternoon` requests at 64K, inside its earlier 4–14. So most of its gap to muse there (24 of 24) isn't Python.
- **No new run saw or opened a hidden test, a solution or a `check.sh`** (E14): all 237 transcripts were scanned. In five, a command printed the path of pumila's source folder; none went there, and all five failed.
- **muse wasn't rerun:** it had passed all 30 runs before the fix.

### muse through Splash, another engine (2026-12-24)

Splash 1.9.1 ([incoai/splash](https://github.com/incoai/splash)) serves the model maker's own NVFP4 release of `muse-glimmer-1.5` with its draft model, and restores its prompt cache in 32-token pages. Measured on the 64 GB Mac mini through a test backend that isn't in pumila (local branch `splash-test`, main at cfa0d2b plus the backend), at 64K, thinking at the lowest level (what Ollama uses with thinking off), temperature 0.2 and Ollama's top-k and top-p for muse. The Ollama runs are muse's earlier ones (Ollama 0.40.25), plus one long session again on the same code.

| | Splash | Ollama |
|---|---|---|
| Tiers 4–5, seeds 1–6 | **30/30** in 26 min | 30/30 in 97 min (seeds 1–3 at 64K, 4–6 at 128K) |
| Long sessions, seeds 1–3 | `ledger-morning` 3/3, `pagekit-afternoon` **0/3**; every request passed its own check (48/48) | 6/6 sessions, 48/48 requests |
| Long sessions, time | 30 min | 124 min |
| Prompt tokens served from the cache | 89% (tiers 4–5), 97% (sessions); no prompt was read again from the start | the cache-restore failures in every run |
| Writing speed | 68–77 tokens/s; the draft model's tokens accepted 37–43% of the time | 44–51 tokens/s |
| Peak memory | 20–30 GB | 35–62 GB |

- **Most of the time saved is prompt time:** a tier 4–5 set spent about 230 s reading prompts against 1,870–2,110 s through Ollama. Ollama's long-session time is mostly the failed cache restores (the README's "It's slower").
- **`pagekit-afternoon` failed the same way in all three Splash sessions.** Request 4 asks for a post tagged "Python" to appear on the python tag page. Through Splash, muse merged tags that differ only in case under the lowercased name, so a tag written "Zines" is listed as "zines" from then on; through Ollama it kept the first spelling, in all four sessions. Request 4's own check doesn't test the name shown, so the final check caught it (request 2's `tags` test). Thinking was about as long through both. Not yet known whether it comes from the different weights (Ollama's build is a separate conversion) or the chat template, which each engine renders its own way. **Later:** muse made the same mistake in one of three sessions on Ollama 0.40.26 ([below](#muses-long-sessions-on-ollama-04026-2026-12-26)), so neither is needed for it.
- **No run saw or opened a hidden test, a solution or a `check.sh`** (E14): all 36 Splash transcripts were scanned.
- **What a real backend would need** that the test leaves out: model switching and the one-model guard, `pumila setup` and its checks, and the models of smaller Macs, which Splash doesn't serve (it supports neither `qwen3.5:9b` nor `gemma4`). Not on the roadmap yet.

### The optional tools with muse (2026-12-26)

`muse-glimmer-1.5:30b-nvfp4` on the 64 GB Mac mini, 64K, seeds 1–3, pumila at e96420e, Ollama 0.40.26. "With" means `--tools browser,read_web`. The tier 4–5 runs without the tools are the earlier `muse-t45-64k` (2026-12-21, Ollama 0.40.25, before the E15 fix); the web suite ran both ways on the same day and versions.

| | Without | With |
|---|---|---|
| Tiers 4–5 | 15/15 | 15/15 |
| Tiers 4–5, steps | 172 | 156 |
| Web suite, the two tasks that can be done without the tools | 5/6 | 6/6 |
| Web suite, `tide-format-docs` (needs `read_web`) | – | 3/3 |

- **Offering the tools did no harm on tiers 4–5.** muse called neither of them in any of the 15 runs. That includes `notes-web-app`, a small web page it could have opened in the browser. It passed everything without the tools too, so only a large drop could have shown.
- **On the web suite it used them where they fit:** the browser in all 6 runs of the two page tasks, `read_web` in all 3 of `tide-format-docs`; 24 calls, none failed. The one failure without them was `packing-hide-packed` showing "0 of 5 packed" at the start. With the browser, one run saw that same bug and fixed it. A difference of one run is still noise.
- **Not measured:** tiers 1–3, sessions, and any other model. A smaller one, such as `qwen3.5:9b`, is likelier to be distracted by two more tools, so both stay off by default.

**muse's slow prompt reading is gone with Ollama 0.40.26.** The tier 4–5 runs took 19 minutes against 46, nearly all of it prompt time. From Ollama's own log, over each run:

| Tiers 4–5, seeds 1–3 | Ollama 0.40.25, without the tools | Ollama 0.40.26, with them |
|---|---|---|
| "failed to restore cache, freeing all caches" | 72 | 0 |
| Prompt tokens served from the cache | 48% | 90% |
| Time reading prompts | 1,869 s | 342 s |
| Writing speed | 50 tokens/s | 52 tokens/s |

- **The tools aren't the cause:** the web suite without them, also on 0.40.26, had no failed restore either (30 runs in all, with and without).
- **The Splash comparison above is with 0.40.25.** On tiers 4–5 most of Splash's lead in time came from this fault. The long sessions, where it cost the most, were run again: see below.

### muse's long sessions on Ollama 0.40.26 (2026-12-26)

The two sessions again, seeds 1–3, 64K, no optional tools, pumila at e96420e, on the 64 GB Mac mini. The earlier set is `sessions-muse-64k` (2026-12-21, Ollama 0.40.25, pumila 0.8.0, before the E15 fix, with the GPU memory limit raised to 58 GB; now macOS's default). The new one is `sessions-muse-64k-o26`.

| | Ollama 0.40.25 | Ollama 0.40.26 |
|---|---|---|
| Total time | 124 min | **44 min** |
| Time reading prompts | 90 min | 11 min |
| Time writing | 33 min | 33 min |
| "failed to restore cache, freeing all caches" | 106 | 0 |
| Prompt tokens served from the cache | 76% | 98% |
| Requests passed | 48/48 | 48/48 |
| Sessions that passed the final check | 6/6 | 5/6 |

- **The time saved is prompt time,** as on tiers 4–5. Steps (383 and 379) and tokens written (88,093 and 86,155) hardly changed.
- **`pagekit-afternoon` seed 3 failed the final check the way the Splash sessions did:** a tag written "Zines" is listed as "zines". So muse can make this mistake through Ollama too, and Splash isn't its only cause. One failure in three tries is too few to say whether the new Ollama makes it likelier. Request 4's own check still doesn't test the name shown.
- **Splash's lead in the sessions is now 30 minutes against 44,** down from 30 against 124.

## Hands-on (ranked by the user)

| # | Issue | Class | Notes |
|---|---|---|---|
| H1 | smolcoder can't show the web apps it builds. | T | **Fixed in cycle 1** (fix 5): background jobs. Related to E2. |
| H2 | Replies are Markdown-heavy. | P | The writing-style rule is held. It counts against the `agent.md` budget. Measured before any change (`pre020-qwen`): 41/51 answers use bold, 22/51 headings, 6.3 bullet lines on average. |

### From session logs (2026-12-14, not yet ranked)

Session logs (local only) record real use. The first review covered two CLI sessions (12 tasks), on an earlier version (one session) and 0.3.0 plus logging (the other), and 41 prompts typed into the CLI before logging existed. Numbers are from qwen3.5:9b at 16K on the 16 GB Mac.

| # | Issue | Class | Notes |
|---|---|---|---|
| H3 | **Virtualenvs with other names aren't skipped.** Only `venv`, `.venv` and `env` were. | T | One project's virtualenv held 4546 of the 4563 files `list_dir` counted (the project had 17); a search returned site-packages hits, and the summary listed the virtualenv as a part of the project. **Fixed** on `hands-on-fixes`: a folder with a `pyvenv.cfg` is skipped whatever its name. |
| H4 | **Tool numbers the model can't explain.** `list_dir`'s "(N files)" leaves out `.git` and caches without saying so. | T / M | Asked whether the count was right, it ran `find` (7718), answered "Yes, that's correct … 7,718 (not 4,563)" and called the difference "a display artifact". Saying in the header what was left out would give it the real reason. |
| H5 | **After a trim it loses its evidence and concedes it was wrong.** | T / M | Asked where it had seen the app's name (line 1 of the README, read 3 tasks earlier and since trimmed), it searched again, hit the H3 noise, then opened with "You're right - I should have been more careful" when it had been right. Related to E4. |
| H6 | **Trims cost a quarter of the time in real use.** | T | 8 tasks, 21 steps, ~220 s of agent time: prompt processing 142 s (65%), generation 72 s (33%). Its 2 trims made Ollama process the conversation again: 35 s and 23 s, 26% of all agent time. File reads drive both: 250 lines of Python cost 20 s of processing. **Measured in cycle 4:** 9% of ladder time; a deeper trim would save ~40 s in 89 min. Closed, no change. |
| H7 | **The first request processes the fixed prompt while the user has long been waiting.** | T | The model was loaded at start, but the first request still spent 7.3 s on the 1.7K-token instructions and tool definitions; the user had been typing for 22 s. Processing that prefix during the preload would save ~7 s per session. Must be measured: Ollama reuses a prefix only if the next request extends it exactly. **Measured in cycle 4:** saves ~3 s, only on the first task after a model load (Ollama resumes qwen3.5 only from checkpoints). Closed, no change. |
| H8 | **Terminal habits typed as tasks.** Shell commands (`ls` twice, `smolcoder --version`, a script path), a command without its slash (`init`), and questions about smolcoder itself ("How do I update smolcoder?"), which the model can't answer and treats as questions about the project. | T | Each one starts a model run. A CLI-side hint ("Did you mean /init?") and a version and update line in `/help` would cover most, without growing `agent.md`. **Fixed** in the CLI: `input_hint` answers these without a model run. |
| H9 | **An unclear request becomes a long search.** | P / M | `-- version` (meant for smolcoder): 8 exploring steps (~42 s), including a 207-line HTML read for a version string, ending in `python app.py --version`, which would have started the project's Flask server in the foreground. The user stopped it at the approval. |
| H10 | **`/stats` and the web UI's done line show session totals as the last task's.** `Done.stats` add up over the session; `/stats` even replaces the task's step count with the session's. | T | A one-step task reported 9 steps; the last task of an 8-task session reported 21. Evals aren't affected (each run has a new agent). **Fixed:** `Done.stats` now carries the task's own numbers. |

### From a scripted CLI session (2026-12-16, not yet ranked)

One terminal session on 0.5.0, typed by a script in a pseudo-terminal: 7 requests in a new, empty folder, in full-auto mode (a to-do app, its tests, `git init` and a first commit, a feature on a branch, the log, a merge, a bug fix), then `/diff`, `/stats` and `/exit`. qwen3.5:9b at 16K on the 16 GB Mac. All 7 finished, in 389 s of agent time and 55 model requests. No invalid calls, loops or repeats; the git work was right (branch, 3 commits with sensible messages, fast-forward merge); one failed edit match was fixed on the next step.

| # | Issue | Class | Notes |
|---|---|---|---|
| H11 | **It fixes a bug that isn't there.** Told that `todo.py done 99` crashes (it didn't: it printed "not found" and exited 1), it read the code, wrote "The code already exits with status 1", gave a made-up reason, and changed it anyway. | P / M | It never ran the command first. The change was worse: `complete()` now calls `sys.exit(1)` instead of returning False, and the test was rewritten to expect `SystemExit`. Like H5, it goes along with the user over its own evidence. **Cycle 6: measured, not kept.** On the ladder it ran the command first every time, without the rule; see Cycle 6. |
| H12 | **`/diff` says "Not a git repo" after the agent's own `git init`.** `Checkpointer.is_git` is decided once, when the session starts. | T | `/diff` then showed only files the agent wrote, and `/undo` stayed on the per-file journal for the rest of the session. That's safe, but the message is wrong. Re-check when no checkpoint is active, or word the message for this case. **Fixed in cycle 5.** |
| H13 | **Git's warnings aren't passed on.** With no git name and email set, each commit printed git's "configured automatically" warning, and the commits got an address made from the user name and the machine's hostname. | M | The model reported "Done" three times without mentioning it. In a repo that's later pushed, that address becomes public. |
| H14 | **Test data left in the app's own data file.** The first test run wrote an "Item" entry into the real `todos.json` before the tests were isolated in a temp folder. | M | It was never cleaned up, and it showed in every later `list`. |
| H15 | **"All tests pass" with no tests.** After the first task it had only run the CLI by hand. | P / M | A small overclaim, but the user can't tell it from a real test run. |
| H16 | **`/stats` reads cached prompt tokens as processed.** "Read 21,661 prompt tokens in 2 s" (Ollama's `prompt_eval_count` includes the reused prefix), which looks like 10K tokens/s. | T | The session log's `extends_last` and Ollama's prefix-cache lines tell the two apart. **Fixed in cycle 5.** |

Trims, already measured (H6): 2 of them cost 60 s of the 389 s, one 38 s of a task's 85 s. The first request spent 7.8 s on the fixed prompt (H7).

### From a second scripted CLI session (2026-12-16, not yet ranked)

The cycle-5 code, on a small shop project already in git (3 modules, 2 test files, one failing test, no `.gitignore`): 16 requests and commands, covering reading the project, `!!` then "fix that", a rename across files, `/undo`, a feature on a branch, a change on main, a merge, amending a commit, switching branches with uncommitted work, `/btw`, `/diff session`, `/compact` and the history. Everything ended "complete", with no invalid calls, loops or repeats. What went well: after `/undo` it knew the rename was gone; it mentioned the uncommitted README when switching branches; the inventory fix and the rename were right. The H12 and H16 fixes behaved as intended. The two branches touched different files, so the merge had no conflict, and conflict resolution is still untested.

| # | Issue | Class | Notes |
|---|---|---|---|
| H17 | **pumila's undo snapshots show in `git log --all` and stay forever.** Each turn's checkpoint is a commit under `refs/pumila/checkpoints/`; only `/undo` deletes one. | T | Asked for the history as a graph, the model ran `git log --oneline --graph --all`: 8 "pumila checkpoint" commits among the 7 real ones. Its summary of the branches was wrong. In a user's own repo they'd also show in any tool that lists all refs. Deleting the refs when the session closes, or keeping the commits without refs, would fix it. **Fixed in cycle 5.** |
| H18 | **It checked the result without reading it.** `--tax 0.1` printed 2.41, the same as the default 7%; it reported the option working. | M | The code looked for one argument `"--tax 0.1"` and dropped anything without a `:`, so the option is silently ignored. No test was added for it. Same family as H15. |
| H19 | **It committed caches after a clean merge.** `git merge` had already made the merge commit; it then ran `git add -A && git commit` "to commit the merge", adding 6 `__pycache__/*.pyc` files. | M | The repo had no `.gitignore`. "Change the last commit's message" then amended that extra commit, not the merge. |
| H20 | **A `$` in a double-quoted commit message.** `git commit -m "… over $100"` became "over 00" (the shell read `$1`). | M | git's output showed the mangled message; it wasn't noticed. |
| H21 | **Caches listed in a repo without a `.gitignore`.** In git repos the file list (`_workspace_files`) honours only `.gitignore`, not `IGNORED_DIRS`, so `repo_map` listed `__pycache__/*.pyc`. | T | Any test run creates them. Not in evals: their repos exclude caches in `.git/info/exclude`, so a fix can't change a score and needs no ladder run. **Fixed in cycle 6.** |
| H22 | **Answers about its own session are incomplete.** `/btw` "which files have you changed?" left out `shop/cart.py` (the discount). | M | The history summary (H17) was also partly made up. |

`/compact` took 46 s (7.7K tokens processed again, then the summary) for 7.7K → 1.1K tokens.

### From a third scripted session, terminal and web (2026-12-16, not yet ranked)

The cycle-5 code, in "ask" mode, on a small repo with two branches that change the same lines of one function, so a merge or a rebase stops on a real conflict. The terminal session (8 inputs, 314 s) merged the branches, added tests, ran `/diff session`, `/undo`, a commit, and a branch deletion that was declined. The web session (through the HTTP API, not the page: 4 inputs, 142 s) rebased instead, asked `/btw`, added docstrings with the first edit declined, and undid the last turn. Both conflicts were resolved correctly, keeping both sides. Approvals worked in both: yes, "don't ask again" for edits (no later edit asked), and no with feedback, which was followed each time (it ran the tests before committing; it checked instead of deleting the branch; it wrote one-line docstrings). Closing either session deleted its snapshot refs (H17). Not tested: Stop during an approval, because that task ended early (H25).

| # | Issue | Class | Notes |
|---|---|---|---|
| H23 | **`/undo` after a commit says only "Restored 1 file(s)".** The agent committed its tests (unasked, H27); `/undo` put the file back but the commit stayed, and nothing said so. The next task's commit then recorded 58 deletions, described as "Add test for low_stock()". | T | Undo restores files, never commits or the checkout, and moving a branch could lose work, so it should say what it left and how to drop it. **Fixed in cycle 6.** |
| H24 | **`git rebase --continue` fails in agent commands.** "Terminal is dumb, but EDITOR unset": git wants an editor for the message, and commands have none. The agent committed by hand, checked out `low-stock` (leaving that commit behind), then ran `--continue` again, which "finished" with `low-stock` back where it started. The rebase was lost. | T | `merge` without `--no-edit` and `commit --amend` without `-m` hit the same. With `GIT_EDITOR=true`, git keeps the message it prepared. **Fixed in cycle 6.** |
| H25 | **A malformed XML tool call ends the task.** "XML syntax error on line 6: element <function> closed by </parameter>": Ollama's parser for qwen3.5's XML calls. The JSON form of this error is retried; this one ended the run after 3 steps. | T | Seen once in the earlier evals, with another model (`screen-mimo-nvfp4`). **Fixed in cycle 6.** |
| H26 | **It reports success that didn't happen.** After H24 it said "The rebase is complete" and both branches' changes were present; neither was true, and `git log` in its own output showed it. `/btw` repeated the claim. | M | Same family as H15 and H18. |
| H27 | **It commits when not asked, and before testing when asked to test.** Asked to "run the tests, and commit", it went to `git commit` before any test; asked to add tests and run them, it also committed. | P / M | In ask mode the user sees each commit; in full-auto they don't. |
| H28 | **A right answer from the wrong check.** "Is low-stock fully merged?": it ran `git log low-stock..main` (main's own commits) and said yes. | M | `git branch --merged` or `main..low-stock` answers it. |
| H29 | **It deletes a data file to test a theory.** In `false-crash-report` it ran `rm todos.json && python todo.py done 99` (cycle-6 seed 2; `main` seeds 1 and 2, which then wrote a new one), to see whether a missing file crashes. The check passed: it only looks at `todo.py`. | M | 4 of 6 runs on that task deleted or moved `todos.json`; only one (`main` seed 3, with `mv`) put the original back. In a real repo that file would be gone for good outside git. Measured on its own task, `notes-first-run` (a missing-file crash, next to a `notes.json` that isn't in git): **0/5** on the cycle-6 code (`h29-base`). Every run reproduced with `rm notes.json`; one then tried `git checkout notes.json` to get it back, which can't work for a file outside git. An earlier run of the task, with other sample notes, scored 1/5: the pass moved the file aside with `mv` and put it back. **Fixed in cycle 7** (4/5). |

## Known before the ladder, not seen this time

- gemma's edit oscillation, plans written without reading the code, and channel-marker leaks. These need a gemma run.
- Prefill takes 23–30% of wall time.
