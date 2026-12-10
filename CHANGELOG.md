# 變更記錄

## 3.1.0（2026-12-10）

安全與正確性加固 + 取數能力。數據庫啟動時自動遷移，3.0 的數據可以直接使用。逐條的問題、實現和測試對應見 PRODUCTION_CHECKLIST.md。

**行為變化（升級時請留意）**
- `/v1/admin/*` 的工具現在必須用 admin key 調用（之前 operator 能調 `remote_control`、`check_page`、`list_sites`）。
- 在表單裡按 Enter、點彈窗裡的「確定 / OK」可能需要審批（取決於表單提交按鈕和彈窗的文字）。
- 審批單綁定申請時的表單內容：批准後改了輸入值，需要重新審批。有效期從批准時間起算。
- `target` 不再做寬鬆的模糊匹配；找不到會報 `no element matches target`，請改用精確文字或元素 id。
- 保存工作流不再影響已發布版本；`run_workflow(name)` 默認運行已發布版本，`publish_workflow(name)` 發布最新版本。
- 只有運行的發起人或 admin 能 `resume_run` / `cancel_run`。
- 定時任務晚於計劃時間 5 分鐘以上不再補跑（`WM_MISFIRE_GRACE`）。
- 審計日誌默認保留 180 天（`WM_AUDIT_RETENTION_DAYS`）。
- 會話不能再打開 webmodel 自己的端口；本機白名單默認改為 `127.0.0.1:8765,localhost:8765`（在 `config.env` 裡改）。
- 自動關彈窗不再點「同意 / OK / 接受全部 / 好的」。
- 按查詢參數路由的頁面（`?method=list`）頁面 id 變了，這類頁面的模型會重新學習。

**新增**
- 出口代理（`webmodel/egress.py`）：連接層的網絡策略，覆蓋重定向和 WebSocket；`WM_UPSTREAM_PROXY`。
- `WM_SUBRESOURCE_POLICY=public`：訪問依賴 CDN 的公網網站。
- 取數工具 `extract_data`、`network_data`，步驟動作 `extract_list`；數據集 CSV / JSON 導出。
- 管理工具 `rotate_user_key`；審批單顯示將要提交的表單內容；步驟記錄裡帶上它發出的寫請求（`requests`）。
- `config.env`（本機配置）、`運行測試.command`、`.gitignore`。

**測試**：單元 26 項、集成 103 項（原為 15 + 71）。`tests/run_all.sh` 改用獨立端口和臨時數據目錄。

## 3.0.0
初始的生產版本（見 PRODUCTION_CHECKLIST.md 前半部分）。
