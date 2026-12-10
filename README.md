# webmodel 3.0：給 AI Agent 用的生產級網頁操作服務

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

**本機（macOS）部署與使用的分步教程：見 [docs/本機部署與使用教程.md](docs/本機部署與使用教程.md)。**

```bash
pip install -e .  &&  playwright install chromium
export WM_DATA=./wm_data
webmodel user add admin --role admin            # 管理員 key（審批、發布）
webmodel user add my-agent --role operator      # 給 agent 用的 key
WM_ALLOWED_HOSTS=erp.mycorp.com webmodel serve  # http://127.0.0.1:8800  /admin  /docs  /mcp
```
Docker：`docker compose run --rm webmodel webmodel user add admin --role admin && docker compose up -d`

接入各類 agent：見 [AGENTS.md](AGENTS.md)。部署、配置和運維：見 [OPERATIONS.md](OPERATIONS.md)。
評估問題的逐條落實和測試對應：見 [PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md)。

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
滾動查找、表格提取；`expect`、`when`、`optional`、`retry`；意外彈窗自動關閉；單頁應用頁面變化自動重新建模。

**安全**：API key + 角色 + 租戶；請求級的域名白名單和防 SSRF；高風險操作人工審批（申請人不能自批）；
confirm 對話框默認取消；密碼自動參數化 + 加密密鑰庫 + 全鏈路脫敏；提示詞注入標記；審計；限流。

**可靠**：寫操作的自動修復需要審批，修復結果只在成功後寫回，保留舊定位器；頁面模型和工作流有版本和回滾；
登錄過期自動重新登錄；驗證碼轉人工（管理台遠程接管）；瀏覽器崩潰自動重啟；失敗時保存 Playwright trace。

**運維**：後台運行 + 並發池；需要審批或人工時暫停，之後可繼續；cron 定時；改版監控；webhook；
Prometheus 指標；JSON 日誌；數據保留策略；管理台。

## 目錄

```
webmodel/
  server.py      HTTP（REST/OpenAPI/MCP/管理台）與 stdio 入口、鑑權
  tools.py       工具註冊表：AGENT_TOOLS（給 agent）/ ADMIN_TOOLS（只給管理端）
  engine.py      會話、審批、自愈策略、密鑰、重新登錄、運行、工作流
  executor.py    單步：定位 → 打開隱藏狀態 → 關彈窗 → 修復 → 動作 → 後置條件
  analyzer.py    提取、註冊、探索（攔截寫請求）   extract.js  頁面內提取
  security.py    身份、角色、網絡防護、密鑰庫、脫敏、風險分級、注入檢測
  db.py          SQLite 存儲（版本、運行、審批、審計、定時、密鑰、站點）
  scheduler.py   cron 定時與監控         obs.py   日誌 / 指標 / webhook
  admin.html     管理台                  client.py  Python SDK
  locators.py kb.py planner.py llm.py codegen.py runner.py cli.py
demo/            演示站：shop（登錄→列表→詳情→退款彈窗）、lab（組件、驗證碼、注入）
tests/           unit/（15 項）、test_production.py（71 項）、run_all.sh
examples/        function_calling_agent.py（OpenAI 兼容）、claude_agent.py
skills/webmodel/SKILL.md   給 agent 的使用規則
```
