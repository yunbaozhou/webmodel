#!/bin/bash
# 啟動真實網站測試橋（隔離的測試實例，端口 18900，不影響正式服務）。說明見 tests/realworld/README.md
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then echo "請先雙擊「安裝並啟動.command」完成安裝"; exit 1; fi
echo "== 真實網站測試橋啟動中；這個窗口保持打開即可，40 分鐘沒有請求會自動退出"
.venv/bin/python tests/realworld/bridge.py
