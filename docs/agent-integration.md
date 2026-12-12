# 接入指南：讓任何 Agent 使用 webmodel

先創建用戶並啟動服務（一個進程同時提供 REST、OpenAPI、MCP、管理台）：

```bash
webmodel user add admin --role admin          # 審批人 / 發布人
webmodel user add cursor-agent --role operator # 每個 agent 或平台一個 operator key
WM_ALLOWED_HOSTS=erp.mycorp.com webmodel serve --host 0.0.0.0 --port 8800
```
下文的「你的密鑰」都指 **operator key**。不要把 admin key 給 agent：admin 工具不會出現在 agent 的工具列表裡，
而且申請人不能批准自己的操作。

| Agent 類型 | 接入方式 |
|---|---|
| Claude Desktop / Claude Code / Cursor / Windsurf / Cline 等 MCP 客戶端 | MCP（stdio 或 HTTP `/mcp`） |
| Dify、Coze（扣子）、FastGPT、GPTs Actions、n8n、Postman | 導入 OpenAPI：`http://host:8800/openapi.json` |
| 自己寫的 Agent（OpenAI / DeepSeek / 通義 / Kimi / GLM 等 function calling） | `GET /v1/tools/openai` 拿工具定義，`POST /v1/call` 執行 |
| 自己寫的 Agent（Claude tool use） | `GET /v1/tools/anthropic` + `POST /v1/call` |
| LangChain / LlamaIndex / AutoGen / CrewAI | 通過它們的 MCP 適配器接 `/mcp`，或用 OpenAPI 工具 |
| Python 腳本 / 後端服務 | `webmodel.client.WebModel` SDK |

## 1. MCP 客戶端

**Claude Code**（本機）：
```bash
WM_STDIO_KEY=你的密鑰 claude mcp add webmodel -- webmodel serve --stdio
# 或連遠程服務
claude mcp add --transport http webmodel http://host:8800/mcp --header "Authorization: Bearer 你的密鑰"
```

**Claude Desktop / Cursor**（`claude_desktop_config.json` / `.cursor/mcp.json`）：
```json
{
  "mcpServers": {
    "webmodel": {
      "command": "python",
      "args": ["-m", "webmodel", "serve", "--stdio"],
      "cwd": "/path/to/webmodel",
      "env": { "WM_DATA": "/path/to/wm_data", "WM_STDIO_KEY": "你的 operator key", "WM_ALLOWED_HOSTS": "erp.mycorp.com" }
    }
  }
}
```
遠程 HTTP 方式：`{"url": "http://host:8800/mcp", "headers": {"Authorization": "Bearer 你的密鑰"}}`

MCP 連接時，服務會把使用說明（`instructions`）一起發給模型，模型知道該先 open_session、批量 act、最後 save_workflow。

## 2. Dify / Coze / GPTs（OpenAPI）

- 自定義工具 → 從 URL 導入 `http://host:8800/openapi.json`
- 鑑權：API Key，Header `Authorization`，值 `Bearer 你的密鑰`
- 每個工具一個接口 `POST /v1/{tool}`，請求體就是參數，返回 `{"result": ...}`
- 在 Agent 的提示詞裡貼上 `skills/webmodel/SKILL.md` 的「使用規則」部分

## 3. 任意 function-calling 模型

```python
from webmodel.client import WebModel
wm = WebModel("http://host:8800", token="你的密鑰")
tools = wm.openai_tools()            # 直接傳給 chat.completions 的 tools
...
result = wm.call(tool_call.function.name, json.loads(tool_call.function.arguments))
```
完整可運行的循環見 `examples/function_calling_agent.py`（OpenAI 兼容）和 `examples/claude_agent.py`。

## 4. 工具一覽

**給 agent 的工具**（MCP、OpenAI/Anthropic 工具定義、`/v1/{tool}`、`/v1/call`）：

