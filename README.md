# webmodel：給 AI Agent 用的生產級網頁操作服務

把網頁變成**結構化模型**（元素 id、角色、名稱、選項、所在行、隱藏的彈窗和下拉），
Agent 讀模型、批量下步驟，系統用 Playwright **確定性執行**：不靠截圖，也不用每一步問模型。
做成一次就存成**帶參數、有版本、可審批發布**的工作流，以後無人值守重放。

```
 Claude Code / Cursor ─► MCP (stdio, /mcp) ─┐
 Dify / Coze / GPTs ───► REST + OpenAPI ────┤      ┌─────────────────────── webmodel ───────────────────────┐
 自研 agent ───────────► OpenAI/Claude 工具 ─┼─認證─►│ 工具註冊表 ─ 引擎 ─ 瀏覽器（每個 agent 獨立會話）          │
 人（審批/接管）────────► /admin 管理台 ──────┘      │  ├ 網絡防護：域名白名單 + 內網/元數據封禁（每個請求）      │
                                                   │  ├ 風險分級 → 人工審批（截圖）· 對話框默認取消           │
                                                   │  ├ 後置條件 · 自愈策略 · 彈窗處理 · 驗證碼轉人工        │
                                                   │  ├ 密鑰庫 · 脫敏 · 審計 · 限流 · 多租戶                │
                                                   │  └ 工作流（草稿/發布/版本）· 後台運行 · 定時 · 改版監控   │
                                                   │ SQLite：頁面模型（版本）· 工作流 · 運行 · 審批 · 審計    │
                                                   └──────────────────────────────────────────────────────┘
```

## 快速開始

**手冊**
- macOS 本機安裝與使用：[docs/install-macos.md](docs/install-macos.md)
- Windows 安裝：[docs/install-windows.md](docs/install-windows.md)
- 團隊服務器安裝（Linux）：[docs/install-server.md](docs/install-server.md)
- 管理台（網頁後台）怎麼用：[docs/admin-console.md](docs/admin-console.md)

**支持的系統**

| 系統 | 怎麼裝 | 驗證情況 |
| --- | --- | --- |
| macOS | 雙擊 `scripts/macos/install-and-start.command` | 全部測試在真機上通過；安裝腳本在 CI 的 macOS 機器上實際執行；做過真實網站測試 |
| Linux | Docker 或 systemd（服務器）；桌面上用 `python -m webmodel local start` | 全部測試通過；Docker / systemd 的安裝步驟還沒在真實服務器上跑過 |
| Windows 10 / 11 | 雙擊 `scripts\windows\install-and-start.bat` | GitHub Actions 的 Windows 機器（Windows Server 2025）上全部測試通過，安裝腳本也實際執行通過；還沒有人在個人的 Windows 10 / 11 電腦上手動裝過 |

```bash
pip install -e .  &&  playwright install chromium
export WM_DATA=./wm_data
webmodel user add admin --role admin            # 管理員 key（審批、發布）
webmodel user add my-agent --role operator      # 給 agent 用的 key
WM_ALLOWED_HOSTS=erp.mycorp.com webmodel serve  # http://127.0.0.1:8800  /admin  /docs  /mcp
python tests/run_all.py                         # 全量測試（三個系統通用）：38 項單元 + 136 項集成 + 31 項管理台 + 13 項本機安裝
```
Docker：`docker compose run --rm webmodel webmodel user add admin --role admin && docker compose up -d`

接入各類 agent：見 [docs/agent-integration.md](docs/agent-integration.md)。部署、配置和運維：見 [docs/operations.md](docs/operations.md)。
評估問題的逐條落實和測試對應：見 [docs/production-checklist.md](docs/production-checklist.md)。

## Agent 的典型一輪

```
open_session(url)                         → 頁面模型：e1 textbox "账号" / e3 button "登录" / e4 link "查看" in="1002 显示器…"
act(sid, [fill e1, fill e2, click e3 expect{url_contains:"dashboard"}])     → ok，新頁面模型在 now
act(sid, [click e4]) → observe(sid, explore=true)  → HIDDEN: 退款原因 / 备注 / 提交退款
act(sid, [select 退款原因, fill 备注, click 提交退款 expect{text:"退款已提交"}])
      → status=needs_approval, approval_id=a_…（管理員在 /admin 看截圖批准）
act(sid, 剩餘步驟, approval_id=a_…)        → ok
save_workflow("refund", sid, params={account, order_no, reason, note}, success={text:"退款已提交"})
      → 草稿 v1：密碼自動變成密鑰參數，訂單號變成「第幾行」參數
管理員發布 → run_workflow("refund", {order_no:"1003", pwd:"secret:shop_pw", …}, background=true)
```

## 主要能力

**建模**：原生控件、ARIA 角色、自定義 div 控件、Shadow DOM、iframe、結果區域；表格裡重複的按鈕帶行上下文；
每個元素有多個定位器，並在真實頁面驗證過；狀態探索期間攔截所有寫請求。

**執行**：一批步驟可以跨頁面；隱藏元素會先自動點開；等待 DOM 穩定；組件庫下拉、只讀日期、上傳、下載、
滾動查找、表格提取；`expect`、`when`、`optional`、`retry`；意外彈窗自動關閉（只點關閉/拒絕類按鈕，絕不代點「同意」）；
單頁應用頁面變化自動重新建模；按查詢參數路由的老系統（`main.do?method=list`）每個頁面有自己的模型。

