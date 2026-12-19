#!/bin/sh
# Safe to run again. Never replaces a file it did not create.
set -eu
root=$(cd "$(dirname "$0")" && pwd -P)
dry=${1:-}
status=0

run() {
  if [ "$dry" = "--dry-run" ]; then echo "Would run: $*"; else "$@"; fi
}

link() { # source target
  if [ "$(readlink "$2" 2>/dev/null || true)" = "$1" ]; then return; fi
  if [ -e "$2" ] || [ -L "$2" ]; then
    echo "Already exists, not replaced: $2" >&2
    status=1
    return
  fi
  run mkdir -p "$(dirname "$2")"
  run ln -s "$1" "$2"
}

config="$HOME/.config/pi-memory/config.json"
if [ ! -e "$config" ]; then
  run mkdir -p "$(dirname "$config")"
  run cp "$root/config.example.json" "$config"
fi

link "$root/bin/mem" "$HOME/.local/bin/mem"
link "$root/skills/handoff" "$HOME/.agents/skills/handoff"
link "$root/skills/dream" "$HOME/.agents/skills/dream"

agents="$HOME/.pi/agent/AGENTS.md"
if ! grep -qs '<!-- pi-memory -->' "$agents"; then
  if [ "$dry" = "--dry-run" ]; then
    echo "Would run: append a short guide to $agents"
  else
    mkdir -p "$(dirname "$agents")"
    if [ -s "$agents" ]; then printf '\n\n' >> "$agents"; fi
    cat >> "$agents" <<'TEXT'
<!-- pi-memory -->
When continuing earlier work, run `mem notes` first to see this project's notes; use `mem search` when you need the original details.
<!-- /pi-memory -->
TEXT
  fi
fi

if [ "$dry" != "--dry-run" ]; then
  echo "Config file: $config"
  case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: ~/.local/bin is not in PATH, so the mem command will not be found." ;; esac
fi
exit $status
