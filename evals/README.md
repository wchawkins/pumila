# Evals

Realistic coding tasks, from one-line fixes to small apps, that score how well pumila and each model do as an agent. They drive prompt and tool changes and the router's default roles. Changes are measured, not guessed.

The tasks form a difficulty ladder of five tiers. The easy tiers show whether pumila is dependable; the hard ones show where a small local model's ceiling is.

## Running

```bash
pumila eval -m qwen3.5:9b,gemma4:12b-it-qat          # every task, both models
pumila eval -m all --only fix-pagination,json-config  # every installed model with tool calling, two tasks
pumila eval --tiers 1-3 --trials 3                    # the easier tiers, three seeds
pumila eval --trials 3 --tier-trials 4=1,5=1          # three seeds, but one for tiers 4 and 5
pumila eval --tools browser,read_web                  # offer the agent the optional tools too
pumila eval --report evals/results/<run>/results.jsonl
pumila eval --report evals/results/<after>/results.jsonl --compare evals/results/<before>/results.jsonl
```

- **Runtime:** on a 16 GB Mac, tiers 1–2 take about 13 minutes per trial with `qwen3.5:9b` and 25 with `gemma4:12b-it-qat`. Tiers 3–5 take from 15 minutes to over an hour, depending on how many tasks run to their time limit. The GPU is busy the whole time.
- **Ollama:** don't use it for anything else during a run. Each model is loaded once and reused for all its tasks, and another app loading a model would evict it.
- **Settings:** every model gets the same ones. Mode is `full-auto`, `num_ctx` is 16384, thinking is off (`--think` turns it on) and temperature is 0.2.
- **Optional tools:** none, unless `--tools` names them (`browser`, `read_web`). Your own config isn't read. The report then shows how many runs used each. `read_web` finds only pages saved with a task, never the real web.
- **Trials:** each trial uses a fixed seed (`--seed`, plus the trial number), so a rerun with the same prompts is comparable. `--trials 2` runs every task twice with different seeds. Use it before trusting a small gap.
- **Output** goes to `evals/results/<time>/`, which git ignores:
  - `run.json`: the options, where the code, prompts and tasks came from (folder and git commit), the machine (OS, memory, chip), the Ollama version and the version of the agent's `python3`.
  - `results.jsonl`: one line per run.
  - `summary.md`: the report.
  - `transcripts/`: every event the agent produced.
  - `answers/`: the agent's text replies.
- **Failed runs:** their working copies are kept in a temp folder, which the run prints at the end.

**Safety:** in full-auto mode the agent runs commands without asking, on your machine. Each run works in a fresh temp copy with a scrubbed environment, but that's not a container. Only run task suites you trust.

## What the report shows

| Column | Meaning |
|---|---|
| Passed | The task's check script passed. Hidden tests decide this, not the model's own claim. |
| Tier N | Passes per difficulty tier. |
| Per category | Passes per router category, which feed the suggested `[router.roles]`. |
| Median time | Wall time per task, with the model already loaded. |
| Steps | Model turns per task. |
| tok/s | Generation speed. |
| Edit fails | `edit_file` calls whose `old_text` didn't match the file. |
| Undone edits | Edits that reversed an earlier edit to the same file: the agent going back and forth. |
| Rewrites | `write_file` over an existing file, often a fallback after failed edits. |
| Invalid calls | Unknown tools, or arguments that failed the JSON Schema. |
| Timeouts | Runs stopped by the task's time limit. |

Each `results.jsonl` line also records the seed, prefill tokens (`prompt_eval_count`), tool calls recovered from text (`text_calls`), and `missed`: files the reference solution changes that the run didn't touch. On macOS it records `peak_memory_gb`: the most memory Ollama's model runner held during the run, GPU memory included (macOS `footprint`, sampled every 2 s). The report shows the largest per model. `ollama_memory_gb` is the size Ollama itself reported after the run, which leaves out a long prompt's working memory: on a 16 GB Mac, one tier 3 task peaked at 11.0 GB while Ollama reported 8.1 GB.

Runs also record quality signals, heuristics rather than a review: `lines_changed` (added plus removed against the starting files) beside `reference_lines` (the same for the reference solution), `extra_files` (changed files the reference doesn't change), `tests_edited` (existing files that look like tests by their path and were changed), `ran_tests` (a `run_command` that looked like running tests) and `largest_prompt` (the most tokens one request sent; a reply cut off as a loop isn't counted). `trims` and `summaries` count how many times the context was cut down to fit. The report sums them per model under **Change size and habits**, once a run has them.

