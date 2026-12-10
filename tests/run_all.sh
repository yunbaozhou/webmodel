#!/usr/bin/env bash
# Full test run: unit tests + production integration tests against a fresh server.
set -euo pipefail
cd "$(dirname "$0")/.."
export WM_DATA=${WM_DATA:-/tmp/wm_test_data}
PORT=${PORT:-8800}
rm -rf "$WM_DATA"
pkill -f "webmodel serve --port $PORT" 2>/dev/null || true
pkill -f "http.server 8765" 2>/dev/null || true
python3 -m http.server 8765 -d demo >/tmp/wm_demo_http.log 2>&1 &
key() { python3 -m webmodel user add "$1" --role "$2" | tail -1 | awk '{print $NF}'; }
export ADMIN_KEY=$(key boss admin) OP_KEY=$(key agent1 operator) VIEW_KEY=$(key auditor viewer)
WM_ALLOWED_HOSTS=127.0.0.1 WM_LOG_JSON=1 python3 -m webmodel serve --port $PORT >/tmp/wm_server.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
for i in $(seq 1 40); do curl -sf localhost:$PORT/health >/dev/null && break; sleep 0.5; done
echo "== unit tests"; python3 -m pytest -q tests/unit
echo "== production integration"; WM_URL=http://127.0.0.1:$PORT python3 tests/test_production.py
