# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**pumila** is an on-prem code agent for small local models (Ollama), built for Apple Silicon Macs: the Mac mini and the smaller Mac Studio. It also runs on Linux and Windows.
- **Name:** pumila was smolcoder until 0.4.0. The PyPI package is `pumila-ai` (`pumila` is taken); the command and import package are `pumila`. What users have under the old name is still read when the new one is absent (`core/config.py`: `env`, `app_dir`, `project_config_path`; `SMOLCODER.md`; the terminal's hints catch `smolcoder`). Old eval results and CHANGELOG entries keep the old name.
The eval numbers below come from a Mac with 16 GB.
- **Engine:** a Python library in `src/pumila/core`.
- **Interfaces:** a CLI (`pumila`), a browser UI served by `pumila serve`, and an ACP adapter for editors (`pumila acp`: Zed, JetBrains, and VS Code through the community ACP Client extension; all three checked by hand). Our own VS Code extension comes later.
- **License:** Apache-2.0.
- **Status:** pre-alpha, released on PyPI from 0.1.0. Phases 1–6 of the README's roadmap are done, and the ACP adapter of phase 7; our own VS Code extension is next there. Phase 8 (speed) has begun: prompt reuse is measured, and trims are fewer and deeper (0.3.0). Eval results go to `evals/results/` (gitignored).
- **How improvements are made** (the maintainer's process): measure, then list, then fix, without feature sprawl.
  1. The eval suite is a five-tier difficulty ladder.
  2. A baseline run is explained issue by issue in `evals/ISSUES.md` before anything is fixed. The maintainer approves the top issues.
  3. One fix cycle takes at most 5 issues:
     - one change per issue, measured on the same seeds;
     - at most 2 attempts each;
     - no new tools;
     - `agent.md` must not grow.
     Then stop until the maintainer asks for another cycle.
  4. Small local models won't match cloud agents. The aim is for tiers 1–2 to be dependable and tier 3 as good as it can get. Tiers 4–5 mark the ceiling.
- **GitHub:** `wchawkins/pumila`.
  - Work goes to `main` through pull requests from feature branches. The maintainer merges them with merge commits.
  - **Push, open PRs or change the GitHub repo only when the user asks.**
  - **CI** (`.github/workflows/ci.yml`) runs ruff and pytest on Ubuntu (Python 3.11–3.13), Windows and macOS (3.13), and builds and installs the package (`tests/package_smoke.py`). `codeql.yml` scans the code. Actions are pinned to commit SHAs, and Dependabot updates them weekly.
  - **Commits** must not carry personal email addresses: use your GitHub `noreply` address.

The phased roadmap is in the README's Roadmap section.

**The design constraint behind everything:** small models and a small GPU memory budget.
- Keep exactly one model in memory.
- Swapping models costs about 5 s, so route once per task, never between agent steps.
- Prefer formats small models handle reliably: native tool calls, search/replace edits, and trimmed tool output.

## Commands

```bash
./run.sh                                   # create .venv, pip install -e ".[dev]" when pyproject.toml changes, then `pumila serve`
.venv/bin/pumila serve --no-browser     # web UI on 127.0.0.1:8000 (refuses non-local hosts)
.venv/bin/pumila setup --check          # report Ollama, memory, disk, models, git; changes nothing
python -m build && python tests/package_smoke.py dist   # build, then install the wheel with install.sh into temp dirs (needs uv on PATH)
.venv/bin/pytest -q                        # all tests (uses a fake Ollama; no GPU needed)
.venv/bin/pytest tests/test_server.py::test_activate_keeps_one_model_in_memory -q   # a single test
.venv/bin/ruff check src tests             # lint
.venv/bin/pumila run -C <dir> --mode full-auto "task"   # live agent run (use a throwaway repo)
.venv/bin/pumila eval -m qwen3.5:9b,gemma4:12b-it-qat   # eval suite on real models (~20 min per model; GPU busy)
.venv/bin/pumila eval -m qwen3.5:9b --only fix-pagination   # one task
.venv/bin/pumila eval --report evals/results/<run>/results.jsonl   # re-print a report (no GPU)
.venv/bin/pumila eval --report <after>/results.jsonl --compare <before>/results.jsonl   # same seeds, per tier
.venv/bin/pumila eval --tiers 1-3 --trials 3 --tier-trials 4=1,5=1   # by difficulty tier
.venv/bin/pytest tests/test_eval_tasks.py -k fix-pagination -q      # check one eval task's check.sh (no GPU)
```

- **Use `.venv`, not the Anaconda base `python3`.**
- **Releasing:** set `__version__` in `src/pumila/__init__.py`, turn the CHANGELOG's `[Unreleased]` into `[x.y.z] - date`, merge, then push the tag `vx.y.z`. `release.yml` tests, then builds in a job with only the hash-pinned `build` tool (`.github/requirements/build.txt`), checks the files in another job, refuses a tag that doesn't match the version, waits for approval in the `pypi` environment, publishes with Trusted Publishing and attaches `install.sh`/`install.ps1` to the GitHub Release (the README's install commands download them from the latest release). It then calls `verify-release.yml`, which waits until PyPI's simple index lists the version (it lags a minute or more) and installs it on all three OSes. A release made with `GITHUB_TOKEN` can't start other workflows, so the call has to come from `release.yml`. An installer fixed between releases can replace the latest release's copy: `gh release upload v<x.y.z> install.sh --clobber`. The installers' `PUMILA_PACKAGE` installs something else, such as a local wheel. **The old name:** `legacy/smolcoder` is the last `smolcoder` package (it depends on `pumila-ai` and declares the `smolcoder` command itself: `uv tool`/`pipx` link only the named package's commands). A tag `smolcoder-v<version>` releases it through the same `release.yml` (the old PyPI project trusts that workflow), after its own build and check jobs; the `pypi` environment must allow `smolcoder-v*` tags.
- **Synced folders (iCloud, OneDrive, Dropbox):** keep clones out of them. They hide files (Python 3.13+ then skips the editable install's `.pth`; that's why `run.sh` makes `.venv.nosync/` on macOS), make duplicate files (`file 2.py`), and swap files under open handles. Write output files whole, via a temp file and rename (`evals._write_atomic`).
- **Tests:**
  - `tests/fixtures/mock_ollama.py` is a fake Ollama.
  - The fixtures in `tests/conftest.py` run it in a background thread and give every test its own `PUMILA_DATA_DIR`.
  - Set scripted chat turns in `mock_ollama.SCRIPT`, and inspect `REQUESTS` and `LOADED` in assertions.
  - Mark tests that need a real Ollama with `@pytest.mark.live`.
  - **Portable tests** (`tests/helpers.py`): CI also runs on Windows (Git Bash). Quote paths in shell strings with `sh_path()` and run Python as `PY`; check that a background child is alive with `ticker()`/`ticking()`/`stopped()` (a file it keeps growing), not PIDs. Marks: `requires_bash`, `posix_only`, `windows_only`, `needs_symlink`. Tests that write a `.sh` file use `newline="\n"`.
- **Manual checks against the real Ollama** (`ollama list` shows the installed models) write to the user's real chat history in the per-user data dir. Delete any test conversations you create, or set `PUMILA_DATA_DIR` to a temp folder.
- **Live runs occupy the user's only GPU.** Tiers 1–3 with three trials take `qwen3.5:9b` about 100 minutes on a 16 GB Mac and 40 on a 64 GB one. Tell the user before starting one, and run it in the background.

## Architecture

**Layers:**
- `core/` has no FastAPI or CLI imports. The interfaces depend on `core`, never the other way round.
- `core/llm/ollama.py` (`OllamaBackend`) is the only backend for now. Its method names are the contract that future backends will implement.
  - `chat_stream()` yields raw Ollama chunks. A failed request yields a single `{"error": ...}` chunk instead of raising.
  - The non-streaming methods raise `OllamaError(status, message)`.
  - `show()` returns `capabilities` (tools, thinking, vision, audio). Use it rather than hardcoding what each model supports.
- `core/models/manager.py` (`ModelManager`) enforces one model in memory:
  - `activate()`: unload the others, then preload at the chat's `num_ctx`. A request still waiting on the lock is skipped when a newer one arrives.
  - `ensure_only()` runs before every generation.
  - Unloading uses `/api/generate` with `keep_alive: 0`, then waits for `/api/ps` to clear.
  - Preload with the same `num_ctx` the request will use, or Ollama reloads the model.
  - A model already loaded at another context (`/api/ps` `context_length`; another app may have it at 262K) is unloaded and loaded again, by `activate()` and by `ensure_only(model, num_ctx)`: Ollama's MLX runner doesn't reload it for a different `num_ctx`, and a plain load returns instantly at the old context. Pass the request's `num_ctx` to `ensure_only()`.
- `core/store.py` is SQLite in `platformdirs.user_data_dir("smolcoder")`, or `PUMILA_DATA_DIR`.
  - It opens a new connection per call and uses `ON DELETE CASCADE`.
  - **There are no migrations**: the schema is `CREATE TABLE IF NOT EXISTS`. A new column needs an `ALTER TABLE` path.
  - `update_conversation()` only writes columns in the `CONV_FIELDS` allowlist.
- `server/app.py` uses `create_app(backend, token, extra_hosts)` as a factory, so tests inject a backend that points at the mock and pass `extra_hosts=("testserver",)` and a Bearer token.
- `server/agent_api.py`: in-memory `WebSession`s. A run is an asyncio task that pushes event dicts into a queue, and `POST /api/agent/sessions/{id}/run` streams them. Approvals are futures keyed by `call_id`, resolved by `POST .../approve`. Closing the stream or `POST .../stop` cancels the run. **Starlette's TestClient buffers streams**, so mid-stream tests (approvals) run a real uvicorn in a thread (`tests/test_agent_api.py`).
- `acp/` (`pumila acp`) is the editor interface: the Agent Client Protocol v1, newline-delimited JSON-RPC on stdio. It depends on `core` only.
  - `jsonrpc.py` is our own small `Peer` (no SDK dependency). Each incoming request runs in its own task, so `session/cancel` arrives mid-prompt. A handler can return `Reply(result, then=…)` to send notifications after its result (the slash commands after `session/new`).
  - `acp.serve()` keeps private copies of fds 0 and 1, then points fd 0 at the null device and fd 1 at stderr (and the Win32 std handles too). Nothing a tool runs can read the editor's messages or print into the stream; `tests/test_acp.py` checks this in a child process.
  - `server.py`: `AcpSession` wraps one `Agent` and renders its events as `session/update`. The **approver**, not the `ApprovalRequest` event, sends `session/request_permission`, so it's sent once. Edit and write approvals carry the whole-file diff from `builtin.proposed_change`. Done reasons map to stop reasons in `convert.py`; a cancelled run answers `cancelled`.
  - Mode, model and thinking are `configOptions` (plus legacy `modes`). Slash commands are handled before the agent runs, only when the first word is a known command (a prompt starting with a path is a task).
  - Files are read from and written to disk and commands run in our sandbox, not through the editor's `fs/` and `terminal/` methods. No MCP, images or `session/load` yet.
- `server/agent_api.py` also serves `GET .../context` (the web meter: `Agent.context_report()` scaled by `token_ratio`, with `Agent.context_fill()`, the trimmer's own measure, as the total) and `POST .../compact`. `server/info_api.py` lists folder names for the folder browser (`GET /api/fs/dirs`: no files, no hidden folders, one folder per request; `agent.js` draws it as a tree like VS Code's explorer, fetching each folder when it's unfolded: a click selects and folds, double-click or Enter opens, keys go to the list (`treeKey`), not the redrawn rows; Open opens the selected folder, named on the button) and serves the latest released CHANGELOG section as "What's new" (`GET /api/whats-new`; the wheel carries `CHANGELOG.md` through hatch `force-include`).
- `server/static/agent.js` renders the event stream; `app.js` handles chat and models. They share the helpers in `app.js` (`api`, `esc`, `renderMarkdown`, `readNdjson`).

**Agent engine (`core/agent`, `core/tools`):**
- `Agent.run(task)` is an async generator of events from `agent/events.py`: `thinking`, `content`, `tool_call`, `approval_request`, `tool_result`, `notice`, `route`, `error`, `done`. **This is the contract** the CLI, the web UI and future IDE adapters all render. Changing an event changes every interface.
- Approvals happen inside the loop: it yields `ApprovalRequest`, then awaits the injected `approver` callback, which returns a `Decision`. Each interface implements its own approver (`cli/render.py: TerminalApprover`). With no approver, writes and commands aren't run.
- **CLI terminal details (`cli/main.py`):**
  - The REPL answers some inputs itself instead of starting the agent (`session.input_hint`): a command name without its slash (`init`), terminal commands (`pumila --version`, a script's path, bare `ls`), and questions about pumila's version or updating, which the model can't answer. Only short, unmistakable inputs are caught; `pumila run` never checks. Seen in real sessions (H8).
  - `run` reads stdin only when it's a pipe or a file (`_stdin_is_piped`). A socket or an open-but-silent stdin (as some tools and agents provide) would block forever.
  - With piped stdin, approvals go to stdout's terminal, opened by its device name (`_tty_prompt`): on macOS asyncio's kqueue can't watch `/dev/tty` itself, and prompt_toolkit then raises EOFError. Tests stub `_tty_prompt`, or a run in a real terminal would wait for an answer. On Windows it's a plain `PromptSession()`: prompt_toolkit reads the console (`CONIN$`) itself.
  - Testing the CLI by hand without a GPU: run `tests/fixtures/mock_ollama.py` under uvicorn with a scripted `SCRIPT`, point `OLLAMA_HOST` at it, and drive `pumila` in a pty (set `PROMPT_TOOLKIT_NO_CPR=1`).
- `cli/render.py: activity_line` turns each tool result into one plain line, reading facts from the tools' own result wording (`tools/builtin.py`, `tools/edit.py`, the decline and no-approver texts in `agent/loop.py`). `tests/test_render.py::test_lines_from_the_real_tools` runs the real tools through it: change both together.
- `!command` and `!!command` (`Session.shell`, terminal only) run the user's own command in the workspace sandbox without approval, with an hour's limit (`SHELL_TIMEOUT`: the user is there to press Ctrl+C, which goes through `Session._ctrl_c_cancels`, shared with `run_task`). stdin is the null device, so programs that wait for typing don't work, and each runs in a fresh shell (`!cd` doesn't stick). `!!` output is trimmed to `SHARE_CHARS`/`SHARE_LINES`, at most `SHARE_MAX` at once, and handed over with `Agent.tell`, which puts notes in front of the next task (the undo note goes the same way), so history stays a plain extension and the prompt cache holds. It stays in history for good: trims cut only tool outputs. The paths a `!` changed (`builtin.fingerprint`, caches left out) are recorded against `checkpoints.depth`; `/undo` warns once when it would put back any of them (`Checkpointer.would_restore`: in git every file git doesn't ignore, otherwise only the files the agent wrote).
- `/btw question` (CLI, ACP, and web `POST …/btw`, streamed like a run; `Agent.side_question`) answers from the conversation without changing it: it sends `messages` (or a rendered system prompt when there are none) plus one user message (queued notes, the CLI's `!!` outputs, `prompts/btw.md`, the question), with the same model, tools, options and thinking as the next task, so Ollama's prefix cache serves it and still serves the next real request. History, notes, stats and `_token_ratio` are untouched; tool calls in the answer are never run (a notice says to ask it as a task). In ACP and the web it runs as the session's task, so cancel and Stop end it.
- `/diff [session]` (CLI only: editors and the web already show each change) renders `Checkpointer.changes()`: in git, `diff-tree` from the newest (or first) checkpoint's tree to a fresh snapshot of the worktree, with `--no-ext-diff --no-textconv` and caches excluded by pathspec; outside git, difflib over the oldest journal copy of each file the agent wrote. It names files changed by the user's own `!` commands since then (`_changed_by_you`).
- Approval menus (`render.choose`) drop keys typed before they appeared (`drop_pending_keys`); otherwise the Enter of a habitual "y⏎" approves the next action unseen. The web approval card does the same its own way: it never takes focus, and its buttons wake up after `APPROVAL_PAUSE_MS` (`agent.js`).
- Stopping: the consumer calls `aclose()` on the generator or cancels its task. The loop's `finally` answers unanswered tool calls with "Stopped by the user." so the history stays well-formed.
- Per tool call: validate the args with JSON Schema (errors go back to the model; 3 all-invalid steps in a row ends the run; Ollama's "invalid arguments in call to tool" stream error, when a model's tool call isn't JSON (or "XML syntax error", for qwen3.5's XML calls), counts as an invalid step and gets a retry prompt rather than ending the run), check permissions, run the `preview` (a failed edit match goes back to the model without asking the user), ask, checkpoint, run, then trim the output.
- `tools/edit.py` matches `old_text` exactly first. Otherwise it tries looser matches, in this order:
  1. Line-number prefixes copied from `read_file` are dropped.
  2. Indentation and trailing spaces are ignored.
  3. Blank lines are ignored too.
  - A loose match is accepted only if it finds exactly one place. The tool's reply says that it matched loosely.
  - When nothing matches, the error quotes the closest lines.
  - **Line endings:** edits are matched and diffed on LF text (`edit.to_lf`) and written back in the file's own endings (`restore_endings`), through `builtin._write_text` (`newline=""`: text mode on Windows would turn `\n` into `\r\n`). A file that mixes CRLF and LF is left as it is. Command output reaches the model with `\r` cleaned out (`sandbox.clean_output`).
- **Portability rules** (`tests/test_portability.py` enforces the first): every text `open`/`read_text`/`write_text`/`subprocess(text=True)` in `src` names `encoding="utf-8"` (Windows defaults to cp1252); paths shown to the model use `as_posix()`; `.gitattributes` keeps `*.sh` LF and the eval tasks byte-exact on every OS.
- **Loop guards** (`loop.py`), both from eval transcripts:
  - `RepeatedLines` watches streamed content and thinking. The same line of 20+ characters (outside code fences) 3 times means the reply is looping. The stream is closed (`contextlib.aclosing`; a bare `break` leaves Ollama generating), history keeps the reply up to the loop, and the model is asked to act. It counts as an invalid step.
  - The same tool call with the same result `REPEAT_NUDGE` (3) times in a row: the tool result says so. At `REPEAT_STOP` (5) the run ends with an error. A different call or result in between resets the count.
  - Edits that would change nothing (`edit.NO_CHANGE`) are counted per file, since other calls in between hide them from the same-call guard. From the second one, the result tells the model to stop editing that file until it has found the real problem.
  - Both were checked against all recorded transcripts for false positives; re-check if you change the thresholds. The thinking side of `RepeatedLines` hasn't been checked on real reasoning traces (every run had thinking off).
  - A reply with no tool call and no text is asked once to carry on (E11, seen with thinking on); a second one ends the task as done. It doesn't count as an invalid step.
  - A reply cut off for looping never gets Ollama's `done` chunk, so its tokens are missing from `eval_*` and `prompt_eval_*`. Runs with loops look cheaper than they were.
- `run_command`'s preview refuses a leading `cd` to an absolute path that is missing or outside the root (qwen prefixes most commands with `cd <root>` and sometimes gets the path wrong). Like a failed edit match, it goes back to the model without asking the user.
- It also refuses `rm`/`unlink` of a file git ignores that was there before the session (`Workspace.started`) and isn't a cache or in `IGNORED_DIRS` (`_check_removals`, H29): nothing brings it back, not even `/undo`, whose snapshots hold only what git would add. The model is told to move it aside and back instead; `mv` is never refused. Only the command forms seen in transcripts are parsed (pieces split on `&&`, `;`, `|`, a leading `cd`, globs); outside git nothing is refused yet. Checked against every recorded transcript: it fired only in `notes-first-run`.
- `parse_text_tool_calls()` recovers calls a model wrote as text (`<tool_call>` tags or fenced JSON). Only known tools are accepted.
- `tools/sandbox.py: Workspace.resolve()` is the single gate for model-supplied paths: it follows symlinks, keeps paths inside the root, refuses secrets (`.env`, keys), and makes `.git/` read-only. Listings skip symlinks that point outside. Commands run with a scrubbed env (anything named `*KEY*`, `*TOKEN*`, … is dropped; Windows keeps the variables its programs need, like `SYSTEMROOT`; `GIT_EDITOR=true`, since no one can type in an editor and git would refuse `rebase --continue`), their own process group, and an output cap. The group is killed when the shell exits, times out or is stopped, so nothing a command starts in the background (`server &`) outlives it; the tool result tells the model when that happened. Wait on `returncode`, not `proc.wait()`: since Python 3.12 that also waits for the output pipe, which a background child holds open.
- **Background jobs** (`run_command` with `background: true`, `Workspace.start_background`): for dev servers and watchers.
  - It waits up to 5 s for startup, less once a URL appears. A command that exits in that time comes back as an ordinary result (port in use, import error).
  - Output is drained continuously into head and tail buffers, so a chatty server never blocks on a full pipe. New output is appended to the model's next `run_command` results (`job_news`), so a server traceback reaches it.
  - **Shell and process control live in `tools/procs.py`:** `/bin/sh` on macOS and Linux; on Windows, Git Bash when installed (found via git, never `System32\\bash.exe`, which is WSL), else PowerShell (`-EncodedCommand`, real exit codes). The bash command travels in `$PUMILA_COMMAND`, not on the command line. `ProcessGroup` is a POSIX process group, or on Windows a kill-on-close Job Object (`_winjob.py`, ctypes): it holds every process a command starts, even orphans, and closing pumila ends them. The shell starts suspended and is resumed only once it's in its job (`_winjob.resume`): Git Bash's `bash.exe` is a launcher, and the real bash it starts escaped the job when it won that race (CI: the timeout test failed in ~3 of 4 full runs). Never `os.kill(pid, 0)` on Windows: signal 0 is CTRL_C_EVENT.
  - **The model is told the shell only on Windows** (`Shell.prompt_note()` in `$os`, and the `run_command` description). On macOS and Linux the prompt and tool schemas are byte-identical to the eval baseline's; `tests/test_portability.py` pins that.
  - Each job runs in its own process group. Stopping sends SIGTERM then SIGKILL to the group, which also catches Flask's reloader child. At most `MAX_JOBS` (3) run at once.
  - **Every owner of a Workspace stops its jobs:** the CLI REPL and `run` (`Session.close`), web `DELETE /sessions/{id}`, ACP `session/close` and stdin EOF, each eval run's `finally`, plus `atexit` and a SIGHUP handler (`stop_jobs_on_hangup`; `pumila acp` adds SIGTERM, which editors use to end agents), because jobs are in their own sessions and would outlive a closed terminal.
- Undo goes through `Agent.undo()` (CLI, web, ACP), not `checkpoints.undo()` directly: it also queues a note for the model, prepended to the next task, naming the restored files (caches like `__pycache__/` are restored but left out of the report: `checkpoint.is_cache`). Without it the model sees its undone edits in history and redoes them (seen in a JetBrains test).
- `tools/checkpoint.py`: in a git repo it snapshots the worktree into `refs/pumila/checkpoints/*` using a temporary `GIT_INDEX_FILE`, so the user's index and branch are never touched. Outside git it keeps a per-file journal; `is_git` is checked again until it's true (the agent may run `git init`), and each checkpoint keeps its own kind, so a session can hold both. Each session deletes its own snapshot refs when it closes (`discard`: CLI, ACP, web, atexit, the SIGHUP/SIGTERM handler); their names carry a per-session tag, since two sessions may share a repo. One checkpoint per turn (`begin` … `end_turn`). Its git calls override `core.autocrlf`/`core.safecrlf`, so snapshots and undo are byte-exact. If a file can't be restored (on Windows, one a running program holds open), undo restores the rest, names it, and keeps the checkpoint so `/undo` can be run again. Undo puts back files only: each git checkpoint records the branch and HEAD, and when they moved (a commit, a checkout) `head_note` says what was left and gives the `git reset` that drops the commits (all three interfaces show it).
- `tools/browser.py` is the optional `browser` tool (`browser = true` in the user's config, never a project's, plus the `browser` extra; without Playwright `load_config` switches it off with a note). Risk `exec`; `default_registry(browser=True)` adds it, and the default tool list stays byte-identical to the eval baseline's. Measured with muse only, together with `read_web` (`evals/ISSUES.md`, "The optional tools with muse"): no harm on tiers 4–5. `pumila eval --tools browser` offers it.
  - One `BrowserSession` per `Workspace` (`ws.browser`), closed by `stop_all_jobs()`. Playwright's objects belong to their event loop, so nothing may close it from another thread. If pumila dies, the driver's pipe closes and Chrome goes with it: no signal handling is needed.
  - Loopback only: `local_url` checks the model's address before the user is asked, and Chrome's own proxy setting (a proxy that doesn't exist, loopback bypassed) stops redirects, links and subrequests. Playwright's `route()` doesn't see redirects. Such requests are listed as blocked by pumila, or a model would "fix" its CDN links.
  - Elements are named by the refs of `aria_snapshot(mode="ai")`, looked up in the latest snapshot, so reading a part takes a full one afterwards. The HTTP cache is off, or Chrome shows old scripts after an edit.
  - Every Playwright error must become a `ToolFailure`: `run_tool` doesn't catch them. `tests/test_browser.py` drives the installed Chrome and skips where there's none.
- `tools/web.py` is the optional `read_web` tool (`read_web = true`, user config only): a plain GET, HTML to text with the stdlib parser, in parts of `PART_CHARS`. Pages are untrusted: approval is per site (`Tool.always_for`, `ApprovalRequest.always_for`), a redirect to another site goes back to the model as a new address to ask for, and only public IP addresses are used. It connects to the address it checked (`sni_hostname` keeps the certificate check), or a second DNS answer could be a private one. Hidden elements and invisible characters are dropped. Measured with muse only, like `browser`.
- `tools/permissions.py` modes: read-only, ask, auto-edit, full-auto. In read-only mode, only read tools are even offered to the model.
- `core/config.py` layers defaults, this Mac's memory tier, user config, project config (`.pumila/config.toml`) and CLI flags. The tier (`catalog.TIERS`, by `system.unified_memory_gb()`: Apple Silicon only, read once) is applied only when `tested`, and only its `num_ctx` where it differs from the default: its model may not be installed, so `pumila setup` offers it (the 64 GB tier's muse-glimmer-1.5) and sets it after a yes. Suggestions (setup's extras, the web's `GET /api/models/suggested`) are only models whose `min_ram_gb` fits this Mac (`catalog.fits`); `Config()` itself never depends on the machine, so evals don't either. `pumila setup` offers an untested tier's `num_ctx` (a no is the default). `tests/conftest.py` pins the memory to None: CI's Macs have less than 16 GB. **A project config may only set `PROJECT_KEYS`.** It can never change `mode` or `allow_secrets`, because a cloned repo is untrusted. It may lower `num_ctx` but not raise it above the user's, can't pick a cloud model (`is_cloud_model`), and must be a file inside the project. Every value from any source is checked against `CHECKS` (type and range); a bad one, or a file that won't parse, becomes a note, never a crash. `Config.sources` records which source set each value; `/status` (`core/status.py`, CLI and ACP) shows it against `Agent.start_config`, so a setting changed by `/mode`, `/model` or `/think` reads "changed this session".
- `core/prompts/agent.md` is the system prompt, a `string.Template` with `$placeholders`. `family/<family>.md` adds notes for each model family. `SMOLCODER.md` or `AGENTS.md` in the workspace are appended as project instructions. Keep prompts short: small models follow short, concrete rules better. Before keeping a prompt change, measure it with `pumila eval` using the same seed as the baseline.
- `core/router.py` (`model = "auto"`): `Agent.run` routes once at the start of each task and yields a `Route` event; `self.model` holds the last pick.
  - Rules first (`@model`, images → vision, keywords). The classifier runs only when the rules are unsure **and** the per-category winners differ. It uses only the already-loaded model (or `router.model`), with Ollama `format`, and **must pass the agent's `num_ctx`**, or Ollama reloads the model.
  - It keeps the loaded model unless another one's score beats it by more than `switch_margin`.
  - Roles come from the user config's `[router]` table; a project config can't set it.
  - In tests, the mock answers `format` requests from `mock_ollama.CLASSIFY` without consuming `SCRIPT`; `LOADS` records every (re)load.
- `agent/context.py` keeps within `num_ctx`: first it trims (`trim_tool_outputs`), then, if that isn't enough, it summarises the middle of the conversation with `compact.md`.
  - Every trim makes Ollama process the whole prompt again (~240 tok/s), so it trims seldom and deep: down to `TRIM_TARGET` (half the budget). Order: outputs a later call replaced (`superseded_results`: the same read, command or search again, or a read of a file later edited), then the oldest outputs, then the text of old `edit_file`/`write_file` calls (the change is in the file), then the older of the 4 newest outputs. The 2 newest outputs are never cut. An `edit_file`/`write_file` whose text contains a trim note (`TRIM_MARKERS`) is refused before it runs, so a placeholder copied from history is never written.
  - It decides by real token counts: the loop keeps `_token_ratio`, Ollama's `prompt_eval_count` over the estimate for the last request (1–2×; the 3.5-characters estimate runs low on code).
  - `/compact [focus]` calls `Agent.compact()`: the same summary on demand, keeping the first request and the last reply. If the model fails, history is left untouched (`CompactError`).
  - `/context` renders `Agent.context_report()`, estimated by category (3.5 characters a token).
- `core/context_size.py`: `/context <size>` (CLI, web `POST …/context`, ACP command and "Context" config option) goes through `Agent.set_context()`: for the session only (the reply names the config line to keep it), within 2K and the model's own maximum (`show()`'s `*.context_length`), under a project config's cap; the model reloads at the new size with the next request. It warns, never refuses, above the size measured for this Mac's memory (`catalog.TIERS`: `largest_ctx`, else `num_ctx`): Ollama's MLX runner doesn't reserve the context at load (qwen3.5:9b loads at 128K in 9.6 GB) and its reported size and footprint then grow with its cache (79 GB on a 64 GB Mac), so they can't tell what a size needs. The guard is the step-down: a stream error matching `OUT_OF_MEMORY` (Metal's "Insufficient Memory") halves `num_ctx` (floor 8K, at most 2 a task), reloads the model and retries the step without keeping the failed reply; `stats["memory_stepdowns"]` counts them (evals record it).
- `core/project_init.py` (`/init`): the facts in `AGENTS.md` (commands, layout, languages) come from scanning files, through `git ls-files` when it's a repo so ignored folders are skipped. The model writes only a 2–4 sentence overview (`prompts/init.md`), and the user confirms before anything is written. A 9B model asked to describe a whole project pads it with generic advice, and the file is sent with every request.

**Evals (`src/pumila/evals.py`, `evals/`):**
- Tasks live in `evals/tasks/<id>/`: `task.md`, `meta.toml` (router category, `tier` 1–5, optional `base`), `check.sh` (sources `evals/lib.sh`), `repo/`, `hidden/` and `solution/`. The format is in `evals/README.md`.
- **Tiers.**
  - 1–2: the original 17 small tasks, plus `false-crash-report` (cycle 6) and `notes-first-run` (H29: a data file outside git).
  - 3: four tasks on `evals/projects/ledger`, a medium project.
  - 4: two tasks on `evals/projects/pagekit`, too big for 16K, plus `notes-web-app` from scratch.
  - 5: `pagekit-series`, and `habits-cli` from scratch.
  - A task with `base` starts from the shared project with its own `repo/` over it. Bugs live in a task's overlay, never in the project: `test_eval_tasks.py` checks that each project's own tests pass.
  - `restore` in `lib.sh` puts back the base's files, then the overlay's.
- **The ladder is frozen** once a task has had a real run. After that, change a task only for a bug in the task itself, never because a model fails it.
- Each run copies `repo/` into a temp folder, makes a fresh git repo there, and drives `Agent` directly in full-auto mode with an explicit `Config`. The user's config is ignored, and the seed is `--seed` plus the trial number.
- Results go to `evals/results/` (gitignored).
  - `results.jsonl` gets one line per run, with pass/fail, steps, tokens, prefill, failed edits, rewrites and invalid calls, and on macOS `peak_memory_gb`: the runner's `footprint` (GPU memory included), sampled every 2 s by `evals.MemoryPeak`. Ollama's `/api/ps` size (`ollama_memory_gb`) misses a long prompt's working memory. Tests pin `evals.memory_probe` to None in `conftest.py`.
  - `transcripts/` holds the events of each run. `answers/` holds the agent's text replies.
  - Working copies of failed runs stay in a temp folder.
- **The agent's commands can't see the answers** (E14): `EvalWorkspace` drops the runner's `PYTHONPATH`/`VIRTUAL_ENV`, and on macOS runs the shell under `sandbox-exec` (`Workspace.command_prefix`), denying the tasks folder, the results, fetched fixes, the tasks checkout's git history (`_git_store`) and any checkout's `evals/{tasks,sessions,realwork,held,web,results}` (`sandbox_profile`). `_isolated` tests it before a run; `run.json` `isolation` records it. Checks run outside it. Elsewhere there's no sandbox: scan transcripts before publishing.
- **The agent's `python3`** is the runner's base Python (`_same_python`, first on `PATH`), the same version the checks use: a Mac's own 3.9 can't import pagekit (E15). `check_projects` refuses a run when a shared project's own tests fail with it.
- `check.sh` runs with its working directory set to the working copy, so every path the runner passes it (`TASK_DIR`, `ANSWER_FILE`) must be absolute.
- **Tasks from real projects** (`[source]` in `meta.toml`: url, commit, fix, the fix's `tests`, `setup`): `--fetch` exports the tree at `commit` and the fix's files into `project_cache()` and makes a venv with `setup` (dependencies only, so tests import the working copy); the clone is deleted, so no run can reach the fix through git. Runs use `ProjectWorkspace` (the venv on `PATH`, the copy on `PYTHONPATH`); `check.sh` gets that `PYTHON` and `SOLUTION_DIR`. For the real-work suite, kept apart from the ladder. `tests/test_eval_projects.py` builds a project and fetches it over `file://`.
- **Sessions** (`evals/sessions`, format in its README): a task with `turns/<n>/` sends task.md, then each `turns/<n>/task.md`, to one `Agent` (`run_one` → `_session_request`), each within `timeout`/`max_steps`, and runs `turns/<n>/check.sh` on a copy of the working folder (`TURN_DIR`; `turn_tests` in `lib.sh`); check.sh checks the last state. Results keep one row per session with a `turns` list. `tests/test_eval_sessions.py` applies `turns/<n>/solution/` in order: each request's check, and its own tests alone, must fail before and pass after. A failed check is run again with `repo_tests` skipped (`EVALS_SKIP_REPO_TESTS`), recorded as `own_tests_passed`: otherwise a bug left by request 1 fails every later check (seen in pagekit-afternoon). Session checks restore single files, never `tests/` (earlier requests may add tests).
- **Optional tools** (`--tools browser,read_web` → `EvalOptions.tools` → `Config`): `EvalResult.optional_tools` holds `[calls, failed]` per tool offered. `check_browser` starts a browser before a run that needs one (the tool, or a task with `check_browser = true`), since `load_config`'s Playwright check doesn't apply here. `_saved_web` swaps `web._get` during every run, so `read_web` finds only the task's `pages/<host>/…`: real pages change, and the hidden tests are on GitHub.
- **Web suite** (`evals/web`, its README): two browser tasks that can be done without the tool (their prompts don't mention it) and one `read_web` task that can't. Checks drive the app through `evals/web/_page.py`. Fixture servers use `socketserver.ThreadingTCPServer`: `HTTPServer` looks up the computer's name, 35 s on GitHub's Macs. `tests/test_eval_web.py` checks them.
- **Quality fields** (`lines_changed`/`reference_lines`, `extra_files`, `tests_edited`, `ran_tests`, `largest_prompt`) are heuristics. `trims`/`summaries` count the context notices (`TRIM_NOTICE`, `SUMMARY_NOTICE`: keep them in step with `_fit_context`'s wording). `largest_prompt` comes from `PromptMeter`, a pass-through wrapper of the backend in `run_one`, so `Agent.stats` and the events are untouched.
- `tests/test_eval_tasks.py` requires every check to fail on the untouched repo and pass with `solution/`. Keep it green when you add or change a task.
- Fixture repos use stdlib `unittest` only. `ruff` excludes `evals/tasks` and `evals/projects`, because fixtures contain deliberate bugs.
- **Don't edit prompts or tasks while an eval is running.** They're read at run time, so the results would mix two versions.
  - Long runs use a git worktree of the measured commit, so later edits can't change a run in progress: `PYTHONPATH=<wt>/src … eval --tasks <wt>/evals/tasks --out evals/results/<name>`.
  - `run.json` records the code and tasks folders and their commits, the machine (OS, memory, chip), the Ollama version and the agent's `python3`; `--compare` warns when two runs used different Ollama versions (a new Ollama changes speed on its own).
- **The report also shows:**
  - pass rates per tier;
  - a "By seed" table, whose spread is the noise band;
  - a "Failed runs" triage row per failure (how it ended, failed or undone edits, `missed` files against `solution/`, the check's key line).
  - `undone_edits` counts edits that exactly reverse an earlier one, ignoring whitespace.

**Reading eval results:** measured results and the open issues are in `evals/ISSUES.md` (the README's Evals section has the summary).
- Runs aren't reproducible, even with the same seed: Ollama's output differs from the first token. Compare on the same seeds, with several trials, and treat a difference of one or two runs as noise.
- **Prompt processing** (measured 2026-12-13, Ollama 0.40.22, MLX runner, qwen3.5:9b):
  - `prompt_eval_count` includes cached tokens; Ollama's `prefix_cache.go` lines in `~/.ollama/logs/server*.log` (total/matched/cached/left) show what was really processed.
  - The prefix is reused only when a request extends the previous one exactly. Any change to earlier messages (a context trim, a summary, another task's system prompt, whose first line names the workspace) means processing the whole prompt again, at about 240 tokens/s.
  - In a tier 1–3 run, 25 trims and summaries cost about as much prompt time as 685 normal steps (~40 s each).
  - A 32K context removes most trims but crashed the runner twice with Metal "Insufficient Memory" on 16 GB (qwen peaked at 13 GB): stay at 16K.
- Known quirk, not yet worked on: gemma4 sometimes leaks channel markers (`<channel|>`) into its content with thinking off.

**Streaming protocol (web):** chat and pull return NDJSON. Chat chunks are reshaped into the app's own schema, which `static/app.js` (`send()`, through `readNdjson()`) relies on:
- `{"thinking": str}`, `{"content": str}`, `{"notice": str}`, `{"error": str}`
- `{"done": true, "stats": {...}}`

Agent runs stream a different shape: one `Event.to_dict()` per line, each with a `type` field, which `static/agent.js` renders. `Done.stats` carries `steps`, `eval_*`, `prompt_eval_*`, `invalid_calls`, `text_calls`, `loops` and `repeats`, for that task alone; `Agent.stats` keeps the session's totals, which the evals read. Change both ends together.

**Chat semantics:**
- The server owns the history; the client sends only the new message.
- The system prompt goes first.
- `thinking` is stored and displayed but never sent back to the model.
- If the model can't think, the server retries once with `think=false` and sends a `notice`.
- The partial reply is saved in the generator's `finally`, so it survives Stop.

**Frontend (`server/static/`):**
- No framework, no build step, no third-party JS.
- The web task box takes slash commands (`WEB_COMMANDS` in `agent.js`): only a known first word is a command, as in the CLI and ACP. Keep their wording in step with `cli/session.py: COMMANDS`.
- Layout: the sidebar holds "Open a project folder" (the folder browser) and the session list; the middle is the conversation; the right panel (`#rail`, open by default; » hides it to `#rail-strip`) holds Models (in memory with Unload, `POST /api/models/unload` → `ModelManager.unload_all()`; Load per model goes through the session's or chat's own model switch, so one model stays in memory; `GET /api/models` adds each model's `capabilities` from `show()`), then the session cards (`.session-only`, shown with `body.has-session`). Commands, Tips and What's new are `<details class="card fold">`, folded until clicked. There is no Models dialog any more.
- Agent is the main page and the default; Chat (no files) is the plain chat that grew into pumila, kept for questions without a project.
- Colours live only in `style.css`'s palette (light, and dark twice: `data-theme="dark"` and the system setting unless `data-theme="light"`). Every text colour passes WCAG AA on the page and panel backgrounds; check a new one before using it. `theme.js` sets the chosen theme in `<head>` so it never flashes. The logo is drawn inline with the palette's variables; `favicon.svg` is its fixed-colour copy.
- `renderMarkdown()` escapes all HTML first and allows only `http(s)` links. Keep it escape-first.
- Destructive actions use two-click confirmation, not `confirm()`.
- `DEFAULT_MODEL` is `qwen3.5:9b`. The suggested models live in `core/models/catalog.py` (served at `GET /api/models/suggested`; the web UI and `pumila setup` both read it). Keep those for 16 GB Macs at or under ~10 GB (`min_ram_gb` keeps bigger ones off smaller Macs), mark `tested` only for models measured on the ladder, and recheck sizes on ollama.com/library before a release.

## Security rules

- `pumila serve` refuses to bind anywhere but localhost.
- `server/auth.py: LocalOnlyAuth` is a pure ASGI middleware. `BaseHTTPMiddleware` would interfere with streaming and disconnect detection.
  - Every request needs the token: the HttpOnly `SameSite=Strict` cookie set by visiting `/?token=…`, or `Authorization: Bearer`.
  - The `Host` header must be loopback, which blocks DNS rebinding.
  - Writes with a foreign `Origin` are refused, which blocks CSRF.
  - The token is stored in `<data dir>/server_token` with mode 0600.
  - **Every new route gets this protection automatically. Don't add routes outside the app.**
- Agent tools must stay inside the workspace root: resolve symlinks, and refuse `..` and absolute paths outside it. `.git/` is read-only at any depth, and `.git/config` and `.git-credentials` count as secrets. Hard-linked files aren't written (`_hard_linked`).
- pumila's own git calls must not run the repo's commands or leave the workspace: `tools/gitsafe.py` sets `--work-tree` to the workspace and switches off hooks (`core.hooksPath` to an empty folder of ours), `core.fsmonitor` and the filter drivers the repo's config names. Use it for any new git call in a user's folder.
- `LocalOnlyAuth` adds `SECURITY_HEADERS` (a CSP with `script-src 'self'`, no framing) to every response, so the static files can't use inline scripts or `on…=` handlers.
- Writes and commands require approval by default.
- Commits use the repo-local identity (GitHub noreply address). Never commit `data/`, `*.db` or `.env` files; `.gitignore` covers them.
