#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cmd="cd '$app_dir' && .venv/bin/python configure.py"

if id -nG | tr ' ' '\n' | grep -qx uucp; then
  cd "$app_dir"
  exec .venv/bin/python configure.py
fi

exec sg uucp -c "$cmd"
