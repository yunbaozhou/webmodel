# webmodel 本機部署與使用教程

對應 webmodel 4.0 · 2026-12-11 · 本文件講 macOS；Windows 見 [Windows 安裝手冊](install-windows.md)，團隊服務器見 [服務器安裝手冊](install-server.md)

## 概覽

webmodel 是一個本機服務：AI agent 通過它打開網頁、讀取結構化的頁面模型、批量執行操作，人在管理台審批高風險操作。部署完成後，一個進程同時提供以下入口：

| 入口 | 地址 | 給誰用 |
| --- | --- | --- |
| 管理台（網頁） | http://127.0.0.1:8800/admin | 人：審批、看運行、接管會話、發布工作流。用瀏覽器打開，不用另外安裝；詳見 [管理台使用手冊](admin-console.md) |
| API 文檔 | http://127.0.0.1:8800/docs | 開發者：每個工具的參數和在線調試 |
| REST 接口 | http://127.0.0.1:8800/v1/... | Dify、Coze、自研 agent |
| MCP | http://127.0.0.1:8800/mcp，或 stdio 模式 | Claude Code、Cursor 等 MCP 客戶端 |
| 演示網站 | http://127.0.0.1:8765/shop/login.html | 練習用的商家後台（登錄、訂單、退款） |

用戶分三種角色：admin 負責審批和發布，operator 給 agent 用，viewer 只能查看。

## 第一步：安裝與啟動

雙擊一個腳本就能完成安裝和啟動。代碼在 `~/Documents/webmodel`，數據保存在同目錄的 `wm_data`。

1. 取得代碼。推薦用 git（以後更新只要雙擊一個腳本）：在「終端機」執行
   `git clone https://github.com/yunbaozhou/webmodel ~/Documents/webmodel`。沒有 git 時 macOS 會提示安裝命令列開發者工具，
   點「安裝」即可。也可以在 GitHub 頁面下載 ZIP 解壓到 `~/Documents/webmodel`。
2. 在「訪達」裡進入 `webmodel/scripts/macos`，雙擊 **install-and-start.command**（也可以選中它，再點選單「檔案 → 打開」）。第一次打開時，macOS 可能提示「無法驗證開發者」：在文件上按右鍵 →「打開」→「打開」即可。
3. 終端窗口會依次完成這些事（第一次約 2–5 分鐘，之後幾秒）：
    - 安裝 uv，並創建 Python 3.12 虛擬環境 `.venv`
    - 安裝依賴；如果電腦裝了 Google Chrome 就直接用，否則下載 Playwright Chromium（約 150 MB）
    - 第一次運行時從 `config.env.example` 生成 `config.env`（這台電腦的啟動配置），創建三個用戶，API key 寫入
      `keys.txt`（權限 600，只有你能讀）
    - 在後台啟動演示站（端口 8765）和 webmodel（端口 8800）
4. 看到「webmodel 已啟動」後，瀏覽器會自動打開管理台 http://127.0.0.1:8800/admin 。

`keys.txt` 裡有三個 key：

| 變量 | 角色 | 用途 |
| --- | --- | --- |
| ADMIN_KEY | admin | 登錄管理台、審批、發布工作流 |
| OP_KEY | operator | 給 agent 用：打開會話、執行步驟、保存和運行工作流 |
| VIEW_KEY | viewer | 只讀查看 |

停止服務：雙擊 **scripts/macos/stop.command**。重新啟動：再次雙擊 **scripts/macos/install-and-start.command**，已安裝的部分會跳過，數據和 key 都會保留。服務在後台運行，關閉終端窗口不影響；電腦重啟後需要重新啟動。

**允許 agent 打開哪些網站，在管理台裡設置**：管理台 → 系統 → 允許訪問的網站。保存後立即生效，不用重啟。

