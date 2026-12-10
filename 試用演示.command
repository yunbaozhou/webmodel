#!/bin/bash
# 用 operator key 跑一遍演示：登錄 → 打開訂單 → 申請退款（會停在審批）
cd "$(dirname "$0")"
set -a; source keys.txt; set +a
.venv/bin/python examples/quick_demo.py
