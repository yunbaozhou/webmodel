# 交接說明：繼續開發 webmodel（給新對話窗口）

最後更新：2026-12-11，版本 3.4.0。

## 你要接手的項目
webmodel 是一個給 AI agent 用的網頁自動化服務：給一個 URL，系統提取頁面的按鈕、輸入框、下拉框等元素，生成結構化「頁面模型」；agent 讀模型、批量下步驟，系統用 Playwright 確定性執行（不靠截圖、不逐步問模型）；做成一次可存成帶參數、有版本、需審批發布的工作流，之後無人值守重放；還能把頁面數據提取成結構化記錄給 agent 分析。人通過管理台審批、看運行、接管會話。

- 代碼位置（我的 Mac，Apple 芯片，繁體中文 macOS）：`~/Documents/webmodel`。開工前先申請訪問這個文件夾，讀 README.md、CHANGELOG.md、PRODUCTION_CHECKLIST.md、OPERATIONS.md、AGENTS.md、docs/ 下的三份手冊（本機部署與使用教程、Windows 安裝手冊、管理台使用手冊、服務器安裝手冊）、tests/realworld/REPORT.md。
- 手冊要跟著界面走：改了管理台的頁面名或按鈕文字，要同步改 docs/管理台使用手冊.md、教程第二、四、五步和 OPERATIONS.md 第 4 節（3.2 剛做完時這幾處還是舊管理台的叫法，是後補的）。手冊裡的截圖在 docs/images/，來自 `SHOTS=目錄 bash tests/run_all.sh`。
- 技術棧：Python 3.12（uv 建的 `.venv`）、Playwright（本機 Google Chrome）、FastAPI + uvicorn、MCP Python SDK、SQLite（WAL，啟動時自動遷移）、cryptography。管理台：React + TypeScript + Vite，源碼在 `console/`，構建產物在 `webmodel/console/`（已提交）。
- 測試：單元 37 項 + 集成 123 項 + 管理台瀏覽器測試 28 項 + 本機安裝 12 項（`tests/run_all.sh`，macOS 上雙擊 `運行測試.command`）。演示站在 `demo/`。
- 回答用繁體中文。

## 已經定下來的決定
1. **部署形態：給團隊在服務器上共用。** 這台 Mac 是開發和試用環境。
2. **管理台風格：Linear / Vercel 式極簡深色科技風**（已按此實現，可切換淺色）。
3. 目標是可以直接投產；要用真實的第三方網站驗證。
4. 要有「從指定網站取數據、agent 拿到數據做分析」的能力（已有 `extract_data`、`network_data`）。
5. **要能裝在 macOS、Windows、Linux 上**（3.3 加了 Windows）。新功能不能只在一個系統上能用：路徑用 `pathlib`、文件讀寫寫明 `encoding`、不直接調 `chmod`（用 `security.private_file`）、不寫只有 bash 能跑的入口。
6. 代碼要放在我 GitHub 的 `webmodel` 倉庫，按規範提交（Conventional Commits、每個版本打 `vX.Y.Z` 標籤、功能走分支和 Pull Request）。
7. **允許訪問哪些網站在管理台裡設置，不要讓我改配置文件，改完不能要求重啟**；默認不限制（3.4 做了）。同類的要求以後照此辦理：能在後台配的就不要寫死在環境變量裡。

## 代碼結構
`webmodel/`：
- `server.py`：HTTP（REST /v1、OpenAPI、MCP /mcp、管理台 /admin、事件流 /v1/events、/metrics、/health）與 stdio MCP 入口；啟動時對賬
- `tools.py`：唯一工具註冊表。AGENT_TOOLS 給 agent；ADMIN_TOOLS 給管理台，默認要求 admin（`VIEWER_OK`、`OPERATOR_OK` 是例外清單）
- `engine.py`：會話、act、風險審批（綁定表單內容）、自愈、密鑰與脫敏、自動重登、運行（可取消，逐步截圖）、工作流（含編輯器用的 `update_workflow`）、取數、總覽統計
- `executor.py`：單步執行、下拉框（含 Element Plus 2 / Ant Design）、彈窗關閉、表格和列表提取、文字匹配、網站拒絕檢測
- `analyzer.py` + `extract.js`：元素提取（含無標籤控件的命名、所在表單和彈窗）、定位器驗證（有時間預算）、狀態探索、頁面 id
- `security.py`、`egress.py`：身份角色、網絡策略、出口代理、Vault、脫敏、風險分級
- `local.py`：三個系統通用的本機啟動程序（`python -m webmodel local start|stop|status`），Windows 的 `.bat` 調用它
- `db.py`、`scheduler.py`、`obs.py`（含給管理台的事件總線）、`cli.py`（含 `backup`）、`client.py`、`codegen.py`、`locators.py`、`kb.py`、`planner.py`、`llm.py`
- `console/`：管理台構建產物；`admin.html`：舊版（/admin/classic）

