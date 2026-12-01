#!/usr/bin/env bash
# Launcher for Bluetti Monitor. Run from anywhere:
#   ./bluetti-monitor.sh            -> starts the monitor (same as: bluetti-monitor serve)
#   ./bluetti-monitor.sh scan       -> lists nearby stations
#   ./bluetti-monitor.sh serve --demo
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
exec "$PY" -m bluetti_monitor.cli "$@"
