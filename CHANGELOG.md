# 變更記錄

## 3.2.0（2026-12-10）

新管理台 + 真實網站測試後的修復。數據庫無需遷移。

**新管理台**（`/admin`；舊版保留在 `/admin/classic`）
- 深色極簡風格，可切換淺色；繁體 / 簡體 / 英文；窄屏可用。
- 總覽（待辦、14 天運行圖、失敗的運行、接下來的定時任務）、審批（截圖 + 將要提交的表單內容）、
  運行時間軸（每一步的截圖、耗時、定位方式、修復記錄、發出的寫請求，可回放）、會話實時畫面與接管、
  工作流編輯器與版本對比、頁面模型（截圖上疊加元素框）、數據集預覽、定時任務、密鑰與站點、審計搜索、用戶、系統配置。
- 實時更新：`GET /v1/events`（server-sent events），新的審批、運行狀態變化不用刷新。
- 源碼在 `console/`（React + TypeScript + Vite），構建產物在 `webmodel/console/`，服務器上不需要 Node。

**引擎**
- 運行的每一步保存截圖和耗時（`WM_STEP_SHOTS`）；暫停後繼續的運行保留完整步驟記錄。
- 網站拒絕訪問（反爬網關、HTTP 4xx/5xx）時明確報告，不再返回一個「正常」的空頁面。
- 大頁面提速：定位器驗證有時間預算（`WM_VERIFY_BUDGET_S`），已知元素不重複驗證。
- 沒有標籤的控件按鄰近文字 / 表單項標籤 / 佔位文字命名；`<label>` 不再被當成可點擊元素；
  `target` 匹配優先選角色適合動作的元素。
- Element Plus 2 / Ant Design 新版下拉框；純文字的彈窗關閉控件；被遮擋的目標 1.5 秒內發現。
- 會話關閉時，它名下還沒用掉的審批單自動過期。
- 新管理工具：`overview`、`system_info`、`search_runs`、`search_approvals`、`search_audit`、`get_page`、
  `update_workflow`（編輯器用；元素身份只從原版本或頁面庫繼承，不接受調用方提供）。

**部署**
- `webmodel backup [目錄]`：在線一致性備份（不含密鑰庫的 key）。
- `deploy/`：systemd 單元、環境變量示例、Caddy 反向代理、每日備份腳本。`.github/workflows/ci.yml`。

**真實網站測試**：`真實網站測試.command` + `tests/realworld/`，記錄見 `tests/realworld/REPORT.md`。
攜程和 Trip.com 的反爬網關直接拒絕了自動化瀏覽器（HTTP 432），沒有繞過。

**測試**：單元 28 項、集成 112 項、管理台瀏覽器測試 26 項。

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
