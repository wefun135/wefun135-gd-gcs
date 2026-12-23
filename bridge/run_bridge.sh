#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
  exec "$SCRIPT_DIR/.venv/bin/python" -u "$SCRIPT_DIR/bridge.py" "$@"
elif command -v python3.12 >/dev/null 2>&1; then
  exec python3.12 -u "$SCRIPT_DIR/bridge.py" "$@"
else
  exec python3 -u "$SCRIPT_DIR/bridge.py" "$@"
fi
