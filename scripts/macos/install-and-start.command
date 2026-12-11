#!/bin/bash
# webmodel on macOS: install (first run) and start. Safe to run again: finished steps are skipped.
# Double-click this file. Manual: docs/install-macos.md
cd "$(dirname "$0")/../.." || exit 1
echo "== webmodel 安裝 / 啟動，目錄：$(pwd)"

# uv prepares a Python 3.12 that belongs to this folder only (no administrator rights needed)
find_uv() { UV="$(command -v uv || true)"; [ -n "$UV" ] || { [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"; }; [ -n "$UV" ]; }
need_uv() {
  find_uv && return 0
  echo "== 安裝 uv（Python 環境管理工具）"
  curl -LsSf https://astral.sh/uv/install.sh | sh || return 1
  find_uv
}

# 1. Python 環境
if [ ! -x .venv/bin/python ]; then
  need_uv || { echo "uv 安裝失敗，請看上面的報錯"; exit 1; }
  echo "== 創建 Python 3.12 環境（.venv）"
  "$UV" venv --python 3.12 --seed .venv || exit 1
fi

# 2. 依賴（已經裝好時很快）。用 uv 建的舊環境裡可能沒有 pip，那就讓 uv 來裝
echo "== 安裝依賴"
if .venv/bin/python -m pip --version >/dev/null 2>&1; then
  .venv/bin/python -m pip install -q --disable-pip-version-check -e ".[test]" || exit 1
else
  need_uv || { echo "uv 安裝失敗，請看上面的報錯"; exit 1; }
  "$UV" pip install --python .venv/bin/python -q -e ".[test]" || exit 1
fi

# 3. 檢查瀏覽器、首次創建用戶和 keys.txt、啟動服務、打開管理台（和 Windows、Linux 用同一段程序）
exec .venv/bin/python -m webmodel local start "$@"