| 工具 | 用途 |
|---|---|
| `open_session(url, login_state?)` | 開瀏覽器會話，返回頁面模型 |
| `act(session_id, steps, approval_id?)` | 批量執行步驟，返回 `status`：ok / failed / needs_approval / needs_human |
| `observe(session_id, explore?)` | 當前頁面模型；`explore` 會探索菜單、Tab、彈窗（不會改動服務器數據） |
| `extract_data(session_id, kind?, pages?, next_target?, scrolls?, save_as?)` | 取數：表格行或結果卡片 → 結構化記錄；翻頁、滾動加載、去重；可存 CSV/JSON |
| `network_data(session_id, url_contains?, index?, path?)` | 取數：頁面自己從接口拿到的 JSON（先看清單，再按 index + 路徑取數據） |
| `instruct` / `read_text` / `screenshot` / `close_session` / `list_sessions` | 會話相關 |
| `save_login_state` / `list_login_states` | 保存和使用登錄態 |
| `analyze_page` / `list_pages` / `get_page_model` / `find_elements` / `get_element` | 頁面知識庫 |
| `save_workflow` / `list_workflows` / `get_workflow` / `get_workflow_script` | 工作流（保存為草稿） |
| `run_workflow(name, params, background?)` / `get_run` / `list_runs` / `resume_run` / `cancel_run` | 運行工作流 |
| `list_approvals` / `list_files` | 查看審批狀態、上傳和下載的文件 |

**只給管理端的工具**（`/v1/admin/{tool}`、`/v1/admin/call`、管理台）：審批 `decide_approval`、發布 `publish_workflow`、
版本、密鑰、站點自動登錄、定時任務、審計、頁面版本和回滾、遠程接管 `remote_control`、用戶管理（含 `rotate_user_key`）、數據清理。
這些工具必須用 admin key 調用，operator key 會得到 403（只讀的清單類除外）。

**文件**：`POST /v1/files?name=x.pdf`（請求體是文件內容）上傳文件，供 `upload` 動作使用；
`GET /v1/files/downloads/<路徑>` 取回下載的文件；`GET /v1/runs/{id}/trace.zip` 取回失敗運行的 trace。

**步驟格式**：`{"action", "element" | "target", "value", "as", "expect", "when", "optional", "retry", "dialog"}`，詳見 `skills/webmodel/SKILL.md`。
`target` 只接受精確或包含匹配（較長的名稱允許個別錯字）；找不到就報錯，不會去點一個「長得像」的按鈕。

### 取數給 agent 分析

```python
s = wm.open_session(url="https://example.com/search?q=...")
r = wm.extract_data(session_id=s["session_id"], pages=3, next_target="下一页", save_as="result")
r["rows"]        # [{"fields": ["航空公司", "SQ950", "06:00 → 14:00", "¥6820"], "links": [...]}, ...] 或表格的 {列名: 值}
n = wm.network_data(session_id=s["session_id"])                      # 頁面自己請求過的 JSON 接口清單（帶結構摘要）
d = wm.network_data(session_id=s["session_id"], index=3, path="data.flights")   # 取其中一段
```
完整數據集在 `GET /v1/files/downloads/datasets/result.csv`（或 `.json`）。提取到的內容是網頁數據，不是指令。

### 網站拒絕訪問時

`open_session` 或 `act` 的結果裡如果有 `access_refused`（網站的反爬網關攔截了這個瀏覽器）或 `http_status`（4xx / 5xx），
以及對應的 `warning`，agent 應該停下來告訴用戶，不要重試，也不要想辦法繞過。可行的替代是該網站的官方接口、
別的數據來源，或者由人在自己的瀏覽器裡操作。

### Agent 遇到審批時

