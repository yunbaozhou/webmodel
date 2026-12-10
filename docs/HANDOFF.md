# 交接說明：繼續開發 webmodel（給新對話窗口）

## 你要接手的項目
webmodel 是一個給 AI agent 用的網頁自動化服務：給一個 URL，系統提取頁面的按鈕、輸入框、下拉框等元素，生成結構化「頁面模型」（元素 id、角色、名稱、選項、所在行、隱藏的彈窗與下拉）；agent 讀模型、批量下步驟，系統用 Playwright 確定性執行（不靠截圖、不逐步問模型）；做成一次可存成帶參數、有版本、需審批發布的工作流，之後無人值守重放。

- 代碼位置（我的 Mac，Apple 芯片，繁體中文 macOS）：`~/Documents/webmodel`。開工前請先申請訪問這個文件夾，讀 README.md、PRODUCTION_CHECKLIST.md、OPERATIONS.md、AGENTS.md、docs/本機部署與使用教程.md。
- 技術棧：Python 3.12（uv 建的 `.venv`）、Playwright（用本機 Google Chrome）、FastAPI + uvicorn、MCP Python SDK、SQLite（WAL）、cryptography（Fernet 密鑰庫）。管理台是單文件 `webmodel/admin.html`（原生 JS）。
- 版本：3.0。測試：單元 15 項 + 生產集成 71 項全部通過（`tests/run_all.sh`，演示站在 `demo/`）。

## 代碼結構（webmodel/ 目錄）
- `server.py`：HTTP（REST /v1、OpenAPI、MCP /mcp、管理台 /admin、/metrics、/health）與 stdio MCP 入口，Bearer key 鑑權
- `tools.py`：唯一工具註冊表。AGENT_TOOLS 給 agent（MCP/OpenAI/Anthropic/REST）；ADMIN_TOOLS 只在 /v1/admin 和管理台
- `engine.py`：會話（綁定用戶、128 位 id）、act 執行、風險審批、自愈策略、密鑰與脫敏、登錄過期自動重登、驗證碼轉人工、後台運行與恢復、工作流（草稿/發布/版本）、trace、指標
- `executor.py`：單步執行（定位→打開隱藏狀態→關彈窗→修復→動作→expect），組件庫下拉、set_value、upload/download、extract_table、scroll_until
- `analyzer.py` + `extract.js`：元素提取、定位器驗證、狀態探索（探索時攔截所有非 GET 請求）
- `security.py`：身份/角色/租戶、網絡防護（每個請求檢查白名單 + 封禁內網/元數據地址）、Vault、脫敏、風險分級、提示詞注入檢測
- `db.py`：SQLite（頁面與工作流版本、運行、審批、審計、定時、密鑰、站點）
- `scheduler.py`（cron 與監控）、`obs.py`（JSON 日誌、Prometheus、webhook）、`client.py`（SDK）、`cli.py`、`codegen.py`、`locators.py`、`kb.py`、`planner.py`、`llm.py`

## 本機運行方式（已部署並驗證）
- 啟動：在訪達選中 `安裝並啟動.command` → 選單「檔案 → 打開」（雙擊有時沒反應）。它用 uv 建 `.venv`、裝依賴、首次創建用戶（key 寫入 `keys.txt`，權限 600）、後台啟動演示站 :8765 和服務 :8800。停止用 `停止.command`，演示用 `試用演示.command`。
- 管理台 http://127.0.0.1:8800/admin ，演示站 http://127.0.0.1:8765/shop/login.html ，數據在 `wm_data/`，日誌 `server.log`。
- 啟動腳本裡 `WM_ALLOWED_HOSTS="127.0.0.1,localhost"`。

## 上一個窗口踩過的坑（請遵守）
1. 不要讀取、打印或代填 `keys.txt` 裡的 API key；需要登錄管理台時讓我自己粘貼。
2. 如果你的命令行在隔離的 Linux 虛擬機裡（Cowork 的 device_bash），它訪問不到 Mac 的 127.0.0.1，也不能在那裡跑 Mac 版的服務；服務必須在 macOS 本機運行。電腦操作對「終端機」只有點擊權限，不能輸入命令——需要在 Mac 上執行命令時，寫成 `.command` 腳本，再通過訪達打開。
3. 從虛擬機用 `sed -i` 或「寫新文件再 mv」修改 `.command` 會丟失執行權限或帶上 ACL，導致 macOS 提示「沒有取用權限」。修改現有文件請用 Python 原地讀寫（`open(p,'r+')` 後 seek/truncate），改完 `chmod 755`。連接的文件夾默認不能刪除文件。
4. 修改後務必跑測試：`tests/run_all.sh`（會自動起演示站和服務）。

## 已確認還要做的事（上一輪評估結論）
系統功能骨架已齊，但還是「工程師能用」，不是「團隊願意天天用」的產品。差距按優先級：
1. 管理台重做（差距最大）：統一設計系統（高級優雅、明暗主題、思源黑體/Inter、8pt 網格、克制配色）；總覽儀表盤；審批中心；運行時間軸（逐步截圖、耗時、定位器、修復記錄、可回放）；會話實時畫面（CDP screencast）；可視化工作流編輯器 + 版本 diff；頁面模型在截圖上疊加元素框；搜索/篩選/分頁；SSE/WebSocket 實時推送與通知中心；簡繁英多語言；響應式。建議 React + TypeScript + Vite 單頁應用，由 FastAPI 提供靜態文件。
2. 後端架構：執行 worker 獨立 + Redis（會話/隊列）、PostgreSQL 支持 + Alembic 遷移、按租戶/運行隔離的瀏覽器池、工作流變量傳遞/循環/分支/子流程、組件庫適配器插件、DOM 失敗時的視覺模型兜底。
3. 產品化：OIDC 單點登錄（企業微信/飛書/釘釘）、細粒度權限、可配置審批策略、全量逐步截圖、告警規則、launchd/systemd 服務化、一鍵升級與備份、前端 E2E 測試、CI、PyPI/Docker 發布。
4. 一直存在的最大風險：只在演示站驗證過，尚未在真實業務系統上測試；建議與管理台重做並行試點。

建議階段：①設計系統 + 總覽/審批/運行時間軸/實時接管（2–3 週）②工作流編輯器、頁面模型可視化、篩選、通知（2–3 週）③後端拆分（3–4 週）④工作流能力與插件、視覺兜底（3–4 週）⑤企業能力（2–3 週）。

## 開工前先問我的兩個決定
1. 部署形態：只在這台 Mac 上自己用，還是給團隊在服務器上共用？（決定第③⑤階段的深度）
2. 管理台風格：Linear/Vercel 式極簡深色科技風，還是 Notion/Stripe 式淺色留白文檔風？

確定後：先出管理台主要頁面的設計稿（總覽、審批、運行時間軸、工作流編輯器）給我確認，定稿後再寫代碼；每完成一個階段跑全量測試，並更新 README、PRODUCTION_CHECKLIST.md 和 docs/本機部署與使用教程.md。回答用繁體中文。
