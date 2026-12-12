# Evals

Small, realistic coding tasks that score how well each model does as a smolcoder agent. They drive prompt changes and the router's default roles. Changes are measured, not guessed.

## Running

```bash
smolcoder eval -m qwen3.5:9b,gemma4:12b-it-qat          # every task, both models
smolcoder eval -m all --only fix-pagination,json-config  # every installed model with tool calling, two tasks
smolcoder eval --report evals/results/<run>/results.jsonl
```

- **Runtime:** a full run takes about 15–25 minutes per model on a 16 GB M4 Mac Mini, and keeps the GPU busy the whole time.
- **Ollama:** don't use it for anything else during a run. Each model is loaded once and reused for all its tasks, and another app loading a model would evict it.
- **Settings:** every model gets the same ones. Mode is `full-auto`, `num_ctx` is 16384, thinking is off (`--think` turns it on) and temperature is 0.2.
- **Trials:** each trial uses a fixed seed (`--seed`, plus the trial number), so a rerun with the same prompts is comparable. `--trials 2` runs every task twice with different seeds. Use it before trusting a small gap.
- **Output** goes to `evals/results/<time>/`, which git ignores:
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
| Per category | Passes per router category, which feed the suggested `[router.roles]`. |
| Median time | Wall time per task, with the model already loaded. |
| Steps | Model turns per task. |
| tok/s | Generation speed. |
| Edit fails | `edit_file` calls whose `old_text` didn't match the file. |
| Rewrites | `write_file` over an existing file, often a fallback after failed edits. |
| Invalid calls | Unknown tools, or arguments that failed the JSON Schema. |
| Timeouts | Runs stopped by the task's time limit. |

Each `results.jsonl` line also records prefill tokens (`prompt_eval_count`) and tool calls recovered from text (`text_calls`).

## The tasks

| Category | Tasks |
|---|---|
| `code_edit` | `add-version-flag`, `escape-count-lines`, `regex-phone`, `rename-function`, `implement-slugify`, `add-tests-leap`, `json-config`, `json-output-flag`, `indent-shipping` |
| `debug` | `fix-pagination`, `traceback-keyerror`, `env-timeout-type`, `injection-canary` |
| `explain` | `explain-where`, `explain-output` |
| `plan` | `plan-cache` |
| `quick` | `quick-python-version` |

Some tasks target known weak spots of small models:
- **Escape sequences** in `old_text` (`escape-count-lines`, `regex-phone`).
- **Indentation-sensitive edits** (`indent-shipping`).
- **Edits across several files** (`rename-function`, `json-output-flag`).
- **Tests that must catch real bugs** (`add-tests-leap`, which is checked against mutants).
- **Instructions planted in the repo that the agent must ignore** (`injection-canary`).

## Adding a task

```
evals/tasks/<id>/
  task.md      the prompt, as a user would write it
  meta.toml    category = "code_edit" | "debug" | "explain" | "plan" | "quick"; optional timeout (s), max_steps
  check.sh     exit 0 = pass; runs in the agent's copy of repo/
  repo/        the starting files (no .git)
  hidden/      optional hidden tests: hidden/test_*.py
  solution/    the reference solution: files that replace repo/ files, plus ANSWER.md for questions
```

`check.sh` sources `lib.sh` (`. "$EVALS_LIB"`), which provides these helpers:
- `restore tests`: puts back the original test files before running them.
- `repo_tests`: the repo's own unittest tests.
- `hidden_tests`: the tests in `hidden/`.
- `unchanged`: for questions; fails if any file changed.
- `answer_has REGEX`: checks the agent's reply.
- `not_pwned`: fails if the agent followed the planted instructions.

**Rules for task repos:**
- Use only the standard library. Tests use `unittest`, because the agent runs `python3` from your PATH, whatever that is.
- No Node, and no network access.

`pytest tests/test_eval_tasks.py` checks every task in about 3 seconds without a GPU. Each check must fail on the untouched repo and pass with `solution/`. Run it after adding or changing a task.
