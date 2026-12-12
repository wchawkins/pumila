#!/usr/bin/env bash
# Developer launcher: create .venv, install smolcoder in editable mode, start the web UI.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "Creating virtual environment in .venv…"
  if [ "$(uname)" = "Darwin" ]; then
    # iCloud (Desktop & Documents sync) marks synced files "hidden", and Python 3.13+
    # ignores hidden .pth files. A folder ending in .nosync is never synced.
    python3 -m venv .venv.nosync && ln -s .venv.nosync .venv
  else
    python3 -m venv .venv
  fi
fi

# Reinstall only when pyproject.toml changes.
if [ ! -f .venv/.deps-ok ] || [ pyproject.toml -nt .venv/.deps-ok ]; then
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -e ".[dev]"
  # Belt and braces for the iCloud "hidden" flag (see above). No-op elsewhere.
  if command -v chflags >/dev/null; then chflags nohidden .venv/lib/python3*/site-packages/*.pth 2>/dev/null || true; fi
  touch .venv/.deps-ok
fi

if ! curl -sf http://localhost:11434/api/version >/dev/null 2>&1; then
  echo "⚠️  Ollama isn't responding on localhost:11434. Open the Ollama app first."
fi

exec .venv/bin/smolcoder serve --port "${PORT:-8000}" "$@"
