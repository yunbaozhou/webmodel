#!/bin/bash
# Start the real-website test bridge: an isolated test instance on port 18900 that does not touch the running
# service. See tests/realworld/README.md. Keep this window open; it exits after 40 minutes without requests.
cd "$(dirname "$0")/../.." || exit 1
if [ ! -x .venv/bin/python ]; then echo "還沒有安裝：請先雙擊 scripts/macos/install-and-start.command"; exit 1; fi
echo "== 真實網站測試橋啟動中；這個窗口保持打開即可"
exec .venv/bin/python tests/realworld/bridge.py
