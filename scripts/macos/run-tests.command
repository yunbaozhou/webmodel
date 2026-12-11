#!/bin/bash
# Full test run (unit + integration, about 5 minutes). Uses its own ports and a temporary data directory:
# a running webmodel service and its data are not touched. The output is also written to test-report.log.
cd "$(dirname "$0")/../.." || exit 1
if [ ! -x .venv/bin/python ]; then echo "還沒有安裝：請先雙擊 scripts/macos/install-and-start.command"; exit 1; fi
.venv/bin/python tests/run_all.py --report test-report.log
RC=$?
echo
echo "== 測試結束，退出碼 $RC（0 表示全部通過）。完整輸出在 test-report.log"
exit $RC
