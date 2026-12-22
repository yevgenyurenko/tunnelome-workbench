#!/usr/bin/env bash
# Tunnelome Workbench v0.1.0-alpha.3 - Linux launcher
# Usage:  ./start_tunnelome_workbench.sh [tunnelome_gui options, e.g. --port 8010]
#         ./start_tunnelome_workbench.sh --cyp3a4-root /path/to/authorized_fixtures
# Set TUNNELOME_NO_BROWSER=1 to skip automatic browser opening.
set -u

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR" || exit 1

find_python() {
  local candidate
  for candidate in "${TUNNELOME_PYTHON:-}" python3.14 python3.13 python3.12 python3.11 python3 python; do
    [ -n "$candidate" ] || continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python)" || {
  echo "Tunnelome Workbench needs Python 3.11 or newer (standard library only)." >&2
  echo "Install it, for example:  sudo apt install python3   (Debian/Ubuntu)" >&2
  echo "or set TUNNELOME_PYTHON=/path/to/python3.11 and run this launcher again." >&2
  exit 1
}

echo "Starting Tunnelome Workbench with $PYTHON ($("$PYTHON" --version 2>&1))"
echo "Press Ctrl+C to stop the local server."
if [ "${TUNNELOME_NO_BROWSER:-0}" = "1" ]; then
  exec "$PYTHON" -m tunnelome_gui "$@"
fi
exec "$PYTHON" -m tunnelome_gui --open-browser "$@"
