# smolcoder

**An on-prem code agent built for small local models and machines with limited GPU memory.**

smolcoder runs entirely on your own hardware through [Ollama](https://ollama.com). No cloud API, no telemetry.
It's designed around what small models (roughly 4–14B parameters) and modest machines (a 16 GB laptop or mini PC) can do reliably:

- **One model in memory at a time.** Switching models unloads the others first, so they never compete for GPU memory.
- **Routing that knows a model swap costs seconds.** It chooses a model once per task and stays with it unless switching is clearly worth it. *(planned)*
- **Edits small models get right:** search/replace blocks, line-windowed file reads, trimmed tool output, a cheap repo map. *(planned)*
- **Prompts measured with evals**, not guesswork. *(planned)*

> **Status: pre-alpha.** Today smolcoder is a local chat UI with model management. The agent engine, the CLI and the router are being built. See [Roadmap](#roadmap).

## Requirements

- macOS or Linux, Python 3.11+
- [Ollama](https://ollama.com/download) running locally (`ollama --version` should work)
- At least one model, for example `ollama pull qwen3.5:9b`

## Quick start (from source)

```bash
git clone https://github.com/wchawkins/smolcoder.git
cd smolcoder
./run.sh            # creates .venv, installs smolcoder, opens the web UI at http://127.0.0.1:8000
```

Or, inside a virtual environment: `pip install -e ".[dev]"`, then `smolcoder serve`.

## Web UI (today)

- Streaming chat with a model picker. Picking a model unloads the others and preloads the new one.
- Saved conversations, stored locally in SQLite (macOS: `~/Library/Application Support/smolcoder/`, Linux: `~/.local/share/smolcoder/`).
- Download, list and delete models, with a progress bar.
- Per-chat system prompt, temperature and context length.
- A "Think" toggle for reasoning models, shown in a collapsible block.

The server listens only on `127.0.0.1` and refuses other addresses.

## Which models fit in 16 GB?

Keep the model file at or under ~10 GB so the OS and your apps keep enough memory. Sizes are from ollama.com/library, checked December 2026:

| Model | Size | Notes |
|---|---|---|
| `qwen3.5:9b` | 6.6 GB | **Default.** Tools, thinking, vision, 256K context; reliable native tool calls in our tests |
| `gemma4:12b-it-qat` | 7.2 GB | Stronger on some coding benchmarks; about half the speed of qwen3.5:9b on an M4 |
| `gemma4:e4b` | 6.6 GB | Fast everyday chat |
| `qwen3.5:4b` | 3.3 GB | Lightweight; for 8 GB machines |

Measured on a Mac Mini M4 with 16 GB: `qwen3.5:9b` generates about 25 tokens/s and loads in about 5 s; `gemma4:12b-it-qat` generates about 13 tokens/s.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_HOST` | `http://localhost:11434` | Where Ollama is running |
| `SMOLCODER_DATA_DIR` | per-user data folder | Where chats are stored |
| `PORT` (for `run.sh`) | `8000` | Web UI port |

## Roadmap

1. ~~Package layout, one-model-in-memory manager~~
2. Agent engine and CLI: tools, workspace sandbox, approvals, git checkpoints and undo
3. Agent mode in the web UI, protected by a startup token
4. Model router: Auto or manual choice
5. Eval suite and tuned system prompts
6. IDE integration: ACP adapter (Zed, JetBrains), then a VS Code extension

## Contributing

Contributions are welcome once the repository is public. Run the tests with `pytest` and the linter with `ruff check src tests`.

## License

[Apache-2.0](LICENSE)
