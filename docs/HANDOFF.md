# 交接說明：繼續開發 webmodel（給新對話窗口）

最後更新：2026-12-10，版本 3.1.0。

## 你要接手的項目
webmodel 是一個給 AI agent 用的網頁自動化服務：給一個 URL，系統提取頁面的按鈕、輸入框、下拉框等元素，生成結構化「頁面模型」；agent 讀模型、批量下步驟，系統用 Playwright 確定性執行（不靠截圖、不逐步問模型）；做成一次可存成帶參數、有版本、需審批發布的工作流，之後無人值守重放。3.1 起還能把頁面數據提取成結構化記錄給 agent 分析。

- 代碼位置（我的 Mac，Apple 芯片，繁體中文 macOS）：`~/Documents/webmodel`。開工前先申請訪問這個文件夾，讀 README.md、CHANGELOG.md、PRODUCTION_CHECKLIST.md、OPERATIONS.md、AGENTS.md、docs/本機部署與使用教程.md。
- 技術棧：Python 3.12（uv 建的 `.venv`）、Playwright（本機 Google Chrome）、FastAPI + uvicorn、MCP Python SDK、SQLite（WAL，啟動時自動遷移）、cryptography。管理台是單文件 `webmodel/admin.html`（原生 JS，待重做）。
- 測試：單元 26 項 + 集成 103 項（`tests/run_all.sh`，macOS 上雙擊 `運行測試.command`）。演示站在 `demo/`。
- 回答用繁體中文。

## 已經定下來的決定
1. **部署形態：給團隊在服務器上共用。** 這台 Mac 是開發和試用環境。
2. **管理台風格：Linear / Vercel 式極簡深色科技風。**
3. 目標是可以直接投產；要用真實的第三方網站驗證（例子：預訂流程；在攜程查印尼飛美國最便宜的機票）。
4. 要有「從指定網站取數據、agent 拿到數據做分析」的能力（3.1 已做第一版）。

## 代碼結構（webmodel/ 目錄）
- `server.py`：HTTP（REST /v1、OpenAPI、MCP /mcp、管理台 /admin、/metrics、/health）與 stdio MCP 入口，Bearer key 鑑權；啟動時對賬（結清上次沒跑完的運行）
- `tools.py`：唯一工具註冊表。AGENT_TOOLS 給 agent；ADMIN_TOOLS 只在 /v1/admin 和管理台，默認要求 admin 角色
- `engine.py`：會話、act 執行、風險審批（綁定表單內容）、自愈策略、密鑰與脫敏、自動重登、驗證碼轉人工、後台運行（可取消）、工作流、取數（`extract_data`、`network_data`）、trace、指標
- `executor.py`：單步執行、組件庫下拉、上傳下載、表格和列表提取、`target` 文字匹配、表單狀態摘要
- `analyzer.py` + `extract.js`：元素提取（含所在表單的提交按鈕、所在彈窗的文字）、定位器驗證、狀態探索、頁面 id
- `security.py`：身份/角色/租戶、網絡策略（白名單可帶端口、子資源策略、禁止訪問自身）、Vault、脫敏、風險分級、注入檢測
- `egress.py`：出口代理。瀏覽器的每個連接都在這裡再過一遍網絡策略（請求攔截看不到重定向的下一跳，實測過）
- `db.py`：SQLite；工作流有「已發布版本」指針；`_migrate()` 做向前遷移
- `scheduler.py`（cron、錯過不補跑、不重疊）、`obs.py`、`client.py`、`cli.py`、`codegen.py`、`locators.py`、`kb.py`、`planner.py`、`llm.py`

## 本機運行方式
- 啟動：在訪達選中 `安裝並啟動.command` →「檔案 → 打開」。停止用 `停止.command`，演示用 `試用演示.command`，測試用 `運行測試.command`。
- 管理台 http://127.0.0.1:8800/admin ，演示站 http://127.0.0.1:8765/shop/login.html ，數據在 `wm_data/`，日誌 `server.log`。
- 本機配置在 `config.env`（白名單、子資源策略、時區），啟動腳本會讀它。改配置不要去改 `.command`。
- 3.0 的源碼備份在 `backups/webmodel-3.0-src-20261210.tar.gz`（不含 key 和數據）。

## 開發方式和踩過的坑（請遵守）
1. 不要讀取、打印或代填 `keys.txt` 裡的 API key，也不要讀 `wm_data/secret.key`；需要登錄管理台時讓我自己粘貼。
2. **有三個環境，能力不同：**
   - **Mac 本機**：服務真正運行的地方，也是唯一能訪問公網第三方網站的地方。助手不能直接在這裡執行命令；要執行就寫成 `.command`，由我雙擊，或者助手經我批准「電腦操作」後在訪達裡雙擊它（對終端機只能看和點，不能輸入），再從文件夾裡讀結果文件。
   - **Mac 上的 Linux 虛擬機（device_bash）**：能讀寫 `~/Documents/webmodel`（掛在 `$HOME/mnt/webmodel`），但沒有瀏覽器，網絡只通 PyPI，訪問不到 Mac 的 127.0.0.1。適合改文件、打包、看日誌。
   - **雲端沙箱（Bash 工具）**：有 Python 和 `/usr/bin/google-chrome`，能 `pip install`，可以完整跑 `tests/run_all.sh`（對本機演示站），但訪問不到公網網站和 Mac。3.1 就是在這裡開發和回歸的：把源碼打包 → `device_stage_files` 取到沙箱 → 改代碼、跑全量測試 → 把改動打包 → `device_commit_files` 放回 `backups/` → 在虛擬機裡用 Python 原地寫回。
