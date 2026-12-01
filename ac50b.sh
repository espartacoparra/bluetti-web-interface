#!/usr/bin/env bash
# Launcher for the AC50B dashboard. Run from anywhere:
#   ./ac50b.sh            -> starts the dashboard (same as: ac50b serve)
#   ./ac50b.sh scan       -> lists nearby stations
#   ./ac50b.sh serve --demo
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/.venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "No encuentro el entorno en $ROOT/.venv. Créalo con:" >&2
  echo "  python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

# No subcommand, or only serve options (--demo, --address, ...): default to serve.
if [[ $# -eq 0 || "${1:-}" == --* ]]; then
  set -- serve "$@"
fi

cd "$ROOT"
exec "$PY" -m ac50b.cli "$@"
