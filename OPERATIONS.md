# 運維手冊

## 1. 部署

### 首次部署
```bash
pip install -e .            # 或 docker compose build
playwright install chromium # Docker 鏡像已內置
export WM_DATA=/srv/webmodel
webmodel user add admin --role admin          # 打印 API key（只顯示一次）
webmodel user add dify-agent --role operator  # 每個 agent / 平台一個 operator
WM_ALLOWED_HOSTS=erp.mycorp.com,oa.mycorp.com webmodel serve --host 0.0.0.0 --port 8800
```
- 沒有任何用戶時服務**拒絕啟動**（本機開發可用 `WM_DEV=1` 跳過）。
- 對外暴露時，請在前面加 TLS 反向代理（nginx / caddy），服務本身只提供 HTTP。
- 管理台：`http://host:8800/admin`，用 admin key 登錄。

### 拓撲與容量
- **單節點設計**：瀏覽器會話保存在進程內存裡，不能跨實例共享。需要更多容量時，可以縱向擴容（`WM_MAX_SESSIONS`、內存），或者按租戶 / 業務拆成多個實例，每個實例用各自的 `WM_DATA`。前面放負載均衡時，必須按 API key 做粘性路由。
- 資源估算：每個會話約 150–300 MB 內存。8 個並發會話建議 4 GB 內存、2–4 核 CPU，Docker 需要 `shm_size: 1gb`。
- 重啟後，進行中的會話和暫停中的運行會丟失（會話以 `unknown or expired session` 報錯，agent 需要重新打開）。頁面模型、工作流、運行記錄、審計日誌都在 SQLite 裡，不受影響。

## 2. 配置（環境變量）

