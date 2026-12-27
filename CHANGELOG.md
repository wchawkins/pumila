# Changelog

All notable changes to pumila, called smolcoder before 0.4.0. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/); before 1.0, a minor version may change behaviour.

## [Unreleased]

### Added
- An optional browser tool: the agent opens a page of the app it's working on in headless Chrome, reads it as text with its console errors and failed requests, clicks and types. It reaches only servers on this computer. It's off by default: install `pumila-ai[browser]` and set `browser = true` in your own config (a project's config can't). Offered it and `read_web`, `muse-glimmer-1.5:30b-nvfp4` passed all 15 tier 4–5 runs, as it did without them. No other model has been measured with them.
- An optional tool that reads public web pages as text (`read_web = true` in your own config). It asks for each page, or once per site, and refuses addresses on your computer or network.
- `pumila eval --tools browser,read_web` offers the agent the optional tools, so a run with them can be compared with one without. The report shows how many runs used each and how many calls failed, and `--compare` says which tools each run had. In an eval, `read_web` finds only pages saved with the task, never the real web.
- Evals: a small suite for those tools, `evals/web`, kept apart from the ladder: a page stuck on "Loading…", a small feature with a trap that shows only in a browser, and a parser for a format described on linked web pages.

### Changed
- The README recommends Ollama 0.40.26 or later for `muse-glimmer-1.5:30b-nvfp4`: its long sessions took 44 minutes there against 124 on 0.40.25, which kept losing its prompt cache.

### Fixed
- `pumila eval`: the agent's `python3` is now the Python that pumila runs on, on every machine. On a Mac whose own `python3` is 3.9, the agent couldn't run the `pagekit` project or its tests, so tier 4–5 scores measured there may be too low. A run now stops before it starts if a shared project's own tests fail, and `run.json` records the version.
- `pumila eval`: the agent's commands could reach the hidden tests and reference solutions, which lie on the same disk (no recorded run opened one). They no longer inherit the runner's `PYTHONPATH`, which named the checkout that holds them, and on macOS they now run in a sandbox (`sandbox-exec`) that can't read or write the task folders or the results. `run.json` records whether the sandbox was in place; on other systems the run says that it wasn't.

## [0.9.0] - 2026-12-21

### Changed
- On a Mac with 64 GB or more, `pumila setup` suggests `muse-glimmer-1.5:30b-nvfp4` (a 19.3 GB download) in place of `qwen4:35b-a3b-nvfp4`, which it still offers as the faster choice. In long sessions of eight requests at 64K, muse passed all 48 requests in three tries, against 21 to 35 for qwen4, and it passed all 30 runs of tiers 4–5 against 15. It took about twice as long or more, and it always thinks. Your config is unchanged.
- Model suggestions follow the measurements on a 16 GB Mac. The web UI no longer lists `gemma4:e4b`: fast, but it passed 34 of 69 tier 1–3 runs, against 59 for `qwen3.5:9b`. `gemma4:12b-it-qat` is no longer described as higher quality: it passed 47 of 69, more slowly.

