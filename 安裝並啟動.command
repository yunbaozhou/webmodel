#!/bin/bash
# webmodel 一鍵安裝並啟動（macOS）。可以重複運行：已安裝的部分會跳過。
set -e
cd "$(dirname "$0")"
echo "== webmodel 安裝/啟動，目錄：$(pwd)"

# 1. Python 環境（用 uv 準備 Python 3.12 虛擬環境）
if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "== 安裝 uv（Python 環境管理工具）"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
if [ ! -x .venv/bin/python ]; then
  echo "== 創建 Python 3.12 虛擬環境"
  "$UV" venv --python 3.12 .venv
fi
echo "== 安裝依賴"
"$UV" pip install --python .venv/bin/python -q -e ".[test]"
PY=.venv/bin/python

# 2. 瀏覽器：優先用已安裝的 Google Chrome，否則下載 Playwright Chromium
if [ ! -x "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]; then
  echo "== 未找到 Google Chrome，下載 Playwright Chromium（約 150MB）"
  $PY -m playwright install chromium
  export WM_USE_BUNDLED=1
fi

# 本機配置：寫在 config.env 裡（允許訪問的網站、時區等），改配置不需要動這個腳本
export WM_DATA="$(pwd)/wm_data" WM_ALLOWED_HOSTS="127.0.0.1:8765,localhost:8765" WM_LOG_JSON=0 WM_TZ="Asia/Jakarta"
if [ -f config.env ]; then set -a; . ./config.env; set +a; fi
echo "== 允許訪問：$WM_ALLOWED_HOSTS（子資源策略：${WM_SUBRESOURCE_POLICY:-strict}）"

# 3. 首次運行：創建用戶，key 寫進 keys.txt（只有你能讀）
if [ ! -f keys.txt ]; then
  echo "== 創建用戶"
  A=$($PY -m webmodel user add admin --role admin | tail -1 | awk '{print $NF}')
  O=$($PY -m webmodel user add my-agent --role operator | tail -1 | awk '{print $NF}')
  V=$($PY -m webmodel user add viewer --role viewer | tail -1 | awk '{print $NF}')
  printf "ADMIN_KEY=%s\nOP_KEY=%s\nVIEW_KEY=%s\n" "$A" "$O" "$V" > keys.txt
  chmod 600 keys.txt
fi

# 4. 停掉舊進程，啟動演示站（8765）和 webmodel（8800）
[ -f .demo.pid ] && kill "$(cat .demo.pid)" 2>/dev/null || true
[ -f .server.pid ] && kill "$(cat .server.pid)" 2>/dev/null || true
sleep 1
nohup $PY -m http.server 8765 -d demo > demo.log 2>&1 & echo $! > .demo.pid
nohup $PY -m webmodel serve --port 8800 > server.log 2>&1 & echo $! > .server.pid
echo "== 等待服務啟動"
for i in $(seq 1 60); do curl -sf http://127.0.0.1:8800/health >/dev/null && break; sleep 1; done
curl -s http://127.0.0.1:8800/health; echo

cat <<MSG

==================== webmodel 已啟動 ====================
 管理台   http://127.0.0.1:8800/admin
 API 文檔 http://127.0.0.1:8800/docs
 演示站   http://127.0.0.1:8765/shop/login.html
 API Key  見本目錄 keys.txt（ADMIN_KEY 登錄管理台，OP_KEY 給 agent）
 日誌     server.log    停止：雙擊「停止.command」
==========================================================
MSG
open "http://127.0.0.1:8800/admin"
