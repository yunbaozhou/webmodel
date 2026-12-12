# 運維手冊

## 1. 部署

支持 macOS、Linux、Windows 10 / 11。單機試用：macOS 雙擊 `scripts/macos/install-and-start.command`，Windows 雙擊 `scripts\windows\install-and-start.bat`
（見 docs/install-windows.md），Linux 桌面執行 `python -m webmodel local start`。三者讀同一個 `config.env`。
團隊共用的服務器建議用 Linux，按下面的步驟或 docs/install-server.md。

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
- 管理台：`http://host:8800/admin`，用 API key 登錄（admin 能審批和管理，operator 能看和編輯草稿，viewer 只讀）。
  管理台是打包好的靜態文件，隨 Python 包一起安裝，帶嚴格的內容安全策略，不加載任何外部資源。
  實時更新走 `GET /v1/events`（server-sent events）：反向代理不要緩衝這個路徑（見 `deploy/Caddyfile`）。

### 團隊服務器部署（推薦形態）
1. 一台只用來跑 webmodel 的 Linux 主機或容器（4 GB 內存起，見下面的容量估算），網絡上只放行到目標業務系統和必要的公網出口。
2. `docker compose build`，在 `.env` 裡設置 `WM_ALLOWED_HOSTS`、`WM_SECRET_KEY`（生成方法見 docker-compose.yml 註釋，
   **不要放在數據卷裡**）、`WM_TZ`、`WM_WEBHOOK_URL`。
3. `docker compose run --rm webmodel webmodel user add <姓名> --role admin` 給每位審批人各建一個 admin；
   每個 agent / 平台各建一個 operator。審批需要「申請人以外的 admin」，所以至少要有兩個身份。
4. `docker compose up -d`，前面放 nginx / caddy 做 TLS，只把 443 對團隊開放；`/metrics` 接 Prometheus。
5. 每天備份數據卷（見第 6 節）；升級前先備份，啟動時數據庫會自動遷移。

不用 Docker 時：`deploy/webmodel.service`（systemd，帶只讀文件系統等加固）、`deploy/webmodel.env.example`、
`deploy/Caddyfile`（TLS 反向代理）、`deploy/backup.sh`（每日備份，保留 14 份）。

注意：Docker 鏡像的構建在開發環境裡沒有條件實測，首次構建請留意 `playwright install --with-deps chromium` 這一步。

### 拓撲與容量
- **單節點設計**：瀏覽器會話保存在進程內存裡，不能跨實例共享。需要更多容量時，可以縱向擴容（`WM_MAX_SESSIONS`、內存），或者按租戶 / 業務拆成多個實例，每個實例用各自的 `WM_DATA`。前面放負載均衡時，必須按 API key 做粘性路由。
- 資源估算：每個會話約 150–300 MB 內存。8 個並發會話建議 4 GB 內存、2–4 核 CPU，Docker 需要 `shm_size: 1gb`。
- 重啟後，進行中的會話和暫停中的運行會丟失（會話以 `unknown or expired session` 報錯，agent 需要重新打開）。服務啟動時會把上次沒跑完的運行標記為 `failed`（原因寫明「服務重啟」）、把懸空的審批單標記為 `expired`，不會留下永遠「運行中」的記錄。頁面模型、工作流、運行記錄、審計日誌都在 SQLite 裡，不受影響。
- 同一個數據目錄只能有一個 HTTP 服務進程。stdio 模式的 MCP 進程可以和它共用數據目錄。

## 2. 配置（環境變量）

