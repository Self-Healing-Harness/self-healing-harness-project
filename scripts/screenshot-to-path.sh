#!/bin/zsh

# Interactive screenshot selection that saves the image and puts its path
# on the macOS clipboard, ready for Cmd+V in a terminal.

set -euo pipefail

output="/tmp/screenshot-$(date +%Y%m%d-%H%M%S).png"

if ! screencapture -i -o "$output"; then
  exit 0
fi

if [[ -f "$output" ]]; then
  print -n -- "$output" | pbcopy
fi
