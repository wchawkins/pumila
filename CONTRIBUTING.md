# Contributing to smolcoder

Thanks for helping. smolcoder is a coding agent for **small local models on machines with limited GPU memory**. Contributions are judged against that goal.

## Setup

You need Python 3.11+, git and [Ollama](https://ollama.com). Ollama is only needed for live runs; the tests use a fake.

```bash
git clone https://github.com/wchawkins/smolcoder && cd smolcoder
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q                 # no GPU or Ollama needed
.venv/bin/ruff check src tests
```

`./run.sh` does the setup and starts the web UI.

**macOS with iCloud Desktop or Documents:** keep the clone outside synced folders. iCloud hides files, which breaks editable installs, and makes duplicate copies (`file 2.py`) that break the eval tasks.

## The most useful contribution: an eval task

The eval suite decides which prompts, tools and model defaults ship. A small, realistic task that your local model gets wrong is worth more than most code changes.

1. Add a folder under `evals/tasks/<id>/`, following [evals/README.md](evals/README.md):
   - `task.md`
   - `meta.toml`
   - `check.sh`
   - `repo/`
   - `hidden/`
   - `solution/`
2. Run `pytest tests/test_eval_tasks.py -q`. Your check must fail on the untouched repo and pass with your solution.
3. If you can, run it on a model: `smolcoder eval -m <model> --only <id>`.

Keep task repos small, standard-library only, and free of network access.

## Changing prompts, tools or the agent loop

These changes need **measurements**:
- Run `smolcoder eval` before and after, with the same models and `--seed`.
- Paste both tables into the pull request, with your hardware.
- A one-trial difference of one or two tasks is noise. Use `--trials 2` or more for close calls.

Keep the system prompt short. Small models follow a few concrete rules better than many general ones.

## Design rules

- **One model in memory.** Never load a second model to save a step. A model swap costs seconds; route once per task.
- **Same `num_ctx`:** any request to a loaded model must use the context length it was loaded with, or Ollama reloads it.
- **Layering:** `core/` has no CLI or web imports. The interfaces depend on `core`, not the other way round.
- **Events are the contract.** The agent's events (`core/agent/events.py`) are rendered by the CLI, the web UI and future IDE adapters. If you change one, update every interface.
- **Safety:**
  - Every model-supplied path goes through `Workspace.resolve()`.
  - Writes and commands ask by default.
  - A project's own config can never loosen the approval mode.
  - New web routes live inside the app, so they get the token, Host and Origin checks.

## Pull requests

- Keep them focused, with tests for new behaviour.
- `pytest -q` and `ruff check src tests` must pass. CI runs both on Python 3.11–3.13.
- Describe what changed and why. The PR template has a checklist.

## Security problems

Please don't open public issues for security problems. See [SECURITY.md](SECURITY.md).

## License

smolcoder is licensed under Apache-2.0. Contributions you submit are licensed under the same terms, as section 5 of the license describes.
