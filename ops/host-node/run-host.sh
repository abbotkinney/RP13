#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"

PYTHON="$ROOT/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
  echo "Missing .venv. Follow ops/host-node/README.md first." >&2
  exit 2
fi

if [ ! -f "$ROOT/anchors.bin" ]; then
  echo "Missing anchors.bin; build it with: $PYTHON ops/host-node/build-host-anchors.py" >&2
  exit 2
fi

"$PYTHON" -c "import websockets" >/dev/null 2>&1 || {
  echo "Missing Python dependency 'websockets'; run: $PYTHON -m pip install -r requirements.txt" >&2
  exit 2
}

exec "$PYTHON" "$ROOT/lweb13_bus.py" --anchors "$ROOT/anchors.bin" "$@"
