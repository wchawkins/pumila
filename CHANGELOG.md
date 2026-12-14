# Changelog

All notable changes to smolcoder. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/); before 1.0, a minor version may change behaviour.

## [Unreleased]

### Fixed

- A model another app had already loaded (Zed's own agent loads qwen3.5:9b at 262K) kept that app's context length: Ollama's MLX runner doesn't reload a model asked for at another `num_ctx`. smolcoder now checks before loading a model and before each request, and loads it again at its own context.

### Changed

- Long tasks re-read less of the prompt after the context fills up. When smolcoder trims old tool output, it now cuts deeper (to half the context) so it trims less often, removes output that a later call replaced first, shortens the text of old edits whose changes are already in the files, and goes by the token counts Ollama reports rather than an estimate. Each trim makes Ollama process the whole prompt again; on the tier 3 evals this time fell by about a third, with the same pass rate. An edit that copies a "[… removed …]" placeholder from the trimmed history is refused.
- The web UI has a look of its own: a logo, a pine and gold palette (every text colour passes WCAG AA, in light and dark), and a Theme menu (same as system, light or dark).
- The web UI opens on Agent, its main page. The other tab is now "Chat (no files)", and each page says in one line what it's for and points to the other. A new session suggests example tasks.
- Web approvals are harder to give by accident: the card no longer moves focus to Allow, and its buttons wake up after 0.6 s, so the Enter of the next task can't approve a change nobody read. Closing a session and Clear now take two clicks. A change's result appears under the approval card, not above it.
- While a web run starts, a line shows that the model is loading and for how long. Esc stops a run. Full auto shows a warning that stays visible, and the modes use the same long names everywhere.
- The web UI has three columns. On the left, "Open a project folder" with a folder browser: it lists the folders on this computer (names only), marks git repositories, and says when a folder is too broad or kept in sync by a cloud service; a typed path still works. In the middle, the conversation. On the right, a panel that's open by default: Models (it was a dialog), then for a session a live context meter (what fills the window, measured as the trimmer measures it, with the line it trims back to), the commands and tips, and what's new in the latest release. Its » button hides it to a strip at the window's edge, which brings it back; on narrow windows it floats over the page.
- The Models panel shows what's in memory (size and context) with an Unload button, and each installed model can be loaded on the spot: it unloads any other and becomes the model of the open session or chat. Models are tagged with what they can do (thinking, vision), "tested" for those measured on the eval ladder, and "Chat only" for those without tool calls, which can't run the agent.
- The web task box takes commands, like the terminal and editors: `/undo`, `/clear`, `/compact [focus]`, `/context`, `/mode`, `/model`, `/think` and `/help`, with suggestions as you type `/`.
- New chats use a 16K context, the size smolcoder is tested at (it was 8K). Existing chats keep theirs.
- When Ollama isn't running, the web UI says so instead of "No models installed", and its wording no longer assumes a Mac.
- Releases now check the PyPI install on Ubuntu, Windows and macOS themselves, once PyPI's index lists the new version. Before, that check never started on its own.

## [0.2.0] - 2026-12-13

### Added

- `smolcoder acp`: the agent in editors that speak the Agent Client Protocol (Zed, JetBrains IDEs, and VS Code with the community ACP Client extension). Replies, tool calls and approval diffs show in the editor; approvals, model and thinking are editor menus; `/undo`, `/clear`, `/compact`, `/context` and `/jobs` work as in the terminal. Commands still run in smolcoder's sandbox, and files are read from disk.

### Fixed

- After `/undo` (CLI, web UI and editors), the model is told with your next message which files were restored. Before, its history still showed the undone changes, and it would make them again.
- `/undo` no longer lists caches such as `__pycache__/` that a test run left behind; it still restores them.
- `install.sh` runs nothing if its download is cut short: everything is in a function called on the last line.

### Changed

- Releases build the package in a job of its own, with only a pinned, hash-checked build tool installed; tests and package checks run in separate jobs.
- A new workflow installs each release from PyPI with the installers on Ubuntu, Windows and macOS. It also runs by hand, and on pull requests that change an installer.

## [0.1.0] - 2026-12-13

The first public release.

### Added

- **Packaging:**
  - one-line installers, `install.sh` (macOS, Linux) and `install.ps1` (Windows). They install smolcoder with uv, and offer Astral's official uv installer, only after a yes, if uv is missing. Then they offer to run `smolcoder setup`.
  - a release workflow: a `v*` tag runs the tests, builds the package, publishes it to PyPI with Trusted Publishing (after approval in the `pypi` environment) and attaches the installers to a GitHub Release.
  - CI builds the package on every pull request and installs it with the installers on Ubuntu and Windows.
  - `run.ps1`, the Windows twin of `run.sh`, for contributors.
- **`smolcoder setup`** gets a machine ready and asks before every change:
  - checks that Ollama is installed and running; if it's missing, shows Ollama's own installer command (from ollama.com) and runs it only after a yes;
  - reads memory and free disk space, suggests the model that fits (`qwen3.5:9b` at 16 GB, `qwen3.5:4b` below), downloads it with a progress bar and checks it supports tool calls;
  - checks for git, and on Windows for Git Bash;
  - `--check` only reports, and exits non-zero if something is missing.
  - The suggested models live in one place, shared with the web UI.
  - When Ollama or the model is missing, the CLI, `serve` and the web UI point to it.
- **Windows support**, natively:
  - agent commands run in Git Bash when Git for Windows is installed, otherwise in PowerShell, and the model is told which;
  - each command runs in a Job Object, so nothing it starts outlives it or smolcoder;
  - Windows path forms (`/c/x`, `C:\x`) are understood, and NTFS alternate data streams refused;
  - CI runs the whole test suite on Windows.
- **Agent engine** (`smolcoder.core`):
  - an async event stream shared by every interface;
  - seven tools: read in windows, list, search, repo map, search/replace edits, write, run commands;
  - JSON Schema checks on tool arguments, and recovery of tool calls written as text;
  - context budgeting, with history compaction.
- **Safety:**
  - a workspace sandbox (symlink-safe paths, secrets refused, `.git/` read-only);
  - approval modes: read-only, ask, auto-edit, full-auto;
  - scrubbed command environments;
  - undo through git checkpoints on hidden refs.
- **CLI:** `smolcoder` (interactive) and `smolcoder run "task"`, with terminal approvals and diffs.
- **Web UI:** `smolcoder serve` adds an Agent tab with streamed tool calls, diffs, Allow/Deny, Stop and Undo. It's protected by a server token, plus Host and Origin checks.
- **One model in memory:** switching models unloads the others first; preloads use the context length of the request that follows.
- **Model router** (`model = "auto"`):
  - routes once per task: rules first, then a classifier on the already-loaded model;
  - switches only when the gain beats a configurable margin;
  - explains every choice.
- **Eval suite** (`smolcoder eval`, `evals/`):
  - 17 tasks across five categories, scored by hidden tests;
  - reference solutions, with a test that every check fails without the solution and passes with it;
  - reports and suggested router roles.
- **Repository:** CI on Python 3.11–3.13, Dependabot, issue and PR templates, CONTRIBUTING and SECURITY.

### Changed

- **CLI:**
  - On start, the interactive session checks that Ollama is running and the model is installed and can call tools, and says how to fix it, instead of failing on the first task.
  - Replies render as markdown in a terminal (plain text when piped), one finished block at a time.
  - In `auto-edit` and `full-auto`, edits and file writes are shown as diffs after they're made.
  - `smolcoder run` adds piped input to the task (`pytest | smolcoder run "fix the failing test"`), and asks for approvals on the terminal when stdin is piped.
  - `smolcoder run` exits with 3, not 0, when actions were declined because no one could approve them.
  - Approvals are a question with a short menu ("Run this command?" Yes / Yes, and don't ask again for commands this session / No, and tell it what to do instead / Stop the task), answered with the arrow keys, a number, or y, a, n and s. Once answered, it shrinks to one line ("Run this command? Yes"). The summary line shows the elapsed time.
  - The agent can start dev servers and watchers in the background (`run_command` with `background: true`): smolcoder shows the address, keeps them running, lists them in `/jobs`, and stops them, with everything they started, when the session ends or the terminal closes. Before, it couldn't run a server at all, so a web app it built couldn't be opened.
  - Typing `/` suggests the commands, with a short description each, and then their options.
  - Each action is one line in plain words once it's done ("Read app.py (40 lines)", "Searched for "timeout": 3 matches in 2 files", "Ran pytest -q: 3 passed in 0.02s"), instead of the tool's name and arguments followed by its raw output.
  - A finished task ends with "✓ Done in 12 s". A reply that ends with a question has no closing line, since it's waiting for you. Steps, tokens and speed moved to the new `/stats`.
  - While smolcoder works, a spinner says what it's doing ("Thinking", "Running pytest -q") and, after a few seconds, for how long.
  - `/context` breaks the context window down by category and lists the largest items, instead of one total.
  - New `/compact [focus]` summarises the conversation on demand, and `/init` drafts an `AGENTS.md` from the project's files.

- `edit_file` forgives copied line numbers, indentation slips and collapsed blank lines, but only when the match is unique. In the evals, this cut gemma4:12b-it-qat's failed edits from 36 to 2.
- The system prompt asks the model to check each requirement before finishing, and to act rather than announce what it will do next.

### Fixed

- **Line endings:** editing or rewriting a CRLF file keeps it CRLF (it used to need a loose match and mixed LF lines in); diffs and command output no longer carry stray `\r`.
- **Undo** is byte-exact under `core.autocrlf` (Git for Windows' default), and a file it can't restore no longer stops it halfway: it restores the rest and keeps the checkpoint so undo can be retried.
- **Text encodings** are explicit UTF-8 everywhere, instead of the system default (cp1252 on most Windows machines).
- `OLLAMA_HOST` is read the way Ollama reads it: `0.0.0.0` or `myhost` without a port means port 11434, and a listen-everywhere address connects to this machine.
- A filesystem root (such as `C:\`) is refused as a workspace, like `/` already was.
- Secret files and `.git/` are recognised whatever their case (`.ENV`, `.GIT/config`): macOS and Windows filesystems ignore case.
- A tool call that Ollama can't parse as JSON now goes back to the model as a retry, instead of ending the run.
- A reply that keeps repeating the same line is cut off, and the model is asked to act. Before, a model could talk in circles for minutes without calling a tool.
- A model that makes the same tool call and gets the same result several times in a row is told so; after five, the run stops. Before, it could repeat the call until the step limit.
  In a 2-trial check on the tasks where loops had appeared, gemma4:12b-it-qat went from 4 to 6 passes out of 6.
- Stopping a reply early now closes the connection, so Ollama stops generating it.
- `AGENTS.md` or `SMOLCODER.md` is loaded only if it's a file inside the project. Before, a symlink in a cloned repo could pull another file, outside the project, into the system prompt.

[Unreleased]: https://github.com/wchawkins/smolcoder/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/wchawkins/smolcoder/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/wchawkins/smolcoder/releases/tag/v0.1.0