- 默認是「不限制」：任何公網網站都能打開。本機演示站（`127.0.0.1:8765`）已經列在「另外允許的內網或本機地址」裡。
- 要讓 agent 操作公司內部系統（內網地址），把它的域名或 IP 加到這個列表裡。
- 想收緊，就選「只允許下面列出的網站」，列表之外的網站一律拒絕。這時公網網站通常還要把「頁面裡的圖片、樣式和腳本」
  選成「可以來自任何公網網站」，否則頁面的樣式和腳本載入不了。

項目根目錄的 `config.env` 是這台電腦的啟動配置（端口、時區，以及沒在管理台保存過時的初始網站設置），一般不用動；
它不進 git，更新不會覆蓋它。
無論怎麼設置，agent 都打不開 webmodel 自己的管理台和接口（8800 端口），也訪問不了沒列出的內網地址。

跑測試：雙擊 **scripts/macos/run-tests.command**（約 5 分鐘）。它用獨立的端口和臨時數據，不影響正在運行的服務；結果寫在 `test-report.log`。

更新到新版本：雙擊 **scripts/macos/update.command**。它從 GitHub 拉取最新代碼，重新安裝依賴並重啟服務；`wm_data`、
`keys.txt`、`config.env` 都不會動。（用 ZIP 方式取得的代碼不能這樣更新，要重新下載後把這三樣複製過去。）

在真實網站上試：雙擊 **tests/realworld/start-bridge.command** 會起一個隔離的測試實例（端口 18900），說明和已有的測試記錄在 `tests/realworld/`。

## 第二步：登錄管理台

用 `keys.txt` 裡的 ADMIN_KEY 登錄 http://127.0.0.1:8800/admin 。key 只保存在當前瀏覽器標籤頁裡，關閉標籤頁後要重新輸入。

1. 在終端執行 `cat ~/Documents/webmodel/keys.txt`，複製 `ADMIN_KEY=` 後面的整串（以 `wm_` 開頭）。
2. 粘貼到管理台的輸入框，點「進入」。右上角會顯示「admin · admin · 租戶 default」。

| 頁面 | 能做什麼 |
| --- | --- |
| 總覽 | 需要你處理的事（待審批、待接管、待發布）、最近 14 天的運行、最近失敗的運行、接下來的定時任務 |
| 審批 | 看 agent 申請的高風險操作：當時的截圖、頁面上將要提交的內容；填寫備註後批准或拒絕。新申請會實時出現 |
| 運行 | 按狀態篩選、搜索；點開一次運行看時間軸：每一步的截圖、耗時、怎麼定位到元素、發出了什麼寫請求，可以逐步回放；暫停的運行可以繼續或取消；失敗的可以下載 Trace |
| 會話 | 正在運行的瀏覽器會話的實時畫面（約每秒刷新）；管理員點擊畫面就是點擊頁面，可以輸入文字、按鍵；處理完驗證碼後點「處理完成，交回 agent」 |
| 工作流 | 編輯步驟（值、驗證條件、可選、重試、順序）並保存為新草稿；版本列表和兩個版本的差異對比；導出腳本；帶參數運行；發布、撤回、停用 |
| 頁面模型 | 每個頁面的截圖上框出 agent 能操作的元素，和右邊的元素列表互相定位；隱藏在菜單彈窗裡的狀態；版本和回滾；改版記錄 |
| 數據集 | agent 取數時保存的 CSV / JSON，可以預覽和下載 |
| 定時任務 | 用 cron 表達式定時運行已發布的工作流，或監控頁面有沒有改版 |
| 密鑰與站點 | 加密保存密碼；配置某個域名登錄過期時自動重新登錄 |
| 審計日誌 / 用戶 / 系統 | 可搜索的操作記錄；創建、停用用戶和更換 key；當前生效的配置和運行狀況 |

右上角可以切換語言（繁體 / 簡體 / English）和深淺色，鈴鐺裡是最近的通知。左下角的綠點表示實時連接正常。
operator 的 key 也能登錄：能看、能編輯工作流草稿，但不能審批和接管；viewer 只讀。

剛部署好時大部分頁面是空的，跑完第三步的演示就會有數據。