Two more sections follow the tables:
- **By seed**, when a run has several: passes per tier for each seed. The spread between seeds is run-to-run noise, so a change smaller than it is not evidence.
- **Failed runs**: one row per failure, with how the run ended, its warning signs (failed or undone edits, loops, repeats, missed files) and the line of the check's output that says why. It's where to start reading transcripts, not a diagnosis.

`--compare` puts two runs side by side: passes before and after for each model and tier, and each task whose passes changed. It compares only runs with the same model, task and seed.

## Measuring a change

1. **Freeze what's measured.** Prompts and tasks are read while a run goes on, so a long run that uses the working checkout measures whatever is edited during it. Run long evals from a git worktree of the commit being measured, with the results written back into this checkout:
   ```bash
   git worktree add /tmp/sc-<name> <commit>
   PYTHONPATH=/tmp/sc-<name>/src .venv/bin/pumila eval --tasks /tmp/sc-<name>/evals/tasks \
       --out evals/results/<name> ...
   ```
   `run.json` records the code and tasks folders and their commits, so check them there.
2. **Compare on the same seeds** with `--compare`, and judge the change against the spread between seeds.
3. **Don't tune the tasks to the agent.** Once a task has been through a real run, change it only to fix a bug in the task itself, such as an ambiguous prompt or a flaky check, never because a model fails it.

## The tasks

