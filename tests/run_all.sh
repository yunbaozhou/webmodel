#!/usr/bin/env bash
# Full test run (unit + integration). The work is done by tests/run_all.py, which also runs on Windows.
# Uses its own ports and a temporary data directory: a running webmodel service and its data are never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${PY:-}" ]; then
  if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
fi
export PY
exec "$PY" tests/run_all.py "$@"