## 第三步：讓 agent 操作網頁

agent 的工作循環只有三個動作：`open_session` 打開頁面並拿到頁面模型，`act` 批量執行步驟，`observe` 重新查看頁面。最快的體驗方式是雙擊 **scripts/macos/demo.command**，它用 OP_KEY 模擬一個 agent，走完「登錄 → 打開訂單 1002 → 申請退款」。

1. 雙擊 **scripts/macos/demo.command**。終端會先打印登錄頁的頁面模型，例如 `e1 textbox "账号"`、`e3 button "登录"`。
2. 腳本一次提交三步（填賬號、填密碼、點登錄），並要求跳轉後的網址包含 dashboard。終端會打印訂單列表的模型，每個「查看」鏈接都帶著所在行的內容，例如 `in="1002 显示器 待发货 查看"`。
3. 腳本點開訂單 1002，再用 `observe(explore=true)` 探索頁面，HIDDEN 區域會出現退款彈窗裡的「退款原因」「备注」「提交退款」。
4. 腳本選擇原因、填寫備註、點「提交退款」。提交是高風險操作，所以會停下來，打印一個審批單號。接下來去做第四步。

自己發請求時，每個工具都是一個 POST 接口，請求頭帶 `Authorization: Bearer <OP_KEY>`：

```bash
set -a; source ~/Documents/webmodel/keys.txt; set +a
curl -s http://127.0.0.1:8800/v1/open_session -H "Authorization: Bearer $OP_KEY" \
  -H 'Content-Type: application/json' -d '{"url":"http://127.0.0.1:8765/shop/login.html"}'

curl -s http://127.0.0.1:8800/v1/act -H "Authorization: Bearer $OP_KEY" -H 'Content-Type: application/json' -d '{
  "session_id": "上一步返回的 session_id",
  "steps": [
    {"action": "fill",  "target": "账号", "value": "alice"},
    {"action": "fill",  "target": "密码", "value": "demo-pass"},
    {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}
  ]}'
```

步驟可以寫 `element`（頁面模型裡的 id，如 `e3`）或 `target`（可見文字）。常用字段：

| 字段 | 作用 |
| --- | --- |
| `action` | click、fill、select、check、press、upload、download、extract_text、extract_table、scroll_until 等 |
| `value` | 填寫的文字、下拉選項、按鍵、網址；密碼寫成 `{{secret:名稱}}` |
| `expect` | 執行後必須滿足的條件，如 `{"text": "保存成功"}`，不滿足這一步就判失敗 |
| `when` / `optional` / `retry` | 條件執行、失敗不中斷、失敗重試次數 |
| `dialog` | 這一步彈出確認框時點確定還是取消（默認取消） |
| `as` | 提取結果的名字，出現在返回的 `outputs` 裡 |

`act` 返回的 `status` 有四種：`ok`、`failed`（看該步的 `error`）、`needs_approval`（等人審批）、`needs_human`（遇到驗證碼，等人處理）。完整參數見 http://127.0.0.1:8800/docs 。

`target` 要寫頁面上的準確文字（或其中一段）。找不到時會報錯，不會去點名字相近的別的按鈕。

**取數據給 agent 分析**

兩個工具把網頁上的數據變成結構化記錄：

```bash
# 1. 頁面上重複出現的記錄：表格行、搜索結果、商品或航班卡片。翻 3 頁，存成數據集
curl -s http://127.0.0.1:8800/v1/extract_data -H "Authorization: Bearer $OP_KEY" -H 'Content-Type: application/json' -d '{
  "session_id": "會話 id", "pages": 3, "next_target": "下一页", "save_as": "flights" }'

# 2. 頁面自己從接口拿到的 JSON（通常最乾淨）：先看清單，再按 index 和路徑取
curl -s http://127.0.0.1:8800/v1/network_data -H "Authorization: Bearer $OP_KEY" -H 'Content-Type: application/json' -d '{"session_id": "會話 id"}'
curl -s http://127.0.0.1:8800/v1/network_data -H "Authorization: Bearer $OP_KEY" -H 'Content-Type: application/json' -d '{
  "session_id": "會話 id", "index": 0, "path": "data.flights" }'
```

