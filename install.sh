#!/bin/sh
# Install smolcoder on macOS or Linux. Read it first if you like: it's short, and it asks before any change.
#
#   curl -LsSf https://github.com/wchawkins/smolcoder/releases/latest/download/install.sh | sh
#
# What it does:
#   1. Finds uv (https://docs.astral.sh/uv), the Python package manager smolcoder installs with.
#      If uv is missing, it shows Astral's official installer and runs it only if you say yes.
#   2. uv tool install smolcoder: an isolated environment, with Python downloaded by uv if needed.
#   3. Puts uv's tool folder on your PATH (uv tool update-shell) if it isn't already.
#   4. Offers to run `smolcoder setup`, which checks for Ollama and a model (and asks before changing anything).
#
# Settings (for testing, or to install something other than the latest release):
#   SMOLCODER_PACKAGE   what to install (default: smolcoder), e.g. a path to a wheel
#   SMOLCODER_NO_MODIFY_PATH=1   skip step 3
set -eu

PACKAGE="${SMOLCODER_PACKAGE:-smolcoder}"
UV_INSTALLER="https://astral.sh/uv/install.sh"

say() { printf '%s\n' "$*"; }

# Questions go to the terminal: when this script is piped into sh, stdin is the script itself.
# With no terminal (CI, a pipe with no tty), every answer is the default.
ask() {  # ask "question" default(y|n)
    if [ "$2" = y ]; then hint="[Y/n]"; else hint="[y/N]"; fi
    if ! (: </dev/tty) 2>/dev/null; then
        [ "$2" = y ]
        return
    fi
    printf '%s %s ' "$1" "$hint" >/dev/tty
    read -r answer </dev/tty || answer=""
    case "$answer" in
        [yY] | [yY][eE][sS]) return 0 ;;
        "") [ "$2" = y ] ;;
        *) return 1 ;;
    esac
}

find_uv() {
    if command -v uv >/dev/null 2>&1; then
        command -v uv
        return
    fi
    # Where Astral's installer puts it; not on PATH until a new shell starts.
    for candidate in "${XDG_BIN_HOME:-$HOME/.local/bin}/uv" "$HOME/.cargo/bin/uv"; do
        if [ -x "$candidate" ]; then
            say "$candidate"
            return
        fi
    done
    return 1
}

# Everything runs from main, called on the last line: if the download is cut short, a partial
# script defines functions and does nothing.
main() {
    UV="$(find_uv || true)"
    if [ -z "$UV" ]; then
        say "smolcoder installs with uv, Astral's Python package manager (https://docs.astral.sh/uv)."
        say "uv isn't installed. Astral's official installer is:"
        say "    curl -LsSf $UV_INSTALLER | sh"
        if ! ask "Run it now?" n; then
            say "Nothing was changed. Install uv yourself and run this again, or use pipx: pipx install smolcoder"
            exit 1
        fi
        curl -LsSf "$UV_INSTALLER" | sh
        UV="$(find_uv || true)"
        if [ -z "$UV" ]; then
            say "uv was installed, but this script can't find it. Open a new terminal and run this again."
            exit 1
        fi
    fi

    say "Installing smolcoder with $UV"
    "$UV" tool install --upgrade "$PACKAGE"

    BIN_DIR="$("$UV" tool dir --bin)"
    SMOLCODER="$BIN_DIR/smolcoder"
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *)
            if [ "${SMOLCODER_NO_MODIFY_PATH:-}" = 1 ]; then
                say "Add $BIN_DIR to your PATH to run smolcoder by name."
            else
                "$UV" tool update-shell
                say "Open a new terminal (or add $BIN_DIR to PATH) to run smolcoder by name."
            fi
            ;;
    esac

    "$SMOLCODER" --version
    if ask "Run smolcoder setup now (checks for Ollama and a model, and asks before each change)?" y; then
        if (: </dev/tty) 2>/dev/null; then
            "$SMOLCODER" setup </dev/tty
        else
            "$SMOLCODER" setup --check || true
        fi
    else
        say "Next: run smolcoder setup"
    fi
}

main "$@"
