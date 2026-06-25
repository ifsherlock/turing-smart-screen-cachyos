#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
disable_internal_tray="${TURING_DISABLE_INTERNAL_TRAY:-0}"
cmd="cd '$app_dir' && TURING_DISABLE_INTERNAL_TRAY='$disable_internal_tray' .venv/bin/python main.py"

if id -nG | tr ' ' '\n' | grep -qx uucp; then
  cd "$app_dir"
  exec env TURING_DISABLE_INTERNAL_TRAY="$disable_internal_tray" .venv/bin/python main.py
fi

exec sg uucp -c "$cmd"
