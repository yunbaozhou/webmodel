#!/usr/bin/env bash
# Full test run: unit tests + production integration tests against a fresh, isolated server.
# It uses its own ports and its own temporary data directory, so a webmodel service that is already running on this
# machine (8800 / 8765) and its data are never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${PY:-}" ]; then
  if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
fi
PORT=${PORT:-18800}; DEMO_PORT=${DEMO_PORT:-18765}; AUX_PORT=${AUX_PORT:-18766}
export WM_DATA="$(mktemp -d "${TMPDIR:-/tmp}/wm_test_XXXXXX")"   # never an existing data directory
LOG_DIR="$WM_DATA/logs"; mkdir -p "$LOG_DIR"
for p in "$PORT" "$DEMO_PORT" "$AUX_PORT"; do
  if "$PY" -c "import socket,sys; s=socket.socket(); sys.exit(0 if s.connect_ex(('127.0.0.1',$p))==0 else 1)"; then
    echo "port $p is in use; set PORT / DEMO_PORT / AUX_PORT to free ports and run again" >&2; exit 2
  fi
done
"$PY" -m http.server "$DEMO_PORT" --bind 127.0.0.1 -d demo >"$LOG_DIR/demo.log" 2>&1 &
DEMO_PID=$!
SERVER_PID=""
cleanup() { kill $DEMO_PID $SERVER_PID 2>/dev/null || true; }
trap cleanup EXIT
key() { "$PY" -m webmodel user add "$1" --role "$2" | tail -1 | awk '{print $NF}'; }
ADMIN_KEY=$(key boss admin); OP_KEY=$(key agent1 operator); VIEW_KEY=$(key auditor viewer)
export ADMIN_KEY OP_KEY VIEW_KEY
WM_ALLOWED_HOSTS="127.0.0.1:$DEMO_PORT,127.0.0.1:$AUX_PORT" WM_LOG_JSON=1 \
  "$PY" -m webmodel serve --port "$PORT" >"$LOG_DIR/server.log" 2>&1 &
SERVER_PID=$!
for i in $(seq 1 60); do curl -sf "127.0.0.1:$PORT/health" >/dev/null && break; sleep 0.5; done
curl -sf "127.0.0.1:$PORT/health" >/dev/null || { echo "server did not start; see $LOG_DIR/server.log" >&2; tail -20 "$LOG_DIR/server.log" >&2; exit 1; }
echo "== unit tests"; "$PY" -m pytest -q tests/unit
echo "== production integration (server :$PORT, demo :$DEMO_PORT, logs $LOG_DIR)"
WM_URL="http://127.0.0.1:$PORT" DEMO="http://127.0.0.1:$DEMO_PORT" AUX_PORT="$AUX_PORT" PYTHON="$PY" "$PY" tests/test_production.py
echo "== admin console in a real browser"
WM_URL="http://127.0.0.1:$PORT" DEMO="http://127.0.0.1:$DEMO_PORT" "$PY" tests/test_console.py