**取數**：`extract_data` 把頁面的表格行或結果卡片（搜索結果、商品、航班列表）提取成結構化記錄，支持翻頁、滾動加載、
去重，並可存成 CSV/JSON 數據集；`network_data` 直接拿頁面自己從接口取回的 JSON。agent 拿到記錄後自行分析。
提取步驟會被錄進工作流，發布後可以定時無人值守採集。

**安全**：API key + 角色 + 租戶；可在管理台開關和編輯的網站白名單（改了立即生效）、始終生效的防 SSRF，在請求層和連接層（出口代理）兩道執行，
重定向、WebSocket 都繞不過；高風險操作人工審批（申請人不能自批，審批綁定審批人看到的表單內容，改了就要重批）；
表單裡按 Enter、彈窗裡的「確定」按所屬表單/彈窗的內容分級；管理工具默認只有 admin 能調用；
confirm 對話框默認取消；密碼自動參數化 + 加密密鑰庫 + 全鏈路脫敏；提示詞注入標記；審計；限流。

**可靠**：寫操作的自動修復需要審批，修復結果只在成功後寫回，保留舊定位器；頁面模型和工作流有版本和回滾；
登錄過期自動重新登錄；驗證碼轉人工（管理台遠程接管）；瀏覽器崩潰自動重啟；失敗時保存 Playwright trace。

**運維**：後台運行 + 並發池（可真正取消）；需要審批或人工時暫停，之後可繼續；重啟後自動結清中斷的運行；
cron 定時（錯過不補跑、同一任務不重疊）；改版監控；webhook；Prometheus 指標；JSON 日誌；
數據保留策略（審計日誌單獨保留更久）；數據庫自動遷移；在線備份（`webmodel backup`）；`deploy/` 裡有 systemd、
反向代理和備份腳本。

**管理台**（`/admin`）：總覽、審批（截圖 + 將提交的表單內容）、運行時間軸（逐步截圖、耗時、定位方式，可回放）、
會話實時畫面與接管、工作流編輯器與版本對比、頁面模型（截圖上疊加元素框）、數據集、定時、密鑰、審計搜索、用戶、系統。
深色 / 淺色，繁體 / 簡體 / 英文，實時更新。

**真實網站**：網站拒絕自動化訪問（反爬網關、HTTP 錯誤）時會明確告訴 agent，不會嘗試繞過。
在公開測試站和文檔站上的實測記錄見 [tests/realworld/REPORT.md](tests/realworld/REPORT.md)。

## 目錄

```
webmodel/                Python 包（依賴方向自上而下，沒有循環依賴）
  server.py  cli.py  mcp_server.py   入口：HTTP（REST / OpenAPI / MCP / 管理台）、命令行、stdio
  tools/                 工具註冊表，所有接口都由它生成
    agent.py  admin.py     給 agent 的工具 / 只給人和管理台的工具
    registry.py            兩張清單、誰能調什麼、JSON Schema、統一分發
  engine/                引擎：一個 Engine 對象，按職責分文件
    core.py                構造、啟停、後台維護
    sessions.py actions.py approvals.py accounts.py service_settings.py data.py pages.py workflows.py runs.py history.py admin.py
  executor.py            單步：定位 → 打開隱藏狀態 → 關彈窗 → 修復 → 動作 → 後置條件
  analyzer.py locators.py extract.js   頁面建模：提取、探索（攔截寫請求）、定位器
  planner.py llm.py codegen.py runner.py kb.py   自然語言規劃、腳本生成、離線工具
  security/              identity（身份和角色）、network（允許訪問的網站、防 SSRF）、vault（密鑰庫、脫敏）、
                         risk（風險分級）、files、ratelimit
  egress.py              出口代理：瀏覽器的每個連接都過同一套網絡策略（重定向、WebSocket 也攔得住）
  db/                    SQLite 存儲，按表分文件：users pages workflows runs approvals audit schedules ...
  scheduler.py  obs.py   cron 定時與監控；日誌 / 指標 / webhook / 事件
  local.py               本機一鍵啟動（三個系統共用，啟動腳本調用它）
  config.py  version.py  全部配置項；版本號（只寫在這一處）
  client.py              Python SDK
  console/               管理台的構建產物（已提交，部署不需要 Node；CI 校驗它和源碼一致）
console/                 管理台源碼（React + TypeScript + Vite），`npm run build` 輸出到 webmodel/console/
scripts/
  macos/                 install-and-start / stop / update / run-tests / demo（.command，雙擊運行）
  windows/               同上（.bat）
deploy/                  服務器部署：systemd 單元、環境變量示例、Caddy 配置、備份腳本
demo/                    演示站，測試和本機試用都用它
tests/                   unit/、test_production.py、test_console.py、test_local.py、check_wheel.py；run_all.py 是統一入口
  realworld/             真實網站測試橋和實測記錄
docs/                    手冊：安裝（macOS / Windows / 服務器）、管理台、運維、agent 接入、生產核對清單
examples/                OpenAI 兼容和 Claude 的 agent 示例、演示腳本
skills/webmodel/SKILL.md 給 agent 的使用規則
config.env.example       本機啟動配置的示例；首次啟動時複製為 config.env（不進 git）
Dockerfile  docker-compose.yml  pyproject.toml
AGENTS.md  CONTRIBUTING.md  SECURITY.md  CHANGELOG.md
```

## 參與開發

開發環境、測試、代碼規範和發布步驟見 [CONTRIBUTING.md](CONTRIBUTING.md)；發現安全問題請按 [SECURITY.md](SECURITY.md) 報告。
在這個倉庫裡工作的 AI 助手先讀 [AGENTS.md](AGENTS.md)。