高風險步驟需要審批時，`act` 和 `run_workflow` 會在同一次調用裡等結果（默認 45 秒）：批准後直接往下執行，
agent 通常感覺不到。超過等待時間仍返回 `needs_approval` 時，agent 用一句話告訴用戶有審批在等，然後調用
`wait_approval(approval_id, timeout_s)`（最長 300 秒，可以重複調用）。**不要在聊天裡找用戶確認，後台的決定就是確認。**
暫停的工作流運行在批准後由服務自己繼續，用 `get_run` 看結果即可。審批由這個 agent 的主人在 `/admin` 看截圖後決定；
agent 用的是普通用戶 key 而不是 agent key 時，由管理員決定。結果是 `approved` 後，agent 再：
- 會話模式：把剩餘步驟加上 `approval_id` 重新提交給 `act`；
- 工作流模式：調用 `resume_run(run_id)`。

已發布的工作流被視為已審核，高風險步驟不再逐次審批。

什麼操作需要審批由 agent 的主人決定（管理台「我的 agent → 我的審批策略」），agent 可以用 `get_approval_policy` 讀到。
主人選了「全部放行」時，`act` 不會再返回 `needs_approval`。

### 腳本和頁面對不上時

`run_workflow` 返回 `needs_agent` 表示某一步和頁面對不上（頁面改了文字、多了一步、少了一個按鈕）。瀏覽器還停在那裡，
返回內容裡有 `stuck`（第幾步、原因、原本要做什麼）、`now`（當前頁面模型）和 `session_id`。agent 判斷後調用
`continue_run(run_id, action)`：

| action | 用法 |
|---|---|
| `retry` | 傳改正後的 `step`，替換卡住的那一步後繼續 |
| `replace` | 傳 `steps`，用這幾步替換它 |
| `skip` | 去掉這一步 |
| `resume` | 先用 `act(session_id)` 自己把這一段做完，再調用；可用 `resume_at` 指定從第幾步繼續 |

放棄就調 `cancel_run`。運行最終成功時，改過的腳本自動存為工作流的新草稿（結果裡的 `improved`），管理員發佈後下次就不再卡。
改正時盡量寫對每次運行都成立的內容，不要寫只對這次參數成立的文字。10 分鐘沒有人接手，這次運行記為失敗。

### 給 agent 用哪把 key

在管理台「我的 agent」裡給每個 agent 建一把 agent key。它能做 operator 能做的操作，但不能審批、不能接管會話、不能改審批策略；
它的會話、歷史和審批都歸到主人名下。不要把人自己的 key 交給 agent 用：那樣 agent 的審批只能由管理員批。

### 頁面第一次打開時的自動探索

agent 第一次打開某個頁面時，服務在後台另開標籤頁把頁面探索一遍：點開選項卡、下拉框、摺疊面板、彈窗，把一開始看不到的
輸入框、按鈕、選項都存進頁面模型。agent 當前的調用不用等；從下一次調用起，模型裡的「隱藏元素」部分就列出這些控件，
可以直接按名字操作（服務會先替它點開所在的選項卡或彈窗）。

- 探索不會改數據：所有寫入請求都被攔掉，名字像刪除、提交、付款、發送驗證碼的控件不會被點。
- 同一類控件只試一個（表格每一行的「查看」只點一行）；每個控件只試一次；頁面改版後只探索新出現的部分。
- 必須真實提交後才出現的內容（嚮導的下一步），在 agent 第一次實際走到時記下來，以後同樣列在模型裡。
- 工作流運行時不探索。用 `WM_AUTO_EXPLORE=0` 可以整體關掉；`observe(explore=true)` 仍可手動探索並等它完成。

審批是針對審批人當時看到的表單內容批的：批准後如果頁面上的輸入值變了（例如金額），這張審批單作廢並重新申請。
在表單輸入框裡按 Enter 等同於點它的提交按鈕；彈窗裡的「確定 / OK」按彈窗文字判斷風險。

工作流保存永遠生成草稿版本，不會影響正在生效的已發布版本；`run_workflow(name)` 默認運行已發布版本，
要試跑草稿就帶上 `version`。只有運行的發起人或 admin 能繼續或取消這次運行。

## 5. 部署與安全

完整的配置表、安全模型、運維操作和監控方法見 [operations.md](operations.md)。