`console/src/`：`App.tsx`（外殼、路由、通知）、`ui.tsx`（基礎組件）、`api.ts`、`i18n.ts`、`styles.css`（設計變量）、`pages/`（Overview、Approvals、Runs、Sessions、Workflows、Pages、Admin）。界面文字以繁體中文為鍵，英文在 `en.json`，簡體由 `scripts/i18n.py` 生成。

`deploy/`（systemd、Caddy、備份腳本）、`windows/`（Windows 的安裝、停止、測試、演示腳本，純 ASCII、CRLF 換行）、`tests/realworld/`（真實網站測試橋和報告）。測試入口是 `tests/run_all.py`（三個系統通用，`run_all.sh` 只是包裝）。

## 本機運行方式
- 啟動：在訪達選中 `安裝並啟動.command` →「檔案 → 打開」。停止用 `停止.command`，演示用 `試用演示.command`，測試用 `運行測試.command`，真實網站測試用 `真實網站測試.command`。
- 管理台 http://127.0.0.1:8800/admin ，演示站 http://127.0.0.1:8765/shop/login.html ，數據在 `wm_data/`，日誌 `server.log`。
- 本機的啟動配置在 `config.env`；允許訪問哪些網站存在數據庫裡，在管理台「系統」頁改（管理台保存過之後優先於 `config.env`）。改配置不要去改 `.command`。
- 源碼備份和每次更新包在 `backups/`（不含 key 和數據）。`backups/apply_update.py` 是把更新包原地寫回的腳本。

## 開發方式和踩過的坑（請遵守）
1. 不要讀取、打印或代填 `keys.txt`、`wm_data/secret.key`、`tests/realworld/.run/keys.env` 裡的 key；需要登錄管理台時讓我自己粘貼。
2. **有三個環境，能力不同：**
   - **Mac 本機**：服務真正運行的地方，也是唯一能訪問公網網站的地方。助手不能直接在這裡執行命令；要執行就寫成 `.command`，由我雙擊，或者助手經我批准「電腦操作」後在訪達裡雙擊它（對終端機只能看和點，不能輸入），再從文件夾裡讀結果文件。
   - **Mac 上的 Linux 虛擬機（device_bash）**：能讀寫 `~/Documents/webmodel`（掛在 `$HOME/mnt/webmodel`），沒有瀏覽器，網絡基本不通（連 pip 下載都很慢），訪問不到 Mac 的 127.0.0.1。適合改文件、打包、看日誌。
   - **雲端沙箱（Bash 工具）**：有 Python、Node 和 `/usr/bin/google-chrome`，能 `pip install` / `npm install`，可以完整跑 `tests/run_all.sh` 和構建管理台，但訪問不到公網網站和 Mac。
   - 開發流程：Mac 上打包源碼 → `device_stage_files` 取到沙箱 → 改代碼、跑全量測試 → 用清單（每個文件新舊哈希）打包改動 → `device_commit_files` 放到 `backups/` → 虛擬機裡 `python3 backups/apply_update.py backups/<包>` 原地寫回 → 在訪達裡打開 `運行測試.command` 在 Mac 上再跑一遍。
3. 從虛擬機修改現有文件要**原地寫**（Python `open(p,'r+')` 後 `truncate`），不要「寫新文件再 mv」或 `sed -i`，否則 `.command` 會丟執行權限或帶上 ACL。新建的 `.command` 記得 `chmod 755`。連接的文件夾默認不能刪除文件：管理台每次重新構建會留下舊的帶哈希的 `webmodel/console/assets/*` 文件，需要我手動清理或授權刪除。
4. 每完成一個階段跑全量測試（沙箱一遍，Mac 一遍），並同步更新 README、CHANGELOG、PRODUCTION_CHECKLIST、OPERATIONS、教程和本文件。
5. **git / GitHub**：倉庫是 `github.com/yunbaozhou/webmodel`（公開）。Pull Request #1（3.3，Windows）已合併進 `main`；之後每個功能一個分支加一個 Pull Request，CI 在三個系統上通過後由我合併。
   - 推送通過 claude.ai 連接的 GitHub（Claude 的 GitHub App 要安裝到這個倉庫上，光把倉庫設為公開只能讀不能推）。**不要用聊天裡貼的 token**（我貼過一次，助手拒絕使用並讓我撤銷）。
   - **標籤推不上去**：助手那邊的 git 代理拒絕推送 tag（403）。`v3.0.0`、`v3.1.0`、`v3.2.0` 目前只存在於本地，要在 GitHub 網頁的 Releases 裡建，或者在 Mac 上用我自己的憑證 `git push --tags`。
   - Mac 上的 `~/Documents/webmodel` 已經是 git 工作目錄（Mac 上裝了 Apple 的命令列開發者工具）。助手不能在虛擬機裡對它用 git（不能刪文件，會留下 `.lock`）；要在 Mac 上跑 git，寫成 `.command` 讓我雙擊。`backups/同步GitHub.command` 把本地分支對齊到 GitHub 上的歷史（只動 `.git`，不改文件）。
   - Windows 沒有可用的測試機：**Windows 上的驗證靠 GitHub Actions**（`.github/workflows/ci.yml` 在 windows-latest 上跑全部測試，並實際執行 `windows\install-and-start.bat`）。改了 `.bat` 或 `webmodel/local.py` 之後要看 CI 的 Windows 結果，不能只看沙箱。
