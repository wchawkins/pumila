## What and why

<!-- What does this change, and what problem does it solve? Link the issue if there is one. -->

## How it was tested

- [ ] `pytest -q` passes
- [ ] `ruff check src tests` is clean
- [ ] For changes to prompts, tools or the agent loop: eval results before and after (`smolcoder eval`, same seed), pasted below

<!-- Paste the eval table here, with the models and hardware you used. -->

## Checklist

- [ ] `core/` still has no CLI or web imports
- [ ] If an agent event changed: the CLI, the web UI and the editor adapter all render it
- [ ] New paths from the model go through `Workspace.resolve()`; new routes live inside the app (so they get the token checks)