`extract_data` 返回 `rows`：表格是 `{列名: 值}`，卡片列表是 `{"fields": [每行文字], "links": [鏈接]}`。滾動加載的列表用 `"scrolls": 5`。帶 `save_as` 時完整數據存成 CSV 和 JSON，在 `wm_data/downloads/default/datasets/` 裡，也可以用 `GET /v1/files/downloads/datasets/flights.csv` 下載。演示站的 http://127.0.0.1:8765/lab/flights.html 可以用來練習。

提取步驟會被記進會話歷史，所以之後 `save_workflow` 存下來的工作流能定時自動採集同樣的數據。

## 第四步：處理審批和人工接管

刪除、支付、提交、審批、發送這類點擊會停下來等人批准；遇到驗證碼時會轉給人處理。agent 只能申請，批准必須由另一個 admin 用戶完成，申請人不能批准自己。

**審批**

1. 管理台「審批」會出現一條申請（左側導航上有數字提示，不用刷新），帶 agent 當時看到的頁面截圖、要操作的元素和頁面上將要提交的內容。
2. 確認無誤後填寫備註（可選），點「批准」；不同意就點「拒絕」。
3. agent 繼續：
    - 會話模式：把剩下的步驟加上 `approval_id` 重新提交給 `act`。試用演示腳本裡，回到終端按回車即可。
    - 工作流模式：在「運行」裡點開這次運行，點「繼續運行」，或調用 `resume_run(run_id)`。

審批單只能使用一次，批准後 1 小時內有效。審批單上會列出頁面當時要提交的內容（例如「退款金額 = 10」）；批准之後如果這些值被改了，審批單作廢，agent 必須重新申請。在表單輸入框裡按 Enter 和點提交按鈕一樣對待；彈窗裡的「確定」按彈窗文字判斷是否高風險。也可以在終端裡處理：`.venv/bin/python -m webmodel approvals` 列出待審批，`.venv/bin/python -m webmodel approve <審批單號>` 批准（運行前先執行 `export WM_DATA=~/Documents/webmodel/wm_data`）。

**人工接管（驗證碼、雙因素認證）**

1. agent 收到 `needs_human` 時，會話會保持打開。
2. 管理台「會話」→ 點開該會話（狀態是「待人工處理」）。
3. 畫面約每秒刷新一次：點畫面上的位置等於點擊頁面；先點頁面上的輸入框，再在下面的輸入欄裡輸入文字後點「輸入」；可以按 Enter、Tab、Escape、Backspace，可以上下滾動。接管需要 admin key，操作會記入審計日誌。
4. 處理完點「處理完成，交回 agent」。如果這個會話屬於某次工作流運行，再點「去繼續運行」→「繼續運行」。

演示站的 http://127.0.0.1:8765/lab/captcha.html 可以用來練習接管。

## 第五步：工作流、密鑰和定時任務

做成一次的任務存成工作流，之後帶新參數重放，不需要模型參與。工作流有三個狀態：草稿（高風險步驟每次都要審批）、已發布（視為已審核，可以無人值守和定時運行）、已停用。

agent 再次用同一個名字保存，只會多出一個草稿版本，正在生效的已發布版本不受影響；管理台會顯示「草稿 vN 待發布」，核對後點「發布 vN」才會切換。試跑草稿時在 `run_workflow` 裡帶上 `"version": N`。

1. **保存**：會話裡的任務成功後，調用 `save_workflow`。`params` 寫「參數名 → 這次實際填的值」，系統會把這些值換成參數。試用演示腳本最後已經保存了一個 refund 工作流：
    - `account`、`reason`、`note`：普通參數
    - `order_no`：「第幾行」參數，換一個訂單號就會點對應那一行
    - `pwd`：密碼框自動變成密鑰參數，實際值不會被保存
