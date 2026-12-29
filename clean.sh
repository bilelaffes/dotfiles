#!/bin/bash
set -eu

DOTFILES_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
if ! command -v brew >/dev/null 2>&1; then
    for DOTFILES_BIN in /opt/homebrew/bin /home/linuxbrew/.linuxbrew/bin "$HOME/.linuxbrew/bin" /usr/local/bin; do
        if [ -x "$DOTFILES_BIN/brew" ]; then
            export PATH="$DOTFILES_BIN:$PATH"
            break
        fi
    done
fi
if ! command -v python3 >/dev/null 2>&1; then
    echo 'Python 3.9 ou plus récent est nécessaire.' >&2
    exit 1
fi
exec python3 -I -B "$DOTFILES_ROOT/scripts/clean.py" "$@"
