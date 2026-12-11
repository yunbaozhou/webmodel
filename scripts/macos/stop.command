#!/bin/bash
# Stop the webmodel service and the demo site started by install-and-start.command.
cd "$(dirname "$0")/../.." || exit 1
if [ ! -x .venv/bin/python ]; then echo "還沒有安裝：請先雙擊 scripts/macos/install-and-start.command"; exit 1; fi
exec .venv/bin/python -m webmodel local stop