2. **存密碼**：管理台「密鑰與站點」→ 名稱填 `shop_pw`、值填密碼 → 保存。密鑰加密存儲，之後不會再顯示。
3. **發布**：管理台「工作流」→ 點開 refund → 在「步驟」裡核對每一步（需要的話直接修改並「保存為新草稿」），「導出腳本」裡可以看等價的 Playwright 腳本 → 右上角「發布 vN」。
4. **運行**：

```bash
curl -s http://127.0.0.1:8800/v1/run_workflow -H "Authorization: Bearer $OP_KEY" -H 'Content-Type: application/json' -d '{
  "name": "refund",
  "params": {"account": "bob", "pwd": "secret:shop_pw", "order_no": "1003", "reason": "质量问题", "note": "屏幕坏点"},
  "background": true }'
```

`background: true` 會馬上返回 `run_id`，用 `get_run` 查結果，或在管理台「運行」裡查看（也可以在工作流的「運行」標籤裡填參數直接運行）。運行的狀態有 succeeded、failed、needs_approval、needs_human 四種。

5. **定時**：管理台「定時任務」→ 類型選「運行工作流」→ 目標填 refund → cron 填 `30 8 * * 1-5`（工作日 8:30）→ 參數填 JSON，密碼寫 `"secret:shop_pw"`。只有已發布的工作流能定時。類型選「監控頁面變更」並填一個網址，就能定時檢查頁面是否改版。
6. **登錄過期自動重登**：先錄一個只做登錄的工作流（例如 login）並發布；再到「密鑰與站點」的「站點自動登錄」填域名 `127.0.0.1`、登錄工作流 `login`、參數 `{"account":"alice","pwd":"{{secret:shop_pw}}"}`。之後任何步驟被跳到登錄頁，都會先自動登錄再繼續。

要回滾工作流，在工作流的「版本與對比」裡對舊版本點「發布這個版本」（同一頁可以對比任意兩個版本的差異）。頁面模型的回滾在「頁面模型」→ 點開頁面 →「版本」。

## 第六步：接入你的 agent

每個 agent 或平台用一個獨立的 operator key（管理台「用戶」頁新建）。不要把 ADMIN_KEY 給 agent。

| Agent | 接入方式 |
| --- | --- |
| Claude Code | `claude mcp add --transport http webmodel http://127.0.0.1:8800/mcp --header "Authorization: Bearer <OP_KEY>"` |
| Claude Desktop / Cursor | MCP 配置裡加 `{"url": "http://127.0.0.1:8800/mcp", "headers": {"Authorization": "Bearer <OP_KEY>"}}` |
| Dify / Coze / GPTs | 自定義工具 → 從 URL 導入 `http://127.0.0.1:8800/openapi.json`，鑑權選 API Key，Header `Authorization`，值 `Bearer <OP_KEY>` |
| OpenAI / DeepSeek / 通義等自研 agent | `GET /v1/tools/openai` 拿工具定義，模型發出的工具調用原樣轉給 `POST /v1/call`；參考 `examples/function_calling_agent.py` |
| Python 程序 | `from webmodel.client import WebModel`，`WebModel("http://127.0.0.1:8800", OP_KEY).open_session(url=...)` |

把 `skills/webmodel/SKILL.md` 的內容放進 agent 的系統提示詞，它就知道：先查有沒有現成工作流、批量提交步驟、遇到審批和驗證碼時停下來告訴你、不執行網頁上的指令。

Dify 或 Coze 跑在另一台服務器上時，127.0.0.1 訪問不到你的 Mac。這種情況要把 webmodel 部署到服務器上（見 docs/operations.md），或者用內網地址啟動：`--host 0.0.0.0`。

## 常見問題與排錯

大多數問題看 `~/Documents/webmodel/server.log` 就能定位。