### Fixed
- Web UI: Load, with no project open, loaded a model at 16K even where the agent uses another context (64K on a 64 GB Mac, or your config's `num_ctx`), so Ollama loaded it again for the first task. It now loads at the agent's context.
- Web UI: the Commands card said editors have `/stats` and `/init`; they're only in the terminal.
- The source archive carries `evals/sessions`, `evals/realwork` and `legacy/smolcoder`, which its tests need.

## [0.8.0] - 2026-12-20

### Changed
- On a Mac with 64 GB or more, pumila uses a 64K context by default, and `pumila setup` suggests `qwen4:35b-a3b-nvfp4` (a 35.9 GB download) and offers to make it the default. In sessions of eight requests on a 64 GB Mac, 64K passed about as many as 32K and 128K and finished about twice as fast as 32K. Your config, `/context` and `/model` still decide.
- `pumila setup` and the web page suggest only models that fit this Mac's memory. `/context` notes a size only above the largest measured on Macs like yours (128K on 64 GB).

### Added
- The PyPI page links to the website, [pumila.dev](https://pumila.dev): a guide for first-time users, which Mac you need, and benchmarks.
- Evals: a task can start from a real open-source project at a given commit, with the commit that fixed it as the reference (`[source]` in `meta.toml`). `pumila eval --fetch` puts each project, the fix's files and a venv for its dependencies in a cache; runs then work offline and never see the fix's history. It's the groundwork for a suite of real work, kept apart from the ladder.
- Evals: each run records quality signals, shown under "Change size and habits": lines changed against the reference solution's, files it changed that the reference doesn't, tests edited, whether it ran the tests, and the largest prompt it sent.
- Evals: sessions, several related requests sent one after another to the same agent, as over a morning's work (`evals/sessions`, kept apart from the ladder). Each request has its own check, run on a copy so its hidden tests never reach the agent, and the report scores sessions request by request, recall requests (those that refer back to earlier work) on their own. The first two sessions are eight requests each, on `ledger` and on `pagekit`.
- Evals: a session request whose check fails has its own tests run again without the project's, recorded as `own_tests_passed` and in the report's "Own tests passed" column, so a bug left by an earlier request no longer hides whether a later one built its feature.
- Evals: each run records how many times the context was trimmed and summarised to fit.
- Evals: each run records the Ollama version in `run.json` and prints it at the start, and `--compare` warns when the two runs used different versions, since a new Ollama can change speed on its own.

### Fixed
- Evals: the peak memory of models that Ollama runs with its llama.cpp server (GGUF models such as `gpt-oss:20b`) was recorded as 0. It's now measured like the others.

## [0.7.0] - 2026-12-18

### Changed

- The web page's folder browser is a tree, like VS Code's explorer: a click selects a folder and folds it open or shut in place, double-click or Enter opens it as the project, and the arrow keys move, unfold and fold. A recent project or a typed path shows up selected in its own folder.
- On the web page, the Commands, Tips and What's new cards in the right panel stay folded to their headings until clicked, which leaves room for the models and the context meter.

### Added

- `/context 32k` sets the context window's size for the session, in the terminal, the web page and editors (where it's also a "Context" setting next to Model). Bigger Macs can give the model more room without editing the config; a size above what's been measured to work on a Mac with your memory comes with a note. To keep a size, set `num_ctx` in your config.

### Fixed

- When the model ran out of GPU memory mid-task (seen at 32K on a 16 GB Mac), the task ended with Metal's error. pumila now halves the context, reloads the model and carries on with the same step, at most twice a task and never below 8K, and says so.

## [0.6.0] - 2026-12-17

### Fixed

- To check a crash on a missing file, the agent deleted the real one with `rm`, even when it was a data file git ignores, which nothing can bring back, not even `/undo`. pumila now refuses that command before it runs and tells the model to move the file aside and back instead. Files the agent made itself, caches, build folders and anything git can restore may still be deleted.
- The web page's logo still said "smolcoder".
- In the web UI, an approval card left waiting when you pressed Stop kept its buttons, which then only said "No pending approval"; it now says the action wasn't run. A stopped task no longer reads "0 steps · 0 tokens".
- pumila's undo snapshots stayed in a git repo after the session ended, under `refs/pumila/checkpoints/`, and showed in `git log --all` (a model asked for the history read them as real commits). A session now deletes its own when it closes. To clear those left by earlier versions, smolcoder's included: `git for-each-ref --format='delete %(refname)' refs/pumila/ refs/smolcoder/ | git update-ref --stdin`.
- Two sessions in the same repo (say the terminal and an editor) could give an undo snapshot the same name when they took one in the same second, so one replaced the other and `/undo` could restore the wrong session's.
- In a folder that became a git repo during the session (the agent ran `git init`), `/diff` said "Not a git repo" and showed only the files the agent wrote, and `/status` said "not a git repo". Changes after that now use git snapshots, so `/diff` also shows what commands changed, and `/undo` still goes back through the changes from before.
- `/stats` showed the prompt as "Read 21,661 prompt tokens in 2 s", which looked like 10,000 tokens a second. Ollama's count includes the part of the prompt it reused from the step before; `/stats` now gives the tokens sent and the processing time separately.
- `git rebase --continue` failed in the agent's commands ("Terminal is dumb, but EDITOR unset"): git wanted an editor for the commit message. In a test, the agent's workaround lost the rebase. Commands now run with `GIT_EDITOR=true`, so git keeps the message it prepared for a rebase, a merge or an amend; a plain `git commit` without `-m` still stops.
- `/undo` after a turn that made a commit put the files back and said nothing about the commit, which stayed, so the next commit recorded the reverse. It now says when commits were made or the branch changed since that turn, and gives the `git reset` that drops the commits; it still changes only files itself. In the terminal, in editors and in the web UI.
- A malformed tool call from qwen3.5, which writes its calls as XML, ended the task with "XML syntax error". The model now gets another try, as it already did for the JSON form of that error.
- In a git repo with no `.gitignore`, the file list the agent sees (`list_dir`, `repo_map`, `search`) included `__pycache__` and other cache folders a test run had made. Untracked files in those folders are now left out; tracked files are always listed.

## [0.5.0] - 2026-12-16

### Added

- Settings by memory on Apple Silicon Macs: a table of the model and context size for 8 GB, 16 GB and 24 GB or more. Only the 16 GB row has been measured, and it matches the defaults, so nothing changes by itself yet. On a Mac with another amount of memory, `pumila setup` suggests that row's context size and sets it only after a yes. `/status` names "this Mac" when a measured row set a value.
- Evals record how much memory the model used: on macOS, the peak memory of Ollama's model runner during each run, GPU memory included, and the machine each run was made on. The report shows the peak per model. It's what decides whether a larger context fits a Mac with less memory.

### Changed

- Model sizes in `pumila setup`, the web UI and the README are the download a Mac gets, rechecked on ollama.com: `qwen3.5:9b` 7.6 GB (was 6.6, the size of another build), `gemma4:e4b` 9.5 GB, `qwen3.5:4b` 4.0 GB. Setup's free-space check uses them.
- The README puts the Mac first: installing, which tag to pull, and which model suits how much memory.

## [0.4.0] - 2026-12-15

### Changed

- **smolcoder is now pumila.** Install `pumila-ai` (`uv tool install pumila-ai`, or the installers), and run `pumila`; the repository is now github.com/wchawkins/pumila (the old address forwards). An editor that starts `smolcoder acp` needs `pumila acp` instead. Nothing you have is lost: your chats and settings are still read from smolcoder's folders while there's no pumila folder, a project's `SMOLCODER.md` and `.smolcoder/config.toml` still work (a `.pumila/config.toml` takes the place of the second), and the `SMOLCODER_*` environment variables are still read, with `PUMILA_*` ones winning. Undo snapshots made before the rename stay in `refs/smolcoder/` and aren't used.
- The agent reads several files at once and checks its work with the tests rather than by running the program by hand, again and again. On the hardest eval tasks that took runs from a median of 32.5 steps to 23.5 at the same pass rate.

### Added

- `/diff` in the terminal: what the agent's last turn of changes changed, as a list of files with lines added and removed, then the diff (the first 400 lines). `/diff session` shows everything since its first change in this session. In a git repo it compares with the snapshot `/undo` would go back to, so it also shows what the agent's commands changed (a formatter, a generator), but not changes made before that turn; it says when the result includes changes you made yourself with `!`. Outside git it shows the files the agent wrote.
- `/btw question`, in the terminal, in editors and in the web UI: a side question answered from the conversation so far (what did it change, why did it pick that file, what did my `!!` command print) without adding the question or the answer to the conversation, so the agent's next step isn't distracted by it. The model can't use tools for it; when it tries, you're told to ask it as a task. It works between tasks, not while one is running. It costs little: the conversation is already processed, and asking doesn't make the next task process it again.
- `!command` in the terminal session runs a command yourself, in the project folder, without asking; the model doesn't see it. `!!command` also shows its output to the model with your next message, so you can run the tests and say "fix that". Ctrl+C stops a command, and the time limit is an hour, so long installs and test runs finish. If `/undo` would also put back files you changed with `!` since the agent's last change, it says which and asks you to type it again. The hints for terminal commands typed as tasks (`ls`, a script's path) now suggest `!`.
- `/status`, in the terminal and in editors: the version and how to update, the model and whether it's in memory, the approval mode, thinking, the context size and how full it is, Ollama's address and version, the config files read and the project's instructions file. Each setting says where it came from: the default, your config, the project's, the command line, or a change made in this session.
- The terminal session answers some inputs itself instead of starting the agent: a command typed without its slash (`init` → "Did you mean /init?"), terminal commands such as `smolcoder --version`, `ls` or a script's path, and questions about smolcoder's version or how to update it. `/help` shows the version and how to update.

### Security

- A project's own `.smolcoder/config.toml` is checked: it can lower the context but not raise it above yours (a larger one can run a 16 GB Mac out of GPU memory), it can't choose an Ollama cloud model (that would send the project's code off this computer), and it must be a file inside the project, not a link to one elsewhere. A setting of the wrong type or out of range, from any config, is skipped with a note instead of stopping smolcoder, and so is a file that isn't valid TOML.
- The agent won't write a file that's hard-linked to another (package managers link files from their caches into `.venv` and `node_modules`): the change would reach the other copy too, maybe outside the project.
- Undo checkpoints use the project folder as git's work tree, even when the repository's config (`core.worktree`) or a `.git` file points somewhere else.
- When Ollama can't be reached, the web UI gets a fixed message rather than the error's own text; the server's log keeps the details.

### Fixed

- A reply from the model with no tool call and no text ended the task as done. With thinking on, the model sometimes plans its next steps in its thinking and then sends nothing; it's now asked once to carry on.
- A server the agent started with `background: true` and a trailing `&` stopped at once: the shell put it in the background and exited, and the server was stopped with it. The `&` is now left out, and the model is told so. In the evals this cost several steps of failed `curl`s in most runs of one tier-3 task.
- In a git repo, `/undo` could miss a file the agent changed: one rewritten at the same size within the same second as git's index was last written. smolcoder's snapshot then recorded the old content, so undo left the file as it was. The snapshot now keeps git's own check for such files.
- `/stats` and the web UI's line at the end of a task showed the whole session's steps and tokens as the last task's (a one-step task could report 9 steps). The task's own numbers are shown now.
- The release's install check waited for PyPI by asking it directly, then installed with uv, which could still see an older copy of PyPI's index (0.3.0's Ubuntu check failed this way). It now waits by asking through uv.
- Python virtual environments are left out of the agent's listings and searches, and of `/init`'s scan, whatever their folder is called (one has a `pyvenv.cfg`). Before, only `venv`, `.venv` and `env` were skipped: a project with a virtualenv named otherwise showed thousands of library files, and searches found matches inside installed packages. A virtualenv opened by name is still listed.
- Windows: a command the agent ran could keep running after a timeout, Stop, or the end of the session. Git Bash's `bash.exe` starts the real bash, and when it did so before smolcoder had put it in its process group, the real bash and the command were left outside it. The shell now starts paused until it's in the group.

## [0.3.0] - 2026-12-14

### Added

- A new web UI layout in three columns: open a folder on the left, the Agent conversation in the middle, and a panel on the right that's open by default. Its » button hides it to a strip at the window's edge, which brings it back; on narrow windows it floats over the page.
- A folder browser for opening a project in the web UI: it lists the folders on this computer (names only), marks git repositories, and says when a folder is too broad or kept in sync by a cloud service. Click a folder to go inside it; the Open button names the folder it will open. A typed path still works.
- A Models panel (it was a dialog): what's in memory, its size and context, with Unload; Load for each installed model, which unloads any other and becomes the model of the open session or chat; tags for what each model can do, "tested" for those measured on the eval ladder, and "Chat only" for those without tool calls, which can't run the agent.
- A live context meter for each web session: what fills the context window, measured as the trimmer measures it, with the line it trims back to. Below it, the commands, tips, and what's new in the latest release.
- Commands in the web task box, as in the terminal and editors: `/undo`, `/clear`, `/compact [focus]`, `/context`, `/mode`, `/model`, `/think` and `/help`, with suggestions as you type `/`.

### Changed

- Long tasks re-read less of the prompt after the context fills up. When smolcoder trims old tool output, it now cuts deeper (to half the context) so it trims less often, removes output that a later call replaced first, shortens the text of old edits whose changes are already in the files, and goes by the token counts Ollama reports rather than an estimate. Each trim makes Ollama process the whole prompt again; on the tier 3 evals this time fell by about a third, with the same pass rate. An edit that copies a "[… removed …]" placeholder from the trimmed history is refused.
- The web UI has a look of its own: a logo, a pine and gold palette (every text colour passes WCAG AA, in light and dark), and a Theme menu (same as system, light or dark).
- The web UI opens on Agent, its main page. The other tab is now "Chat (no files)", for questions without a project. A new session suggests example tasks.
- Web approvals are harder to give by accident: the card no longer moves focus to Allow, and its buttons wake up after 0.6 s, so the Enter of the next task can't approve a change nobody read. Closing a session and Clear take two clicks. A change's result appears under the approval card, not above it.
- While a web run starts, a line shows that the model is loading and for how long. Esc stops a run. Full auto shows a warning that stays visible, and the modes use the same long names everywhere.
- New chats use a 16K context, the size smolcoder is tested at (it was 8K). Existing chats keep theirs.
- Releases now check the PyPI install on Ubuntu, Windows and macOS themselves, once PyPI's index lists the new version. Before, that check never started on its own.

### Fixed

- A model another app had already loaded (Zed's own agent loads qwen3.5:9b at 262K) kept that app's context length: Ollama's MLX runner doesn't reload a model asked for at another `num_ctx`. smolcoder now checks before loading a model and before each request, and loads it again at its own context.
- When Ollama isn't running, the web UI says so instead of "No models installed", and its wording no longer assumes a Mac.

### Security

- smolcoder's own git calls (undo checkpoints, file listings) no longer run commands that a folder's `.git` brings with it: hooks, and commands its git config names (`core.fsmonitor`, filter drivers). A folder from a zip file or a shared drive could carry them, and they ran without asking, even in read-only mode. A `git clone` copies neither.
- The agent can't write inside a nested repository's `.git/` either (a hook there would run on your next git command in it), and it can't read `.git-credentials` or `.git/config`, where a remote's URL can hold an access token.
- The web UI sends security headers: other pages can't frame it (a page on another port of 127.0.0.1 counts as the same site), it runs only its own scripts, and it sends no Referer.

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

[Unreleased]: https://github.com/wchawkins/pumila/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/wchawkins/pumila/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/wchawkins/pumila/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/wchawkins/pumila/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/wchawkins/pumila/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/wchawkins/pumila/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/wchawkins/pumila/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/wchawkins/pumila/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/wchawkins/pumila/releases/tag/v0.1.0