| 變量 | 默認 | 說明 |
|---|---|---|
| `WM_DATA` | `./wm_data` | 數據目錄：`webmodel.db`、`secret.key`、`traces/`、`shots/`、`states/`、`uploads/`、`downloads/` |
| `WM_HOST` / `WM_PORT` | 127.0.0.1 / 8800 | 監聽地址 |
| `WM_ALLOWED_HOSTS` | 空 | 允許訪問的域名，逗號分隔，支持 `*.corp.com`。**生產環境必設** |
| `WM_BLOCK_PRIVATE` | 1 | 禁止訪問內網、回環、雲元數據地址（白名單裡明確列出的除外） |
| `WM_APPROVAL_MODE` | risky | `off`：不審批；`risky`：刪除、支付、提交、審批、發送等需要審批；`writes`：所有提交類點擊都需要審批 |
| `WM_RISKY_WORDS` | 空 | 追加高風險關鍵詞（正則片段），如 `结算\|核销` |
| `WM_HEAL_MODE` | safe | `safe`：只讀和輸入類步驟自動修復，寫操作的修復要審批；`auto`：全部自動；`off`：不修復 |
| `WM_DIALOG_POLICY` | dismiss | 瀏覽器 confirm/alert 的默認回應；步驟可以用 `"dialog":"accept"` 覆蓋 |
| `WM_APPROVAL_TTL` | 3600 | 審批通過後的有效秒數 |
| `WM_ALLOW_SELF_APPROVE` | 0 | 設為 1 時，允許申請人自己批准（不建議） |
| `WM_MAX_SESSIONS` / `WM_MAX_SESSIONS_PER_USER` | 8 / 3 | 並發會話上限 |
| `WM_IDLE_TIMEOUT` | 900 | 空閒會話回收秒數（暫停中的運行是 4 倍） |
| `WM_STEP_TIMEOUT_MS` | 8000 | 單步超時 |
| `WM_MAX_STEPS_PER_CALL` | 60 | 每次 act 最多步驟數 |
| `WM_WORKERS` | 4 | 工作流並發運行數 |
| `WM_RATE_LIMIT` | 240 | 每用戶每分鐘調用次數 |
| `WM_TRACE` | on_failure | 保存 Playwright trace：`off` / `on_failure` / `always` |
| `WM_RETENTION_DAYS` | 14 | 運行記錄、審計、截圖、trace、下載文件的保留天數 |
| `WM_WEBHOOK_URL` | 空 | 事件通知（飛書、釘釘、企業微信機器人，或自己的接口） |
| `WM_SECRET_KEY` | 自動生成 | 密鑰庫加密 key（Fernet）。**建議通過密鑰管理系統注入，不要和數據目錄放在一起** |
| `WM_TZ` | 系統時區 | 定時任務時區，如 `Asia/Shanghai` |
| `WM_LOG_JSON` | 1 | 結構化日誌（stderr，JSON 每行一條） |
| `WM_METRICS_PUBLIC` | 0 | 設為 1 時，`/metrics` 不需要鑑權（僅限內網） |
| `WM_HEADED` | 0 | 顯示瀏覽器窗口（調試用） |
| `WM_CHROME` / `WM_USE_BUNDLED` | | 指定 Chrome 路徑 / 使用 Playwright 自帶瀏覽器 |
| `WM_STDIO_KEY` | | stdio 模式使用的 API key（不設時以 operator 身份 `local-agent` 運行） |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` + `OPENAI_BASE_URL` + `WM_MODEL` | | 可選：服務端 `instruct` 規劃，以及 LLM 輔助的修復匹配 |

## 3. 安全模型

| 威脅 | 措施 |
|---|---|
| 未授權調用 | 所有 `/v1`、`/mcp` 請求都需要 Bearer key（只存 SHA-256 哈希）；分 viewer / operator / admin 三種角色；數據按租戶隔離 |
| Agent 給自己授權 | 管理工具（審批、發布、密鑰、審計、用戶）不出現在 agent 工具列表和 MCP 裡；申請人不能批准自己的申請 |
| 會話劫持 | 會話 id 為 128 位隨機數，並綁定創建者；其他用戶訪問時報「不存在」 |
| SSRF / 訪問內網 | 每個瀏覽器上下文的**每一個網絡請求**都經過檢查：域名白名單 + 內網和元數據地址封禁，跳轉、點擊鏈接、子資源全部覆蓋 |
| 誤操作 | 高風險點擊需要人工審批（帶截圖）；confirm 對話框默認取消；探索時攔截所有非 GET 請求 |
| 自動修復點錯 | safe 模式下寫操作的修復要審批；修復結果只在成功後寫回；保留舊定位器；頁面模型有版本，可回滾 |
| 密碼洩露 | 密碼框自動識別成密鑰參數，永不落盤；密鑰庫用 Fernet 加密；返回結果、審計、運行記錄、截圖說明裡統一脫敏 |
| 提示詞注入 | 頁面文字標註為不可信；疑似注入的元素帶 ⚠ 標記並返回 `injection_warning`；agent 說明裡明確禁止執行頁面上的指令 |
| 濫用 | 每用戶限流；會話數和步驟數上限；審計日誌記錄每一步 |

已知限制：
- 瀏覽器 WebSocket 連接不經過請求攔截，需要在白名單域名內自行控制。
- DNS 重綁定攻擊只能部分緩解（域名解析結果緩存 60 秒）。
- 要完全隔離，請把服務部署在只能訪問目標系統的網段裡。

## 4. 日常操作

| 場景 | 操作 |
|---|---|
| 審批 | 管理台「待審批」（帶截圖），或 `webmodel approve <id>`；收到 webhook `approval_requested` 後處理 |
| 驗證碼 / 雙因素認證 | 收到 `needs_human` 通知 → 管理台「會話/接管」→ 點擊截圖操作頁面、輸入驗證碼 → 「處理完成」→ 在「運行記錄」點「繼續」 |
| 發布工作流 | 管理台「工作流」→ 查看步驟和導出腳本 → 發布。發布後才能定時運行 |
| 回滾 | 工作流：「查看」→ 選舊版本「發布此版本」。頁面模型：「頁面模型」→ 版本 → 回滾 |
| 登錄過期 | 先錄一個登錄工作流並發布，再在「密鑰/站點」為域名配置自動重新登錄（密碼用 `{{secret:名稱}}`） |
| 頁面改版 | 給關鍵頁面建 `monitor` 定時任務；收到 `page_changed` 後查看「頁面變更」，必要時重新 `analyze_page` |
| 排查失敗 | 「運行記錄」→ 詳情 → 下載 Trace，用 `npx playwright show-trace x.zip` 逐步回放 |
| 輪換 key | `webmodel user rotate <user_id>`；停用：`webmodel user disable <user_id>` |

## 5. 監控與告警

- `GET /health`：瀏覽器狀態、會話數、暫停中的運行數（不需要鑑權，給負載均衡和容器健康檢查用）
- `GET /metrics`（admin，Prometheus 格式）：`webmodel_steps_total{status,action}`、`webmodel_runs_total{status}`、`webmodel_heals_total`、`webmodel_approvals_requested_total`、`webmodel_requests_blocked_total`、`webmodel_browser_restarts_total`、`webmodel_rate_limited_total`、`webmodel_act_seconds`、`webmodel_run_seconds`、`webmodel_sessions_open`
- 建議告警：運行失敗率 > 10%；`browser_restarts` 增加；審批積壓超過 30 分鐘；`requests_blocked` 突增（可能是被誘導訪問外部站點）
- Webhook 事件：`approval_requested`、`needs_human`、`run_failed`、`page_changed`、`schedule_failed`

## 6. 備份與升級

- 備份：`sqlite3 $WM_DATA/webmodel.db ".backup backup.db"`，再加上 `states/`、`uploads/`。`WM_SECRET_KEY` 另行保管，丟失後密鑰庫無法解密。
- 升級：停服務 → 備份 → 更新代碼或鏡像 → 啟動（表結構用 `CREATE TABLE IF NOT EXISTS`，兼容舊數據）。
- 清理：自動按 `WM_RETENTION_DAYS` 清理；手動清理用 `webmodel purge` 或管理工具 `purge_old_data`。

## 7. 測試

```bash
bash tests/run_all.sh    # 單元測試 + 生產集成測試（自動起演示站和服務）
```