6. 演示站太「乾淨」，測不出真實網站的問題。3.2 在真實網站上發現的 9 個問題都補了對應的演示頁（`demo/lab/forms.html`、`blocked.html`）和測試；以後在真實系統上發現問題也照此辦理。
7. 真實網站測試的做法：`真實網站測試.command` 起一個隔離實例和一個文件橋，助手從虛擬機往 `tests/realworld/inbox/` 放請求、從 `outbox/` 讀結果，以 operator 身份像普通 agent 一樣操作。助手不拿 admin key，不批准自己的操作。

## 真實網站測試的結論（2026-12-10，詳見 tests/realworld/REPORT.md）
- **攜程和 Trip.com 直接拒絕了自動化瀏覽器**（HTTP 432，`whaleguard` 反爬網關）。「在攜程查印尼飛美國最便宜的機票」沒有完成。這不是代碼問題，也不應該靠偽裝瀏覽器繞過；要攜程的數據請走它的開放平台 / 分銷接口。
- 在允許自動化的真實網站上通過：翻頁取數並找出最便宜的（books.toscrape.com）、機票預訂流程走到購買審批為止（blazedemo.com，沒有批准、沒有購買）、多種控件（the-internet.herokuapp.com）、大表格（維基百科）、真實組件庫下拉框（element-plus.org）。
- 約定繼續有效：只查詢和取數；預訂類流程不提交訂單、不支付、不填真實個人信息；遇到驗證碼或反爬只報告，不繞過。

## 還要做的事（按順序）
1. **在你們自己的業務系統上試點**。這是現在最大的未知數：真實網站一測就暴露了 9 個演示站測不出的問題。在管理台「系統 → 允許訪問的網站」確認目標系統能訪問（內網系統要加進列表），讓 agent 走一遍真實任務，把問題記進 PRODUCTION_CHECKLIST.md。
2. **Windows 真機試裝**：CI 的 Windows 機器上已全部通過（見 PRODUCTION_CHECKLIST「尚未驗證」裡列出的沒覆蓋到的情況）。下一步是找一台個人的 Windows 10 / 11 電腦按 docs/Windows安裝手冊.md 裝一遍。
3. **團隊服務器上線**：按 OPERATIONS.md「團隊服務器部署」實際部署一次，驗證 Docker 鏡像構建或 systemd 單元、反向代理下的事件流、備份與恢復演練、CI。
4. **登錄與權限**：OIDC 單點登錄（企業微信 / 飛書 / 釘釘），管理台用登錄態而不是粘貼 API key；細粒度權限；可配置的審批策略（按工作流、按金額、雙人審批）。
5. **管理台後續**：會話實時畫面改成視頻流（CDP screencast + WebSocket）；工作流編輯器支持新增針對元素的步驟（從頁面模型裡選元素）；告警規則；前端單元測試。
6. **工作流能力**：步驟間變量傳遞、循環、分支、子流程；組件庫適配器；DOM 失敗時的視覺模型兜底。
7. **後端擴展（有實際需要再做）**：PostgreSQL + 獨立執行節點 + 按租戶的瀏覽器池。單節點 SQLite 在 8 個並發會話的量級夠用。

## 已知限制（如實）
- 風險分級仍是基於文字的啟發式；沒有文字的圖標按鈕識別不出來（對這類系統用 `WM_APPROVAL_MODE=writes`）。
- 會話在內存裡，重啟即丟；單節點。
- 管理台用 API key 登錄，key 存在瀏覽器標籤頁的 sessionStorage 裡。
- 有反爬網關的網站用不了。
- 管理台的「運行」只記錄工作流的運行。agent 在會話裡臨時做的操作（沒存成工作流的），會話開著時能在「會話」裡看，關掉之後只留在審計日誌裡，而審計日誌只有 admin 能看：普通用戶回看不了自己做過的臨時操作。我問過這一點，還沒決定要不要做「會話歷史」。
- 幾百個元素的頁面首次建模要 7–10 秒。
- Windows 上停止服務是直接結束進程（沒有優雅關閉）；沒有做成 Windows 服務，不會開機自啟。