| 變量 | 默認 | 說明 |
|---|---|---|
| `WM_DATA` | `./wm_data` | 數據目錄：`webmodel.db`、`secret.key`、`traces/`、`shots/`、`states/`、`uploads/`、`downloads/` |
| `WM_HOST` / `WM_PORT` | 127.0.0.1 / 8800 | 監聽地址 |
| `WM_ALLOWED_HOSTS` | 空 | 列出的網站，逗號分隔，支持 `*.corp.com`，可以帶端口（`erp.corp.com:8443`、`127.0.0.1:8765`）；不帶端口表示任意端口。限制時這就是全部允許的網站；不限制時用來另外放行內網或本機地址。**啟動配置**，見下面「運行中修改允許訪問的網站」 |
| `WM_RESTRICT_HOSTS` | 有列表時為 1，否則 0 | `1`：只允許 `WM_ALLOWED_HOSTS` 列出的網站。`0`：不限制，任何公網網站都能打開（內網地址仍要列出才行）。沒設時沿用舊行為：設了列表就限制。**啟動配置** |
| `WM_BLOCK_PRIVATE` | 1 | 禁止訪問內網、回環、雲元數據地址（白名單裡明確列出的除外） |
| `WM_SUBRESOURCE_POLICY` | strict | 只在限制時有用，**啟動配置**。`strict`：頁面發出的每個請求都必須在白名單裡（內部系統）。`public`：頁面本身的跳轉和所有寫請求必須在白名單裡，圖片、腳本、樣式、iframe 等只讀資源可以來自任意公網地址（訪問依賴 CDN 的公網網站時用）；內網地址在兩種模式下都被拒絕 |
| `WM_EGRESS_PROXY` | 1 | 瀏覽器所有連接經過內置出口代理，在連接層再執行一遍網絡策略。設為 0 只在排查問題時用 |
| `WM_UPSTREAM_PROXY` | 空 | 服務器需要經公司代理上網時填，如 `http://proxy.corp:3128`（出口代理會串到它後面） |
| `WM_ALLOW_SELF` | 0 | 默認禁止會話打開 webmodel 自己的端口（管理台、API）。不要打開 |
| `WM_BLOCK_PRIVATE` | 1（本機啟動腳本設為 0） | 不限制網站時：`1` 只放開公網，內網和本機地址要列在 `WM_ALLOWED_HOSTS`；`0` 所有地址都可訪問。管理台可改 |
| `WM_AUTO_EXPLORE` | 1 | agent 第一次打開頁面時在後台探索它（見 agent-integration.md）。`0` 關閉 |
| `WM_EXPLORE_BUDGET` | 25 | 一次後台探索最多用多少秒；沒試完的下次打開頁面時繼續 |
| `WM_FAST_SETTLE_MS` | 60 | 步驟之間，頁面沒有任何動靜時只等這麼久（毫秒）；頁面在變化或有請求在途時仍等到它安靜下來。`0` 表示總是等滿 |
| `WM_APPROVAL_WAIT` | 45 | `act` / `run_workflow` 在同一次調用裡等審批結果多少秒；批准後直接繼續。`0` 表示立即返回 `needs_approval` |
| `WM_ON_STUCK` | pause | 工作流某一步失敗時：`pause` 暫停並交給 agent（`continue_run`），`fail` 直接記為失敗 |
| `WM_AGENT_WAIT` | 600 | 卡住的運行等 agent 多少秒，超過記為失敗 |
| `WM_ADMIN_APPROVES` | 1 | 管理員可以代批發給別人的審批；`0` 只有 agent 的主人能批 |
| `WM_APPROVAL_MODE` | risky | 沒有自己設過審批策略的用戶的默認值。 `off`：不審批；`risky`：刪除、支付、提交、審批、發送等需要審批；`writes`：所有提交類點擊都需要審批 |
| `WM_RISKY_WORDS` | 空 | 追加高風險關鍵詞（正則片段），如 `结算\|核销` |
| `WM_HEAL_MODE` | safe | `safe`：只讀和輸入類步驟自動修復，寫操作的修復要審批；`auto`：全部自動；`off`：不修復 |
| `WM_DIALOG_POLICY` | dismiss | 瀏覽器 confirm/alert 的默認回應；步驟可以用 `"dialog":"accept"` 覆蓋 |
| `WM_APPROVAL_TTL` | 3600 | 審批**批准之後**的有效秒數 |
| `WM_APPROVAL_BIND` | form | 審批綁定審批人看到的表單內容：批准後頁面上的輸入值被改動，審批單作廢並重新申請。`off` 關閉（不建議） |
| `WM_ALLOW_SELF_APPROVE` | 0 | 設為 1 時，允許申請人自己批准（不建議） |
| `WM_MAX_SESSIONS` / `WM_MAX_SESSIONS_PER_USER` | 8 / 3 | 並發會話上限 |
| `WM_IDLE_TIMEOUT` | 900 | 空閒會話回收秒數（暫停中的運行是 4 倍） |
| `WM_STEP_TIMEOUT_MS` | 8000 | 單步超時 |
| `WM_MAX_STEPS_PER_CALL` | 60 | 每次 act 最多步驟數 |
| `WM_MAX_ELEMENTS` | 400 | 每個頁面最多建模多少個元素 |
| `WM_VERIFY_BUDGET_S` | 6 | 每次建模最多花多少秒驗證定位器。超出的元素先只保留頁面內已驗證的 css 定位器，下次訪問補全。大頁面首次打開的耗時大致等於這個值 |
| `WM_STEP_SHOTS` | all | 逐步截圖：`all` 工作流運行和 agent 臨時會話的每一步（管理台的運行時間軸和會話歷史用）、`runs` 只給工作流運行、`off`。截圖會拍到頁面上的業務數據，按 `WM_RETENTION_DAYS` 清理；每張約幾十到一百多 KB，每步多花 0.1–0.3 秒 |
| `WM_WORKERS` | 4 | 工作流並發運行數 |
| `WM_RATE_LIMIT` | 240 | 每用戶每分鐘調用次數 |
| `WM_TRACE` | on_failure | 保存 Playwright trace：`off` / `on_failure` / `always` |
| `WM_RETENTION_DAYS` | 14 | 運行記錄、審批單、截圖、trace、下載文件（含數據集）的保留天數 |
| `WM_AUDIT_RETENTION_DAYS` | 180 | 審計日誌的保留天數（不會短於 `WM_RETENTION_DAYS`） |
| `WM_MISFIRE_GRACE` | 300 | 定時任務晚於計劃時間多少秒以內還照常執行；超過就跳過這一次並發 `schedule_failed` 通知（服務停機、機器休眠後不會在奇怪的時間補跑）。設為 -1 表示總是補跑 |
| `WM_NET_CAPTURE` / `WM_NET_CAPTURE_KB` | 1 / 512 | 每個會話保留最近 40 個接口 JSON 響應供 `network_data` 使用 / 單個響應的大小上限（KB） |
| `WM_WEBHOOK_URL` | 空 | 事件通知（飛書、釘釘、企業微信機器人，或自己的接口） |
| `WM_SECRET_KEY` | 自動生成 | 密鑰庫加密 key（Fernet）。**建議通過密鑰管理系統注入，不要和數據目錄放在一起** |
| `WM_TZ` | 系統時區 | 定時任務時區，如 `Asia/Shanghai` |
| `WM_LOG_JSON` | 1 | 結構化日誌（stderr，JSON 每行一條） |
| `WM_METRICS_PUBLIC` | 0 | 設為 1 時，`/metrics` 不需要鑑權（僅限內網） |
| `WM_HEADED` | 0 | 顯示瀏覽器窗口（調試用） |
| `WM_CHROME` / `WM_USE_BUNDLED` | | 指定瀏覽器的完整路徑 / 使用 Playwright 自帶瀏覽器。默認自動查找 Google Chrome；Windows 上找不到 Chrome 時用 Microsoft Edge |
| `WM_STDIO_KEY` | | stdio 模式使用的 API key（不設時以 operator 身份 `local-agent` 運行） |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` + `OPENAI_BASE_URL` + `WM_MODEL` | | 可選：服務端 `instruct` 規劃，以及 LLM 輔助的修復匹配 |

### 運行中修改允許訪問的網站

允許訪問哪些網站不需要改配置文件、不需要重啟：管理員在管理台「系統 → 允許訪問的網站」裡三選一、編輯列表、保存，
下一個請求和連接就按新策略執行（已經打開的會話也一樣）。也可以用接口：`POST /v1/admin/call`，
工具 `get_network_policy`、`set_network_policy {scope, hosts, subresource_policy}`、`reset_network_policy`。

| 選項 | `scope` | 能訪問什麼 |
|---|---|---|
| 不限制 | `all` | 所有地址，包括內網和本機。本機安裝的默認值 |
| 只允許公網網站 | `public` | 公網網站，加上列表裡的內網或本機地址 |
| 只允許下面列出的網站 | `listed` | 只有列表裡的網站。服務器部署的建議值 |

- 保存後的策略存在數據庫裡，**從此優先於環境變量**，重啟後仍然有效；「恢復為啟動配置」刪除它，回到上面三個環境變量的值。
- 只有 admin 能看和改；每次修改記入審計日誌（事件 `network_policy_changed`，含修改前後的值）。agent 用的 operator key 改不了。
- 策略是整個服務的（所有租戶共用一個）。
- 三個選項下，webmodel 自己的端口都不能從會話裡打開（否則 agent 可以打開管理台批准自己的操作）。
- 「不限制」連內網、回環和雲主機的元數據地址也放開。agent（以及它讀到的網頁內容裡可能夾帶的指令）可以訪問這些地址，
  也可以把頁面上的數據發到任何網站。多人共用或處理內部數據的服務器請選後兩項之一；本機試用默認不限制。
- 開了「虛擬 IP」模式的代理軟件（Clash、Surge 等）會把所有域名解析到 198.18.0.0/15，這個網段不算內網。

## 3. 安全模型

| 威脅 | 措施 |
|---|---|
| 未授權調用 | 所有 `/v1`、`/mcp` 請求都需要 Bearer key（只存 SHA-256 哈希）；分 viewer / operator / admin 三種角色；數據按租戶隔離 |
| Agent 給自己授權 | 管理工具（審批、發布、密鑰、審計、用戶、遠程接管）不出現在 agent 工具列表和 MCP 裡，並且直接調用 `/v1/admin/*` 也必須是 admin 角色（新增的管理工具默認關閉）；申請人不能批准自己的申請 |
| 繞過審批 | 風險分級不只看被點按鈕的文字：在表單裡按 Enter 按該表單提交按鈕的文字分級；彈窗裡的「確定 / OK / 是」按彈窗內容分級；審批單綁定當時的表單內容，批准後改值即作廢；按座標點擊（遠程接管）只有 admin 能用；自動關彈窗只點關閉/拒絕類按鈕 |
| 會話劫持 | 會話 id 為 128 位隨機數，並綁定創建者；其他用戶訪問時報「不存在」 |
| SSRF / 訪問內網 | 兩道防線。請求層：每個瀏覽器上下文的每個請求都檢查白名單和內網封禁。連接層：瀏覽器只能經內置出口代理出網，代理對**每一個連接**（包括重定向的下一跳、WebSocket）再檢查一遍，並且對非白名單域名直接連到剛檢查過的那個 IP，堵住 DNS 重綁定。service worker 被禁用。會話不能打開 webmodel 自己的端口 |
| 誤操作 | 高風險點擊需要人工審批（帶截圖）；confirm 對話框默認取消；探索時攔截所有非 GET 請求 |
| 自動修復點錯 | safe 模式下寫操作的修復要審批；修復結果只在成功後寫回；保留舊定位器；頁面模型有版本，可回滾 |
| 密碼洩露 | 密碼框自動識別成密鑰參數，永不落盤；密鑰庫用 Fernet 加密；返回結果、審計、運行記錄、截圖說明裡統一脫敏 |
| 提示詞注入 | 頁面文字標註為不可信；疑似注入的元素帶 ⚠ 標記並返回 `injection_warning`；agent 說明裡明確禁止執行頁面上的指令 |
| 濫用 | 每用戶限流；會話數和步驟數上限；審計日誌記錄每一步 |

已知限制：
- 風險分級是基於文字的啟發式判斷：只有圖標、沒有任何文字或無障礙名稱的危險按鈕識別不出來。對這類系統請用
  `WM_APPROVAL_MODE=writes`，或用 `WM_RISKY_WORDS` 補充關鍵詞，並依靠發布流程審核工作流。
- `public` 子資源策略下，被允許的頁面可以從任意公網地址加載只讀資源，這和普通瀏覽器訪問該網站時一樣；頁面跳轉和寫請求仍受白名單限制。
- HTTPS 連接在出口代理裡只能看到域名和端口（看不到路徑），所以白名單的粒度是「域名 + 端口」。
- 白名單裡明確列出的域名視為可信，不做內網地址檢查（這是允許訪問內部系統的方式）。
- 要完全隔離，仍建議把服務部署在只能訪問目標系統的網段裡。
- 訪問第三方公網網站時，請遵守對方的服務條款和訪問頻率限制；遇到驗證碼或人機驗證只會轉人工，不會嘗試繞過。
- 有反爬網關的網站（實測：攜程、Trip.com）會直接拒絕自動化瀏覽器。系統會如實報告 `access_refused`，不做瀏覽器偽裝。
  這類網站的數據請走官方接口。

## 4. 日常操作

| 場景 | 操作 |
|---|---|
| 審批 | 管理台「審批」（截圖 + 將要提交的表單內容），或 `webmodel approve <id>`；收到 webhook `approval_requested` 後處理 |
| 驗證碼 / 雙因素認證 | 收到 `needs_human` 通知 → 管理台「會話」→ 點開會話，點擊畫面操作頁面、輸入驗證碼 →「處理完成，交回 agent」→ 在「運行」裡點「繼續運行」 |
| 發布工作流 | 管理台「工作流」→ 查看步驟和導出腳本 → 發布。發布後才能定時運行 |
| 回滾 | 工作流：「版本與對比」→ 舊版本「發布這個版本」。頁面模型：點開頁面 →「版本」→「回滾到這個版本」 |
| 登錄過期 | 先錄一個登錄工作流並發布，再在「密鑰與站點」為域名配置自動重新登錄（密碼用 `{{secret:名稱}}`） |
| 頁面改版 | 給關鍵頁面建 `monitor` 定時任務；收到 `page_changed` 後查看「頁面模型」→「改版記錄」，必要時在頁面詳情裡點「重新分析」 |
| 排查失敗 | 「運行」→ 點開運行，看時間軸上出錯那一步的截圖和定位方式；需要時下載 Trace，用 `npx playwright show-trace x.zip` 逐步回放 |
| 輪換 key | `webmodel user rotate <user_id>`，或管理工具 `rotate_user_key`；停用：`webmodel user disable <user_id>` |
| 取消運行 | 管理台「運行」→ 點開運行 →「取消運行」，或 `cancel_run(run_id)`：正在執行的運行會被真正中斷並關閉瀏覽器會話（發起人或 admin） |
| 取數 | agent 調用 `extract_data` / `network_data`；數據集在 `wm_data/downloads/<租戶>/datasets/`，也可經 `GET /v1/files/downloads/datasets/<名稱>.csv` 下載 |
| 新版工作流上線 | agent 保存只產生草稿，已發布版本繼續生效；管理台「工作流」會顯示「草稿 vN 待發布」，核對後點「發布 vN」 |

## 5. 監控與告警

- `GET /health`：瀏覽器狀態、會話數、暫停中和執行中的運行數、出口代理是否啟用、版本（不需要鑑權，給負載均衡和容器健康檢查用）
- `GET /metrics`（admin，Prometheus 格式）：`webmodel_steps_total{status,action}`、`webmodel_runs_total{status}`、`webmodel_heals_total`、`webmodel_approvals_requested_total`、`webmodel_requests_blocked_total`、`webmodel_browser_restarts_total`、`webmodel_rate_limited_total`、`webmodel_act_seconds`、`webmodel_run_seconds`、`webmodel_sessions_open`
- 建議告警：運行失敗率 > 10%；`browser_restarts` 增加；審批積壓超過 30 分鐘；`requests_blocked` 突增（可能是被誘導訪問外部站點）
- Webhook 事件：`approval_requested`、`needs_human`、`run_failed`、`page_changed`、`schedule_failed`

## 6. 備份與升級

- 備份：`webmodel backup /path/to/backups` 生成一個 `webmodel-backup-時間.tar.gz`（數據庫的在線一致性快照 + `states/`、`uploads/`、`page_shots/`），服務不用停。
  備份**不包含**密鑰庫的 key（`secret.key` / `WM_SECRET_KEY`）：請另行保管，丟失後密鑰庫無法解密；兩者放在一起等於把密碼和鑰匙一起交出去。
- 恢復：停服務 → 把備份解壓到空的 `WM_DATA` → 放回 key → 啟動。
- 升級：停服務 → 備份 → 更新代碼或鏡像 → 啟動。數據庫在啟動時自動遷移（只向前，`PRAGMA user_version` 記錄層級）；3.0 的數據庫可以直接被 3.1 打開，已發布的工作流保持已發布。降級前請用備份恢復。
- 清理：自動按 `WM_RETENTION_DAYS` 清理；手動清理用 `webmodel purge` 或管理工具 `purge_old_data`。

## 7. 測試

```bash
python tests/run_all.py  # 單元（38 項）+ 生產集成（136 項）+ 管理台瀏覽器測試（31 項）+ 本機安裝（13 項），自動起演示站和服務
```
改了 `console/` 下的源碼後：`cd console && npm ci && npm run build`（輸出到 `webmodel/console/`），再跑測試。
界面文字以繁體中文為鍵：英文在 `console/src/en.json`，簡體由 `python console/scripts/i18n.py` 生成。
測試使用獨立端口（18800 / 18765 / 18766 / 18801，可用 `PORT`、`DEMO_PORT`、`AUX_PORT`、`LOCAL_PORT` 覆蓋）和臨時數據目錄，
不會碰正在運行的服務和它的數據。三個系統都能跑（`bash tests/run_all.sh` 是同一個入口的包裝）；macOS 上可以雙擊
`scripts/macos/run-tests.command`，Windows 上雙擊 `scripts\windows\run-tests.bat`。推送到 GitHub 後 CI 會在 Linux、Windows、macOS 上各跑一遍。
