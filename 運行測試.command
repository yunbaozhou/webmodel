#!/bin/bash
# 跑全量測試（單元 + 集成）。使用獨立端口和臨時數據目錄，不影響正在運行的 webmodel 服務和它的數據。
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then echo "請先雙擊「安裝並啟動.command」完成安裝"; exit 1; fi
echo "== 開始測試，約 3 分鐘；結果同時寫入 test-report.log"
bash tests/run_all.sh 2>&1 | tee test-report.log
echo
echo "== 測試結束。上面最後幾行是結果；完整輸出在 test-report.log"
