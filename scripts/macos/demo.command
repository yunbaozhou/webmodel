#!/bin/bash
# Demo with the operator key from keys.txt: sign in, open an order, ask for a refund (stops at the approval).
# The service must be running (install-and-start.command).
cd "$(dirname "$0")/../.." || exit 1
if [ ! -x .venv/bin/python ]; then echo "還沒有安裝：請先雙擊 scripts/macos/install-and-start.command"; exit 1; fi
exec .venv/bin/python examples/quick_demo.py
