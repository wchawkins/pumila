# pumila

**An on-prem code agent built for small local models on Apple Silicon Macs: the Mac mini and the smaller Mac Studio.**

pumila runs entirely on your own hardware through [Ollama](https://ollama.com). No cloud API, no telemetry.
It's designed around what small models (roughly 4–35B parameters) can do reliably in a Mac's shared memory, and it's measured on 16 GB and 64 GB Macs. It also runs on Linux and Windows:

- **One model in memory at a time.** Switching models unloads the others first, so they never compete for GPU memory.
- **Edits small models get right:** search/replace edits that tolerate indentation slips and quote the closest lines when they miss, line-windowed file reads, trimmed tool output, and a cheap repo map.
- **Safe by default:** the agent can't leave the project folder; edits and commands ask first; every turn can be undone.
- **Routing that knows a model swap costs seconds.** It chooses a model once per task and stays with it unless switching is clearly worth it.
- **Prompts and tools measured with evals**, not guesswork. See [Evals](https://github.com/wchawkins/pumila#evals).

**Website: [pumila.dev](https://pumila.dev)**, with a [step-by-step guide](https://pumila.dev/start/) for first-time users, [which Mac you need](https://pumila.dev/which-mac/), and [benchmarks](https://pumila.dev/benchmarks/) of models measured on real Macs.

> **Status: pre-alpha.** The agent works in the terminal, in editors (Zed, JetBrains IDEs, VS Code) and in a web UI, with manual or automatic model choice, and an eval suite measures every change. See [Roadmap](https://github.com/wchawkins/pumila#roadmap).

> **Formerly smolcoder.** pumila was called smolcoder until 0.4.0. Coming from it? Install `pumila-ai` and use the `pumila` command; your chats, your config and a project's `SMOLCODER.md` and `.smolcoder/config.toml` are still read.

## Install

**macOS** (Apple Silicon):

```bash
curl -LsSf https://github.com/wchawkins/pumila/releases/latest/download/install.sh | sh
```

The installer is short, so you can read it first ([install.sh](https://github.com/wchawkins/pumila/blob/main/install.sh), [install.ps1](https://github.com/wchawkins/pumila/blob/main/install.ps1)). It installs pumila with [uv](https://docs.astral.sh/uv) into its own environment, and uv fetches a suitable Python if you don't have one. If uv is missing, the installer shows Astral's official uv installer and runs it only if you say yes.

**By hand:** `uv tool install pumila-ai`, or `pipx install pumila-ai`. Python 3.11+ is required.

**Upgrade** with `uv tool upgrade pumila-ai` (or `pipx upgrade pumila-ai`).

**Also runs on Linux and Windows.** It's tested there in CI, but measured only on a Mac. Linux uses the same `install.sh` command. On Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://github.com/wchawkins/pumila/releases/latest/download/install.ps1 | iex"
```

On Windows, also install [Git for Windows](https://git-scm.com/download/win). The agent's commands run in its Git Bash, which small models handle far better than PowerShell (the fallback).

## Set up Ollama and a model

```bash
pumila setup
```

This checks that [Ollama](https://ollama.com) is installed and running. It reads your memory and free disk space, suggests the model that fits, and downloads it once you say yes. On an Apple Silicon Mac it also suggests the context size for your memory (see [Which model for your Mac?](https://github.com/wchawkins/pumila#which-model-for-your-mac)). If Ollama is missing, it shows Ollama's own installer command from ollama.com and runs it only if you agree. Nothing changes without a yes. `pumila setup --check` only reports.

**On a Mac, use the plain `qwen3.5:9b` tag.** On a 16 GB Mac, `ollama pull qwen3.5:9b` installed a 7.6 GB build that runs on Ollama's MLX engine at about 31 tokens/s. The `qwen3.5:9b-q4_K_M` build (6.6 GB) ran at about 18 tokens/s and passed fewer eval tasks (16 of 21 against 19 of 21, on one seed).

## Using the agent (CLI)

```bash
cd your-project
pumila                                   # interactive session
pumila run "add a --version flag and a test for it"
pumila run --mode read-only "explain how auth works here"
pytest 2>&1 | pumila run "fix the failing test"   # piped text is added to the task
```

In a session, describe a task. The agent reads and searches the code, proposes edits and commands, and asks before running them:
`y` yes · `n` no · `a` always (every call of that tool, for the rest of the session) · `s` stop · or type feedback to decline with a reason. Ctrl+C stops a run. Changes that didn't need approval, in `auto-edit` or `full-auto`, are shown as diffs after they're made.

`pumila run` exits with 0 when the task completed, 1 on an error, 2 at the step limit, 3 if actions were declined because no one could approve them (no terminal, for example in CI), and 130 when stopped. With piped input it still asks for approvals on your terminal, as long as its output isn't redirected to a file.

Type `/` to see the commands as you go; after a command, its options (modes, installed models) are suggested too.

| Command | |
|---|---|
| `/model [name]` | show or switch the model (unloads the current one); `/model auto` lets the router choose |
| `/mode [mode]` | `read-only`, `ask` (default), `auto-edit` (edits don't ask), `full-auto` (nothing asks) |
| `/think` | toggle thinking |
| `/undo` | restore files to before the agent's last turn |
| `/jobs [stop [n]]` | list what the agent started in the background (dev servers, watchers), or stop it |
| `/diff [session]` | what the agent's last turn of changes changed (files with lines added and removed, then the diff); `session`: everything since its first change |
| `/stats` | numbers for the last task: time, steps, tokens and speed |
| `!command` | run a command yourself in the project folder, without asking; the model doesn't see it. `!!command` also shows its output to the model with your next message |
| `/status` | the version, model, approval mode, thinking, context size and config files, with where each setting came from |
| `/btw question` | ask about the conversation so far (what it changed, why); answered without tools, and neither question nor answer is kept in the conversation |
| `/context [size]` | what fills the context window: instructions, project file, tool definitions, messages, tool results, and the largest single items. With a size (`/context 32k`), sets it for this session: more room on a Mac with more memory. If the model runs out of GPU memory, pumila halves it and carries on |
| `/compact [focus]` | summarise the conversation now to free space, optionally saying what to keep (`/compact keep the failing test names`) |
| `/init` | draft an `AGENTS.md` for the project: commands and layout from your files, a short overview from the model; you see it before it's written |
| `/clear` · `/help` · `/exit` | |

**Undo:** in a git repo, pumila snapshots the working tree before the agent's first change in each turn (under `refs/pumila/`, without touching your index or branch), so `/undo` also reverts what commands changed. Outside git it restores the files the agent wrote.

**Dev servers:** when you want to see what the agent built, it can start a server in the background (after you approve it, in the default mode). pumila shows the address, keeps the server running while you work, lists it in `/jobs`, and stops it when you quit. At most three run at once. A one-shot `pumila run` stops them when it finishes.

**Project instructions:** put notes for the agent in `AGENTS.md` (or `SMOLCODER.md`, from before the rename) at the project root (how to run tests, conventions), or let `/init` draft one. It's sent with every request, so keep it short: `/context` shows what it costs.

**Project config:** `.pumila/config.toml` (or, without one, `.smolcoder/config.toml` from before the rename) can set `test_command`, `model`, `num_ctx`, `temperature` and `think`. It can't change the approval mode or allow secrets: that's only possible from your own config or the command line, because a cloned repo isn't trusted. For the same reason it can lower `num_ctx` but not raise it above yours, and it can't choose an Ollama cloud model.

## Use it in your editor

`pumila acp` runs the agent for editors that speak the [Agent Client Protocol](https://agentclientprotocol.com): Zed, JetBrains IDEs, and VS Code with a community extension. The editor starts it, chooses the project folder, and shows the agent's replies, its tool calls, and the diffs to approve. Approvals (mode), model, thinking and the context size are in the editor's own menus; `/undo`, `/clear`, `/compact`, `/context`, `/jobs`, `/status` and `/btw` work as in the terminal. Your user config applies as usual.

Editors started from the Dock may not see your shell's `PATH`, so give the full path that `which pumila` prints (`where pumila` on Windows).

Add pumila as a custom agent. The entry is the same in each editor; only the file and the key it goes under differ:

```json
"pumila": { "command": "/Users/you/.local/bin/pumila", "args": ["acp"], "env": {} }
```

| Editor | Where | Put the entry under |
|---|---|---|
| **Zed** | `settings.json` (Agent settings → External Agents → Add Custom Agent) | `agent_servers`, and add `"type": "custom"` to it |
| **JetBrains IDEs** (AI Assistant) | `~/.jetbrains/acp.json` (AI Chat menu → Add Custom Agent) | `agent_servers` |
| **VS Code** | your user `settings.json`, with the community [ACP Client](https://marketplace.visualstudio.com/items?itemName=formulahendry.acp-client) extension installed; then pick pumila under Agents in its panel | `acp.agents` |

VS Code has no built-in support yet. ACP Client isn't ours, and it sends usage data unless VS Code's `telemetry.telemetryLevel` is `off`. Its other preset agents download and run npm packages when you pick them. A pumila extension for VS Code is planned.

For now:
- Commands run in pumila's own sandbox, not in the editor's terminal.
- Files are read from and written to disk, so save your changes before asking.
- MCP servers, images and reopening past sessions aren't supported yet.

## Web UI

`pumila serve` prints a link ending in `?token=…`. Open it once and the browser stays signed in (the token lives in your data folder; delete `server_token` there to reset it).

The page has three columns:

- **Left: Open a project folder.** A folder browser lists the folders on your computer (names only) and marks git repositories. Click a folder to go inside it, as deep as you like; the Open button names the folder it will open, so you can give pumila one project inside your Desktop rather than the whole Desktop. A typed path works too. Below it, the folders you have open.
- **Middle: the Agent conversation.** Describe a task and watch the agent work. Edits show as diffs with Allow / Always allow / Deny (plus optional feedback); Stop (or Esc) and Undo are one click. The task box takes the commands the terminal has: `/undo`, `/clear`, `/compact`, `/context [size]`, `/btw`, `/mode`, `/model`, `/think` and `/help`.
- **Right: a panel, open by default.** Models: what's in memory (with Unload), Load for each installed model (one model in memory at a time), tags for what each can do, and downloads with a progress bar. With a folder open: a live meter of what fills the context window, the commands and tips. Then what's new in the latest release.

**Chat (no files)** is a plain chat with a model picker, for questions without a project:

- Saved conversations, stored locally in SQLite in your data folder (macOS: `~/Library/Application Support/pumila/`, Linux: `~/.local/share/pumila/`, Windows: `%LOCALAPPDATA%\pumila\`).
- Per-chat system prompt, temperature and context length (16K by default).
- A "Think" toggle for reasoning models, shown in a collapsible block.

Light and dark themes follow your system, or pick one at the bottom of the sidebar.

The server listens only on `127.0.0.1`, requires the token on every request, refuses unknown `Host` headers (DNS rebinding) and cross-origin writes (CSRF), so other websites you visit can't drive the agent.

## Which model for your Mac?

On an Apple Silicon Mac the GPU shares the system memory, so memory decides the model and the context size (`TIERS` in `core/models/catalog.py`):

| Memory | Model | Context | Measured |
|---|---|---|---|
| 8 GB | `qwen3.5:4b` | 8K | No |
| 16 GB | `qwen3.5:9b` | 16K | Yes, on the eval ladder |
| 24–48 GB | `qwen3.5:9b` | 32K | No |
| 64 GB or more | `muse-glimmer-1.5:30b-nvfp4` | 64K | Yes, on a 64 GB Mac |

A measured row's context is used by itself. Its model isn't, since it may not be installed: `pumila setup` offers to download it and make it your default. For the other rows, `pumila setup` suggests the row's model and context size and changes your config only after a yes. Your config and flags always win, and `/context` changes the size for a session.

**On a 16 GB Mac** (Apple M4), `qwen3.5:9b` at 16K passed 59 of 69 runs of tiers 1–3 (tier 1 26/27, tier 2 27/30, tier 3 6/12) at about 31 tokens/s, peaking at 13 GB. At 32K it ran out of GPU memory in 2 of 8 tier-3 runs on December 13 and in none of 8 on December 17, scoring about the same (5/8 against 4/8 at 16K on the same seeds). That isn't enough to change the default, so it stays at 16K. If a context runs out of memory, pumila halves it and carries on with the task.

### Bigger Macs

Measured on a 64 GB Mac (Apple M5 Pro) in December 2026 with Ollama 0.40.24 (tiers 4–5 and all of `muse-glimmer-1.5`: 0.40.25), thinking off. Tiers 1–3 ran at 64K, the default on 64 GB, three trials each; tiers 4–5 ran at 128K, six trials each (seeds 1–6). Speed is for tiers 1–3. On a Mac with 64 GB or more, `pumila setup` suggests `muse-glimmer-1.5:30b-nvfp4` and offers `qwen4:35b-a3b-nvfp4` too; for the others, set `model` in your config.

| Model | Download | Tiers 1–3 | Tier 3 | Tiers 4–5 | Speed |
|---|---|---|---|---|---|
| `muse-glimmer-1.5:30b-nvfp4` | 19.3 GB | 66/69 | 12/12 | 30/30 | 53 tokens/s |
| `qwen4:35b-a3b-nvfp4` | 35.9 GB | 66/69 | 12/12 | 24/30 | 77 tokens/s |
| `qwen3-coder-next`, NVFP4 (see below) | 45.5 GB | 67/69 | 10/12 | 9/30 | 68 tokens/s |
| `qwen3.8:27b-mxfp8` | 30.4 GB | 66/69 | 12/12 | 17/30 | 35 tokens/s |
| `qwen3.5:9b` | 7.6 GB | 60/69 | 8/12 | 2/30 | 76 tokens/s |
| `flint-1.1:40b-a2b-nvfp4` | 23.6 GB | 57/69 | 6/12 | 2/30 | 23 tokens/s |
| `gpt-oss:20b` | 13.8 GB | 49/69 | 3/12 | 5/30 | 65 tokens/s |

The tier 4–5 scores are from after a fix on December 22: before it, the agent's `python3` on this Mac was too old for `pagekit`, the project behind three of the five tier 4–5 tasks. That had held `qwen4` back (15/30 before, 24/30 after); the others changed by 4 runs or fewer (E15 in [`evals/ISSUES.md`](evals/ISSUES.md)). `muse-glimmer-1.5` wasn't rerun, as it passed everything even before the fix.

- **64K is the default context on 64 GB.** In sessions of eight requests to one agent (`evals/sessions`, three tries each), `qwen4:35b-a3b-nvfp4` passed about as many requests at 32K, 64K and 128K, and finished them about twice as fast at 64K as at 32K, which trims the conversation far more often.
- **The gain is on tier 3 and up**, changes across a bigger project. On tiers 1–2 the top four pass nearly everything. It's the model, not the memory: `qwen3.5:9b` scored about the same on tiers 1–3 at 16K, 64K and 128K (58, 60 and 58 of 69).
- **`muse-glimmer-1.5:30b-nvfp4` is the pick:** it passed every tier 4–5 run and, in the long sessions at 64K, all 48 requests in three tries; `qwen4:35b-a3b-nvfp4` passed 21 to 35 of 48 in four such tests, and `qwen3.8:27b-mxfp8` 28 in one. One more try at macOS's standard GPU memory limit (without the `sysctl` below) passed all 16 requests, peaking at 50 GB, with no step-down.
- **Use Ollama 0.40.26 or later with it:** the same long sessions took `muse` 44 minutes there, against 124 on 0.40.25, and 15 tier 4–5 runs took 19 minutes against 46. The older version kept failing to restore `muse`'s prompt cache and read the whole prompt again; on 0.40.26 that didn't happen once in 36 runs. All 48 session requests passed again, but one of the six sessions failed its final check ([`evals/ISSUES.md`](evals/ISSUES.md#muses-long-sessions-on-ollama-04026-2026-12-26)). `qwen4` took 23 to 54 minutes for the sessions, on earlier Ollama versions.
- **The others:** `qwen4:35b-a3b-nvfp4` stays on the list as the faster choice: as accurate on tiers 1–3 and the fastest. `qwen3.8:27b-mxfp8` matches it on accuracy at half the speed. `flint-1.1` and `gpt-oss:20b` fall behind: the repeat guard stopped flint 10 times, and gpt-oss often ends a task before it's done.
- **Another engine is still somewhat faster for `muse`.** Through Splash 1.9.1, with a test backend that isn't in pumila, `muse` passed all 30 tier 4–5 runs in 26 minutes and its long sessions in 30, at under half the memory. Ollama 0.40.25, with the cache fault above, took 97 and 124 minutes; 0.40.26 takes 44 for the sessions, so most of that lead is gone. Through Splash it also failed one of the two sessions in all three tries, by a mistake it made in one of three on Ollama 0.40.26. Details in [`evals/ISSUES.md`](evals/ISSUES.md#muse-through-splash-another-engine-2026-12-24).
- **`qwen3.5:9b` scores the same on either Mac** (59/69 on 16 GB, 58/69 on 64 GB, both at 16K); the 64 GB Mac runs it more than twice as fast (37 min against 97 min for tiers 1–3).
- **`qwen3-coder-next` was measured as an NVFP4 build made with `ollama create --quantize nvfp4`** from Qwen's own weights. The library's `qwen3-coder-next` tag is another build and hasn't been measured. Loading it on the 64 GB Mac needed a larger GPU memory limit: `sudo sysctl iogpu.wired_limit_mb=58000`, which resets at reboot.
- **`muse-glimmer-1.5` always thinks:** Ollama can't turn it off, so all its runs had thinking on.
- **Thinking on didn't help `qwen4`:** `qwen4:35b-a3b-nvfp4` scored 11/12 and 10/12 on tier 3 at two thinking levels (tried with a test build: pumila has no level setting), against 11/12 with it off, and took 17–24 minutes against 13. Not final: pumila's loop guard sometimes cuts off long reasoning, an open issue.
- **Not measured yet:** Macs with 24–48 GB, and how much memory each model needs. On the 64 GB Mac, Ollama's MLX runner grows its cache into the memory it has, so its peak there (up to 82 GB reported) says nothing about a smaller Mac.

### Suggested models

On a 16 GB Mac, keep the model file at or under ~10 GB so the OS and your apps keep enough memory. `pumila setup` and the web UI suggest the ones that fit your Mac (the list lives in `core/models/catalog.py`). Sizes are from ollama.com/library, checked December 2026; where a tag lists a range, this is the larger size, the build a Mac downloads:

| Model | Size | Notes |
|---|---|---|
| `qwen3.5:9b` | 7.6 GB | **Default.** Tools, thinking, vision, 256K context; reliable native tool calls in our tests |
| `gemma4:12b-it-qat` | 7.2 GB | Passed 47 of 69 tier 1–3 runs on a 16 GB Mac, at less than half the speed of qwen3.5:9b |
| `qwen3.5:4b` | 4.0 GB | Lightweight, for 8 GB machines. Passed 40 of 69 tier 1–3 runs, measured on a 16 GB Mac |
| `muse-glimmer-1.5:30b-nvfp4` | 19.3 GB | For 64 GB Macs, and the pick there: the most accurate in our tests; use Ollama 0.40.26 or later; always thinks |
| `qwen4:35b-a3b-nvfp4` | 35.9 GB | For 64 GB Macs: faster than `muse-glimmer-1.5`, passes fewer of the hardest tasks |

Measured on a Mac with 16 GB: `qwen3.5:9b` generates about 30 tokens/s and loads in about 5 s; `gemma4:12b-it-qat` generates about 13 tokens/s.

## Configuration

Settings come from (later wins): defaults → this Mac's measured memory row (see [Which model for your Mac?](https://github.com/wchawkins/pumila#which-model-for-your-mac)) → your config (`~/Library/Application Support/pumila/config.toml` on macOS, `~/.config/pumila/config.toml` on Linux, `%LOCALAPPDATA%\pumila\config.toml` on Windows; smolcoder's folder while you still have it and no pumila folder) → the project's `.pumila/config.toml` → command-line flags.

```toml
model = "qwen3.5:9b"      # or "auto"
mode = "ask"
num_ctx = 16384
max_steps = 30
test_command = "pytest -q"

[router]                  # only used when model = "auto"
switch_margin = 0.2       # how much better another model must rank before it's worth a ~5 s swap
roles = { debug = ["gemma4:12b-it-qat", "qwen3.5:9b"] }   # best first, per category
# model = "qwen3.5:0.8b"  # optional tiny classifier (briefly shares memory with the main model)
```

**Browser tool (optional, experimental).** With it, the agent can check its own work on a web app: it opens a page in headless Chrome, reads it as text together with console errors and failed requests, clicks and types. It's off by default, since every extra tool takes context and attention from a small model, and only `muse-glimmer-1.5:30b-nvfp4` has been measured with it: offered this tool and the next one, it still passed all 15 tier 4–5 runs (details in [`evals/ISSUES.md`](evals/ISSUES.md#the-optional-tools-with-muse-2026-12-26)). To use it, install pumila with its extra, `uv tool install 'pumila-ai[browser]'`, and set `browser = true` in your own config (a project's config can't switch it on). It uses the Google Chrome or Microsoft Edge you have, with a fresh, empty profile: never your tabs, cookies or passwords. Only servers on this computer can be opened, and pages can't load anything from elsewhere, so fonts or scripts from a CDN will be missing. In *ask* and *auto-edit* mode it asks before each action, like commands do.

**Reading web pages (optional, experimental).** With `read_web = true` in your own config, the agent can read a public web page as text, for example a GitHub repository's front page or a library's documentation. It asks before each page, and "don't ask again" covers that one site for the session; in *full-auto* mode it doesn't ask. It only fetches: no clicking, logging in, cookies or scripts, so pages that need JavaScript come out nearly empty. It refuses addresses on your computer or local network. Web pages are untrusted text, and a page could try to talk the model into something, so read what it asks to do afterwards as carefully as ever.

**Auto model choice.** With `model = "auto"` (or `--model auto`, `/model auto`, or *Auto* in the web picker), pumila picks a model once at the start of each task, never between steps, because only one model fits in memory and swapping costs about 5 s. It tries cheap rules first: an `@model` mention, attached images, and keywords (debug, code edit, explain, plan, quick question). Only if the rules are unsure, and the answer could change the choice, does it ask the model that's already loaded to classify the task, which takes about 1 s. It keeps the loaded model unless another ranks higher by more than `switch_margin`, and it always says why it chose. Categories: `code_edit`, `debug`, `explain`, `plan`, `quick`. A project config can set `model = "auto"`, but only your own config can set `[router]`.

> The built-in rankings put `qwen3.5:9b` first for every category, so until you set `roles` (or the eval suite seeds better defaults), Auto keeps whatever model is loaded, or picks `qwen3.5:9b` when nothing suitable is loaded.

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_HOST` | `http://localhost:11434` | Where Ollama is running |
| `PUMILA_DATA_DIR` | per-user data folder | Where chats, CLI history and the web UI's token are kept |
| `PORT` (for `run.sh`) | `8000` | Web UI port |

## Evals

`pumila eval` runs the agent on a ladder of 28 realistic tasks in five tiers, from one-file fixes to apps built from scratch. Hidden tests score each one, and the model's claims don't count. See [evals/README.md](https://github.com/wchawkins/pumila/blob/main/evals/README.md) for the tasks and [evals/ISSUES.md](https://github.com/wchawkins/pumila/blob/main/evals/ISSUES.md) for what still fails.

The tiers:

1. One file, and the task says where.
2. Find and fix in a small project.
3. Changes across a 650-line project.
4. A project too big to read whole, or a web app from scratch.
5. Long tasks with many requirements.

Results on a Mac with 16 GB, thinking off, 16K context, three trials of each task (December 2026):

| Model | Tier 1 | Tier 2 | Tier 3 | Tiers 1–3 | Speed |
|---|---|---|---|---|---|
| `qwen3.5:9b` | 26/27 | 27/30 | 6/12 | 59/69 | 31 tokens/s |
| `ornith:9b` | 20/27 | 28/30 | 6/12 | 54/69 | 18 tokens/s |
| `mimo-v2.6:9b` | 20/27 | 25/30 | 6/12 | 51/69 | 15 tokens/s |
| `gpt-oss:20b` | 21/27 | 22/30 | 4/12 | 47/69 | 24 tokens/s |
| `gemma4:12b-it-qat` | 21/27 | 25/30 | 1/12 | 47/69 | 13 tokens/s |
| `qwen3.5:4b` | 17/27 | 22/30 | 1/12 | 40/69 | 25 tokens/s |
| `gemma4:e4b` | 17/27 | 17/30 | 0/12 | 34/69 | 57 tokens/s |

On tiers 4–5 at 32K, `gemma4:12b-it-qat` passed 4 of 15, `qwen3.5:9b` 2, `ornith:9b` and `gpt-oss:20b` 1 each, and `qwen3.5:4b` and `gemma4:e4b` none. `mimo-v2.6:9b` ran out of GPU memory in 3 of its 15 runs, so it has no score there. Every run, and results from Macs with more memory, are on [pumila.dev/benchmarks](https://pumila.dev/benchmarks/).

- **Tiers 1–2 are where pumila should be dependable.** `qwen3.5:9b`'s misses there are mostly one task, `traceback-keyerror`, where it drops a required conversion and reports success.
- **`qwen3.5:9b` is the default:** the most accurate on tiers 1–3 on a 16 GB Mac, and faster than every model but `gemma4:e4b`, which passes far fewer tasks. gemma4:12b runs out of time first: 13 of its 22 failures are timeouts.
- **Tiers 4–5 mark the ceiling** of a small local model; they aren't tuned for.

## Roadmap

1. ~~Package layout, one-model-in-memory manager~~
2. ~~Agent engine and CLI: tools, workspace sandbox, approvals, git checkpoints and undo~~
3. ~~Agent mode in the web UI, protected by a startup token~~
4. ~~Model router: Auto or manual choice~~
5. ~~Eval suite and tuned system prompts~~
6. ~~Windows support, `pumila setup`, packaging and installers~~
7. IDE integration: ~~ACP adapter (Zed, JetBrains, and VS Code through the community ACP Client extension)~~, then our own VS Code extension
8. Speed: faster runs on the same hardware, with no new features. Each change is measured on the eval ladder before it's kept.
   - ~~**Measure prompt reuse.**~~ Done: Ollama reuses the prompt when a step only adds to it, but any change to earlier history means processing it all again, at about 240 tokens/s on a 16 GB Mac. Context trims and summaries caused about 40% of prompt time in a tier 1–3 eval run.
   - ~~**Fewer, bigger trims.**~~ Done in 0.3.0: trims cut to half the context, out-of-date output first, and go by Ollama's real token counts. On two tier 3 eval runs, re-processing after trims fell from 15.3 to 8.9 and 11.4 minutes, with the pass rate within the noise. (A 32K context removed the trims, but ran out of GPU memory on 16 GB.)
   - **A smaller fixed prompt.** The system prompt and tool descriptions (about 1,700 tokens) start every task; after the first step they're cached, so this mainly speeds up each task's start.
   - **Fewer re-reads after edits.** Show a few lines around each change in the edit result, so the model doesn't spend a step reading the file again.
   - **Keep the model loaded during a session.** Avoid a reload of about 5 s after a few idle minutes.
   - **Less commentary before tool calls.** Shorter text between actions, as long as accuracy holds.
   - **Relative paths in commands.** Stop the model prefixing commands with `cd <absolute path>`, which costs time and sometimes points at the wrong folder.
   - **A right-sized reply reserve.** Hold back less of the context for the model's reply, for fewer trims and summaries.
   - **Runtime settings in `pumila setup --check`.** Report whether Ollama's flash attention and KV-cache settings are on (matters most for gemma).
9. ~~Larger Macs: measure context sizes and bigger models on a Mac with 64 GB~~ Done: the 64 GB row is measured (64K, `muse-glimmer-1.5:30b-nvfp4`). Macs with 24–48 GB aren't measured yet.

## Contributing

To work on pumila itself, clone the repository and run `./run.sh` (macOS and Linux) or `.\run.ps1` (Windows). It creates `.venv`, installs pumila in editable mode and opens the web UI.

Contributions are welcome. See [CONTRIBUTING.md](https://github.com/wchawkins/pumila/blob/main/CONTRIBUTING.md). The most useful one is a new eval task: a small, realistic problem your local model gets wrong. Please report security problems privately, as described in [SECURITY.md](https://github.com/wchawkins/pumila/blob/main/SECURITY.md). Everyone taking part follows the [code of conduct](https://github.com/wchawkins/pumila/blob/main/CODE_OF_CONDUCT.md).

## License

[Apache-2.0](https://github.com/wchawkins/pumila/blob/main/LICENSE)