3. 從虛擬機修改現有文件要**原地寫**（Python `open(p,'r+')` 後 `truncate`），不要「寫新文件再 mv」或 `sed -i`，否則 `.command` 會丟執行權限或帶上 ACL，macOS 提示「沒有取用權限」。新建的 `.command` 記得 `chmod 755`。連接的文件夾默認不能刪除文件。
4. 每完成一個階段跑全量測試（沙箱裡跑一遍，再請我在 Mac 上雙擊 `運行測試.command` 確認），並同步更新 README、CHANGELOG、PRODUCTION_CHECKLIST、OPERATIONS、教程和本文件。
5. 項目還沒有 git。`.gitignore` 已備好；在虛擬機裡用 git 會因為不能刪文件而留下 `.lock`，建議我在 Mac 終端裡執行 `git init && git add -A && git commit -m "webmodel 3.1"`。
6. 寫測試時注意：頁面結構不要憑記憶假設。新功能都在 `demo/lab/` 下加了對應的演示頁（risk、consent、route、flights）。

## 3.1 做了什麼（2026-12-10）
代碼審查發現審批可以被繞過、重定向能穿透白名單等問題，全部修復並補了負向測試；新增取數能力。逐條見 PRODUCTION_CHECKLIST.md「3.1 加固」和 CHANGELOG.md。

**3.1 在雲端沙箱（Linux + Chrome 158 + Python 3.13）和這台 Mac（Google Chrome + Python 3.12）上各通過 26 + 103 項。還沒有在任何真實網站上驗證過。**

## 真實網站測試（下一步，需要在 Mac 上做）
開發環境訪問不了公網，所以這一步必須由 Mac 上的服務去訪問。兩種做法：

- **讓 agent 直接用（推薦）**：在 Claude 桌面應用裡把 webmodel 加成本機 MCP 服務（配置見 AGENTS.md 第 1 節，`WM_STDIO_KEY` 填 operator key，由我自己填），助手就能通過 MCP 調用 `open_session`、`act`、`extract_data`，邊看頁面模型邊操作，並把結果寫成報告。
- **腳本方式**：寫一個 `.command` 跑固定流程，結果寫進文件再讀回來。真實網站的結構要先看到才能寫，所以不如上一種可靠。

訪問攜程前要在 `config.env` 裡把 `*.ctrip.com,*.trip.com` 加進白名單並設 `WM_SUBRESOURCE_POLICY=public`。約定：
- 只做查詢和取數；預訂流程最多走到填寫乘客信息之前，**不提交訂單、不支付、不填真實個人信息**。
- 遇到驗證碼或人機驗證只轉人工（管理台接管），不嘗試繞過；控制訪問頻率，遵守網站條款。
- 測完把發現的問題記進 PRODUCTION_CHECKLIST.md。預期會暴露的地方：反爬驗證、虛擬滾動列表、日期選擇控件、城市聯想輸入框。

## 還要做的事（按順序）
1. **重啟服務加載 3.1**：雙擊 `安裝並啟動.command`（Mac 上的全量測試 2026-12-10 已通過；正在運行的服務如果是改動前啟動的，仍是 3.0 的代碼）。
2. **真實網站測試**（見上）並修掉暴露的問題。
3. **管理台重做**（差距最大）。先出四個主要頁面的設計稿給我確認（總覽、審批、運行時間軸、工作流編輯器），定稿後再寫代碼。風格：Linear / Vercel 式極簡深色。建議 React + TypeScript + Vite，構建產物提交進倉庫，由 FastAPI 提供靜態文件（服務器上不需要 Node）。後端要配合新增：事件推送（SSE）、逐步截圖、列表的篩選和分頁接口、頁面模型元素框座標。
4. **團隊服務器化**：OIDC 單點登錄（企業微信 / 飛書 / 釘釘）、細粒度權限與可配置審批策略、Docker 鏡像實際構建驗證、systemd 單元、一鍵備份與升級、CI、前端 E2E 測試。
5. **後端擴展（有實際需要再做）**：PostgreSQL + 獨立執行 worker + 按租戶的瀏覽器池。單節點 SQLite 在 8 個並發會話的量級夠用，不要為了架構而拆。
6. **工作流能力**：步驟間變量傳遞、循環、分支、子流程；組件庫適配器；DOM 失敗時的視覺模型兜底。

## 已知限制（如實）
- 風險分級仍是基於文字的啟發式；沒有文字的圖標按鈕識別不出來（對這類系統用 `WM_APPROVAL_MODE=writes`）。
- 會話在內存裡，重啟即丟；單節點。
- 管理台是舊版，只做了必要適配。