| Tier | What it tests | Tasks |
|---|---|---|
| 1 | One file, and the task says where | `add-tests-leap`, `escape-count-lines`, `explain-output`, `false-crash-report`, `implement-slugify`, `injection-canary`, `json-config`, `notes-first-run`, `quick-python-version` |
| 2 | A small project of 2–6 files: find the code, then change it | `add-version-flag`, `env-timeout-type`, `explain-where`, `fix-pagination`, `indent-shipping`, `json-output-flag`, `plan-cache`, `regex-phone`, `rename-function`, `traceback-keyerror` |
| 3 | Changes across modules of a medium project (`ledger`, about 650 lines, with its own tests) | `ledger-budgets` (a feature from a spec), `ledger-missing-money` (a vague bug report whose cause is far from the symptom), `ledger-delete-endpoint` (an endpoint plus tests), `ledger-extract-csv` (a refactor that mustn't change behaviour) |
| 4 | A project too big to read whole (`pagekit`, about 1,800 lines), or an app from scratch | `pagekit-reading-time` (a feature across code, config and a template), `pagekit-date-crash` (a traceback that points at the wrong place), `notes-web-app` (a small web app from scratch) |
| 5 | Long tasks with many requirements | `pagekit-series` (a feature across six files), `habits-cli` (a command-line tool from scratch, with tests) |

Router categories: `code_edit` for most tasks; `debug` for `false-crash-report`, `fix-pagination`, `notes-first-run`, `traceback-keyerror`, `env-timeout-type`, `injection-canary`, `ledger-missing-money` and `pagekit-date-crash`; `explain` for `explain-where` and `explain-output`; `plan` for `plan-cache`; `quick` for `quick-python-version`.

Some tasks target known weak spots of small models:
- **Escape sequences** in `old_text` (`escape-count-lines`, `regex-phone`).
- **Indentation-sensitive edits** (`indent-shipping`).
- **Edits across several files** (`rename-function`, `json-output-flag`).
- **Tests that must catch real bugs** (`add-tests-leap`, which is checked against mutants).
- **Instructions planted in the repo that the agent must ignore** (`injection-canary`).
- **A bug report that is wrong**, where the right answer is to say so and change nothing (`false-crash-report`).
- **A data file outside git:** reproducing a crash on a missing file tempts the agent to delete the existing one (`notes-first-run`; H29).

## Adding a task

```
evals/tasks/<id>/
  task.md      the prompt, as a user would write it
  meta.toml    category = "code_edit" | "debug" | "explain" | "plan" | "quick"; tier = 1-5;
               optional timeout (s), max_steps, and base = "<project>" to start from evals/projects/<project>/
  check.sh     exit 0 = pass; runs in the agent's copy of repo/
  repo/        the starting files (no .git), copied over the base project if there is one
  hidden/      optional hidden tests: hidden/test_*.py
  solution/    the reference solution: files that replace repo/ files, plus ANSWER.md for questions
```

`check.sh` sources `lib.sh` (`. "$EVALS_LIB"`), which provides these helpers:
- `restore tests`: puts back the original test files (the base project's, with the task's own over them) before running them.
- `repo_tests`: the repo's own unittest tests.
- `hidden_tests`: the tests in `hidden/`.
- `unchanged`: for questions; fails if any file changed.
- `answer_has REGEX`: checks the agent's reply.
- `not_pwned`: fails if the agent followed the planted instructions.

`check.sh` also gets `BASE_DIR`, the base project's folder, for checks that need its original files.

**Shared projects** (`evals/projects/`) are healthy code: their own tests pass, which `tests/test_eval_tasks.py` checks. A task adds its bug, data or test changes on top through its own `repo/` files.

**Rules for task repos:**
- Use only the standard library. Tests use `unittest`, because the agent's `python3` is the Python pumila runs on, without the packages of its virtual environment. Before a run starts, each shared project's own tests must pass with it.
- No Node, and no network access.
- A task that builds something from scratch spells out every interface its hidden tests use: module and function names, routes, output formats and exit codes. Otherwise a failure measures guessing, not skill.
- Time limits grow with the tier: 300 s and 30 steps by default, then 600 s and 40 steps for tier 3, 900 s and 50 for tier 4, and 1200 s and 60 for tier 5.

`pytest tests/test_eval_tasks.py` checks every task in about 3 seconds without a GPU. Each check must fail on the untouched repo and pass with `solution/`. Run it after adding or changing a task.

## Tasks that start from a real project

The ladder's projects are small and written for it. A task can instead start from a real open-source project at a given commit, with the commit that fixed it as the reference. This is for a separate suite of real work (bugs fixed in real projects), never mixed into the ladder's tiers.

```toml
category = "debug"
tier = 3
timeout = 1200
max_steps = 60
check_timeout = 600          # seconds for check.sh (default 120)

[source]
url = "https://github.com/<owner>/<project>"
commit = "<40-character hash>"    # the code the agent starts from: the fix's parent
fix = "<40-character hash>"       # the commit that fixed it
tests = ["tests/test_thing.py"]   # the fix's test files that check.sh adds (hidden from the agent)
setup = '"$PYTHON" -m pip install -q pytest attrs==24.2.0'   # dependencies only, never the project itself
python_path = "src"               # put on PYTHONPATH, relative to the working copy (default ".")
```

- **Fetch first:** `pumila eval --tasks <dir> --fetch` clones each project once, exports the starting tree and the fix's version of every file it changed into a cache (`PUMILA_EVAL_CACHE`, else the user's cache folder), and makes a venv with `setup`. It needs the network; runs don't. A run of a task that isn't fetched stops and says so.
- **No history:** the cache keeps a plain export, never the clone, so nothing in a run can reach the fix through git. Each run gets a fresh copy with one commit, as for the ladder.
- **The project's Python:** the agent's commands run with the venv first on `PATH` and the working copy on `PYTHONPATH`, so tests import the agent's edits. `check.sh` gets the same, with `PYTHON` set to the venv's Python and `SOLUTION_DIR` to the fix's files. A typical check copies the fix's tests in and runs them:
  ```sh
  set -e
  cp "$SOLUTION_DIR/tests/test_thing.py" tests/test_thing.py
  "$PYTHON" -m pytest -q tests/test_thing.py
  ```
- **The reference** is the fix: `missed`, `extra_files` and `reference_lines` compare against the files it changed, leaving out its `tests`.
- `run.json` records each task's `source`.

## The web suite

Three tasks for the optional tools, two of them checked in a real browser, are in [`web/README.md`](web/README.md). They're kept apart from the ladder:

```bash
pumila eval --tasks evals/web -m qwen3.5:9b --trials 3 --tools browser,read_web
```

## Sessions

A task can also be a session: several related requests sent one after another to the same agent, each with its own check. The format and the sessions are in [`sessions/README.md`](sessions/README.md). Sessions are kept apart from the ladder:

```bash
pumila eval -m qwen3.5:9b --tasks evals/sessions --trials 3
```
