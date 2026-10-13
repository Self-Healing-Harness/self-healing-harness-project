#!/bin/zsh

# Save a PNG image currently on the macOS clipboard and put its path back
# on the clipboard, so Cmd+V pastes a usable file path into a terminal.

set -euo pipefail

if ! command -v pngpaste >/dev/null 2>&1; then
  print -u2 "pngpaste is required. Install it with: brew install pngpaste"
  exit 1
fi

stamp=$(date +%Y%m%d-%H%M%S)
output="/tmp/screenshot-${stamp}.png"

pngpaste "$output"
print -n -- "$output" | pbcopy
print "$output"