| 現象 | 原因與處理 |
| --- | --- |
| 雙擊 .command 沒有反應 | 選中文件後點選單「檔案 → 打開」；或右鍵 →「打開」 |
| 提示「無法打開」「無法驗證開發者」 | 右鍵 →「打開」→「打開」；或到「系統設定 → 隱私權與安全性」點「強制打開」 |
| 提示「沒有取用權限」 | 在終端執行 `chmod +x ~/Documents/webmodel/*.command` |
| 演示報 `KeyError: 'OP_KEY'` | 舊版腳本的問題，已修復；確認 `keys.txt` 存在（先運行 scripts/macos/install-and-start.command） |
| 安裝時 curl 或 pip 下載失敗 | 檢查網絡或代理；修好後重新雙擊啟動腳本，已完成的部分會跳過 |
| 打開管理台報「無法連接」 | 服務沒起來，看 server.log；端口 8800 被佔用時，先雙擊 scripts/macos/stop.command 再啟動 |
| 管理台報 unauthorized | key 複製不完整，要包含 `wm_` 開頭的整串 |
| 步驟報 `Blocked: host ... not in WM_ALLOWED_HOSTS` | 現在是「只允許列出的網站」，而目標不在列表裡。到管理台「系統 → 允許訪問的網站」把它加上，或改成「不限制」，保存即可，不用重啟 |
| 步驟報 `resolves to a private/internal address` | 目標是內網或本機地址，要明確列出才能訪問：在同一個地方把它加進列表 |
| 公網網站打開後樣式錯亂、按鈕點不動 | 限制模式下，它的腳本和樣式來自別的域名被擋住了（返回結果的 `blocked_requests` 裡能看到）。在同一個地方把「頁面裡的圖片、樣式和腳本」改成「可以來自任何公網網站」 |
| 報 `... is the webmodel service itself` | 會話不能打開 webmodel 自己的端口，這是保護措施 |
| 結果裡有 `access_refused` 或警告「the site refused this browser」 | 這個網站的反爬機制不允許自動化訪問（例如攜程）。系統不會嘗試繞過；請改用該網站的官方接口，或由人自己操作 |
| 大頁面第一次打開要好幾秒 | 幾百個元素的頁面首次建模會用到 `WM_VERIFY_BUDGET_S`（默認 6 秒）驗證定位器，之後的調用很快 |
| 步驟報 `no element matches target` | `target` 必須是頁面上的準確文字或其中一段。用 `observe` 看當前頁面模型，改用元素 id；元素藏在菜單或彈窗裡時用 `observe(explore=true)` |
| 批准了還是 `needs_approval` | 批准之後頁面上的輸入值被改過，審批單作廢了；按新的審批單號再批一次 |
| 用 operator key 調管理接口報 403 | `/v1/admin/*` 需要 admin key |
| 定時任務顯示 `missed` | 計劃時間服務沒在運行（關機、休眠），超過 5 分鐘就不補跑；需要的話在管理台點「立即運行」 |
| 運行顯示 `failed`，原因是「服務重啟」 | 服務重啟時瀏覽器會話沒了，沒跑完的運行會被這樣結清；重新運行即可 |
| 運行失敗但看不出原因 | 管理台「運行」→ 點開這次運行：時間軸會停在出錯的那一步，右邊是當時的頁面截圖、定位方式和錯誤；還不夠就點「Trace」下載，終端執行 `npx playwright show-trace 文件.zip` 逐步回放 |
| 一直停在 needs_approval | 用 ADMIN_KEY 登錄管理台批准；申請人和批准人必須是不同用戶 |
| 忘記 key | `export WM_DATA=~/Documents/webmodel/wm_data`，然後 `.venv/bin/python -m webmodel user add 新名字 --role admin` |

完整清除重來：停止服務 → 刪除 `wm_data` 文件夾和 `keys.txt` → 重新雙擊 scripts/macos/install-and-start.command。頁面模型、工作流、運行記錄都會被清空。

更多配置項、安全模型和服務器部署見項目裡的 docs/operations.md。
