# 變更記錄

> 3.5 及更早的條目裡提到的文件名是當時的名字；4.0 改了倉庫佈局，對照表見 4.0.0 一節。

## 4.4.0（2026-12-12）

審批通過後 agent 自己接著做；各列表有統一的篩選和站點切換；記錄可以刪除；會話歷史可以一鍵存為工作流。

**修復：後台批准了，還要到 agent 那邊說一聲才繼續**

- 原因有兩個：`act` 一遇到審批就立即返回，要 agent 再調用一次；而給 agent 的說明（MCP 指引和技能文件）寫的是「停下來告訴用戶，
  等用戶確認後再繼續」。
- 現在 `act` 和 `run_workflow` 在同一次調用裡等審批結果（`WM_APPROVAL_WAIT`，默認 45 秒，可用 `wait_s` 逐次指定）：
  批准後直接往下執行並返回最終結果；被拒絕返回 `rejected`。超過等待時間才返回 `needs_approval`。
- 暫停中的工作流運行（包括後台運行和定時任務）在批准後由服務自己繼續，拒絕則自動取消，不需要任何人調 `resume_run`。
- 給 agent 的說明改為：不要在聊天裡找用戶確認，後台的決定就是確認；仍是 `needs_approval` 時調 `wait_approval` 等待。
  **已安裝到 agent 裡的技能文件（`skills/` 下的 SKILL.md）需要換成新版，否則 agent 仍按舊說明行事。**

**新增**

- **統一的篩選行**：會話歷史（狀態、發起人、時間、關鍵詞）、運行（狀態、觸發方式、時間、關鍵詞）、
  已處理的審批（結果、申請人、時間）、工作流（狀態、關鍵詞）。接口 `search_sessions`、`search_runs`、`search_approvals`
  新增 `user`、`site`、`since`、`until` 等參數。
- **頂部的站點切換**：選中一個站點後，頁面模型、會話歷史、運行、審批、工作流都只顯示這個站點的數據。
- **頁面模型按站點分組**，可摺疊；每個人只看到自己和自己 agent 打開過的頁面，管理員看全部。
- **刪除**（都記入審計日誌）：
  - 會話歷史、運行記錄：本人可以刪自己和自己 agent 的，管理員可以刪任何人的；連同截圖一起刪；進行中的不能刪。支持多選。
  - 頁面模型：管理員可刪（按頁面或整個站點勾選）；下次打開時重新學習和探索，工作流不受影響。
  - 工作流、定時任務、密鑰原本就能刪。審批記錄、審計日誌、用戶和 agent key 不提供刪除（留痕需要；用戶和 key 用停用）。
- **會話歷史裡的「存為工作流」**：點了才生成草稿（`save_workflow_from_history`）。會話結束後也能用；4.4 之前的歷史記錄
  沒有保存腳本，不能用。

**修復：偶發的「Object with guid response@… was not bound in the connection」**

- 原因查到了：瀏覽器驅動在標籤頁關閉或跳轉時會回收它的請求和響應對象；已經在路上的事件再提到這些對象就無法投遞，
  而驅動對「無法投遞的事件」的處理是讓**下一次任意調用**報這個錯。後台探索的標籤頁被重定向時（例如沒有登錄態被踢回登錄頁），
  agent 的下一步就會無辜失敗。4.2 加了自動探索之後開始在 CI 上間歇出現。
- 現在這類事件直接丟棄（它指向的對象已經沒有人持有），其他監聽器錯誤照常上報。用真實驅動寫了測試：不加保護時下一次調用報錯，加了之後正常。

**測試**：新增 K11–K14、F1–F8、C34–C37，以及 `tests/unit/test_browser_guard.py`。

## 4.3.0（2026-12-12）

腳本跑到和頁面對不上的地方時，交給 agent 判斷並接著跑；跑通後自動生成改好的新草稿。

**新增**

- **運行卡住時暫停，不直接失敗**（`WM_ON_STUCK`，默認 `pause`；`run_workflow` 也可逐次傳 `on_stuck`）。某一步失敗時運行變成
  `needs_agent`，瀏覽器停在原地；返回內容裡有卡在第幾步、原因、腳本原本要做什麼（`stuck`）和當前頁面模型（`now`）。
- **`continue_run(run_id, action, ...)`**，agent 四選一：
  - `retry`：用改正後的一步替換卡住的那一步，例如把等待文字從「雙早」改成「2份早餐」；
  - `replace`：用幾步替換它；
  - `skip`：跳過它；
  - `resume`：agent 先在這個會話裡用 `act` 自己把這一段走過去，再讓腳本從後面繼續（`resume_at` 可指定從第幾步繼續）。
- **跑通後自動存成新草稿。** agent 的修改合併進腳本（參數佔位符保留），存為工作流的下一個草稿版本；運行結果的 `improved`
  裡有草稿版本號和改了什麼。草稿不影響正在生效的版本，管理員在後台對比後發佈。
- 沒有 agent 接手的卡住運行，10 分鐘後記為失敗並發通知（`WM_AGENT_WAIT`，秒）。

**安全**

- 腳本被改過之後，這次運行餘下的高風險步驟重新按審批策略處理：已發佈腳本「免逐次審批」只對審核過的原腳本有效。
- agent 接手期間用 `act` 做的步驟照常經過風險判斷。

**其他**

- 瀏覽器驅動報錯時接口返回 503 和原因，不再是沒有說明的 500。
- 測試失敗時，`tests/run_all.py` 打印服務端報錯在本項目代碼裡的位置。

**測試**：新增 W1–W8。

## 4.2.0（2026-12-12）

審批交給用戶自己、頁面第一次打開就探索完整、腳本執行更快、「不限制」真正不限制、接管畫面重做。
數據庫自動升級（用戶表和審批表各加一列），舊數據和舊 key 繼續可用。

**新增**

- **agent key 和「我的 agent」頁。** 每個人給自己的 agent 建 key。agent 的會話、歷史、審批都歸到主人名下；
  agent key 不能審批、不能接管會話、不能改審批策略。
- **審批歸 agent 的主人。** 審批只發給主人，每個人只看到自己的；管理員能看全部並可代批（`WM_ADMIN_APPROVES=0` 關閉代批）。
  用發起操作的同一把 key 不能批准，所以直接用人自己的 key 跑 agent 時，仍然只有管理員能批。
- **每個人自己的審批策略**（管理台「我的 agent」，即時生效）：全部放行、只審高風險操作、所有寫入都審，可按系統單獨設置。
  被放行的高風險操作在審計日誌裡標記 `auto_approved`。`WM_APPROVAL_MODE` 變成沒設過策略的用戶的默認值。
- **`wait_approval`**：agent 等待審批結果，主人批准後立即返回，不用人去通知它。`get_approval_policy` 讓 agent 讀到主人的策略。
- **頁面第一次打開時自動探索**（`WM_AUTO_EXPLORE`，默認開）：後台另開標籤頁點開選項卡、下拉框、摺疊面板、彈窗，
  把一開始看不到的控件都存進頁面模型；agent 當前的調用不用等。真實提交後才出現的控件，在 agent 第一次走到時
  記在觸發它的那一步下面，下次會話直接列出。
- **網絡策略三檔**：不限制（所有地址，含內網和本機）、只允許公網網站、只允許列出的網站。本機安裝默認不限制。
  `set_network_policy` 新增 `scope` 參數；舊的 `restrict` 參數仍可用。
- **接管畫面**：點擊畫面後鍵盤直接輸入到頁面（支持輸入法和粘貼），滾輪滾動頁面，地址欄（後退、重新載入、打開網址），全屏查看。
  原來的文本框和按鍵按鈕去掉了。agent 的主人可以接管自己 agent 的會話。

**更快**

- **工作流每一步的固定等待去掉了。** 以前每步之後固定等 200 毫秒看頁面是否安靜；現在頁面鉤子知道 DOM 最後一次變化的時間
  和在途請求數，頁面沒有動靜時 50 到 60 毫秒就繼續，有動靜時仍等到它安靜。演示站 6 步工作流從 2.9 秒降到 1.8 秒。
  只讀步驟（提取文字、表格）不再重複截圖。`WM_FAST_SETTLE_MS=0` 可恢復舊行為。
- **探索快了數倍。** 多個標籤頁並行；點完一個控件後能還原頁面就不重新載入；同一類控件只試一個（表格每行的「查看」只點一行）；
  每個控件只試一次，頁面改版後只探索新增部分；只驗證新出現的元素。演示頁：延遲渲染的頁面 24 秒降到 5.5 秒，
  6 個觸發點的頁面 1.8 秒完成。

**修復**

- **批准後會話仍顯示「待審批」。** 批准或拒絕後會話狀態立即更新；agent 繼續執行後回到「進行中」
  （以前即使 agent 已經用掉審批，狀態也不會變回來）。
- **「不限制」仍然攔內網地址。** 見上面的三檔。另外，代理軟件「虛擬 IP」模式用的 198.18.0.0/15 不再被當成內網
  （以前在這類機器上所有網站都會被攔）。
- 探索時不再點名字帶「驗證碼」「同意」「授權」的控件。

**行為變化**

- operator 現在可以調用 `decide_approval`（引擎判斷是不是自己 agent 的審批）和 `remote_control`（只能接管自己 agent 的會話）。
- 運行、會話歷史的可見範圍從「自己」擴大到「自己和自己的 agent」。
- 網絡策略仍是整個服務一份；審批策略按租戶和用戶存儲。

**測試**：新增 K1–K10（agent key 和審批）、X1–X7（自動探索）、P8b / P8c（網絡三檔）、C11b / C11c、C32 / C33。

## 4.1.0（2026-12-11）

手機網頁應用（uni-app、Taro、Vue 的 H5 版本）現在能正常建模和操作。接口不變，數據庫無需遷移。

**修復**

- **只綁了點擊事件的元素現在會進入頁面模型。** 這類框架用 `addEventListener` 把點擊綁在普通元素上（`uni-view`、`uni-text`），
  沒有 `onclick` 屬性、沒有 role、手機頁面上也沒有手形游標，以前模型裡只有輸入框，選項卡、「獲取驗證碼」、協議勾選、註冊鏈接都看不到，
  `act` 按名字點擊會報 `no element matches target`。現在每個頁面在自己的腳本運行前會裝一個記錄器，記下哪些元素被綁了點擊事件；
  `uni-button`、`uni-navigator`（及 Taro 對應標籤）直接識別為按鈕和鏈接。
- **數據加載完才渲染的頁面，第一次返回的模型不再是空的。** 模型為空時會等網絡安靜下來、再等控件出現（合計最多約 9 秒，每個地址只等一次）。
  真的沒有任何控件的純文本頁面，首次打開會因此多等 3 秒左右。
- **輪播 / 分頁滑塊裡沒顯示的那一頁，其中的輸入框不再列為可見。** 被祖先元素的 `overflow: hidden` 裁掉的元素現在算不可見；
  能滾動的容器不受影響（裡面的內容滾得到）。
- **只有圖標、沒有文字的可點元素（手繪的單選圓圈、勾選框）用旁邊的文字命名**；輸入框裡的小圖標（清除等）命名為「clear (輸入框名)」這樣的形式，不再是空名字。
- **點擊「整行可點、行內還有鏈接」的元素時，落點在行自己的區域。** 例如「我已閱讀並同意《用戶協議》」：以前點在正中間可能打開協議，現在會避開行內的鏈接。

**行為說明**

- 名字裡帶「同意」「確認」等字樣的控件，即使只是一個勾選框，仍然按風險動作處理、需要審批。這是原有規則，這次沒有改。
- 只靠事件委託（React 把所有點擊掛在根節點）的頁面不受影響：這類頁面的控件原本就靠標籤、role 或游標識別。

**測試**：新增 `demo/lab/uniapp.html` 和 10 項檢查（U1–U10）。

## 4.0.0（2026-12-11）

倉庫整理成標準佈局，代碼按職責拆成模塊。**功能和接口不變**，數據庫無需遷移；但文件位置變了，所以升了主版本號。

**文件位置變了（使用者要知道的）**

| 以前 | 現在 |
| --- | --- |
| `安裝並啟動.command`、`停止.command`、`運行測試.command`、`試用演示.command` | `scripts/macos/install-and-start.command`、`stop.command`、`run-tests.command`、`demo.command` |
| `windows\*.bat` | `scripts\windows\*.bat` |
| （沒有） | `scripts/macos/update.command`、`scripts\windows\update.bat`：從 GitHub 拉取新版本並重啟 |
| `config.env`（在 git 裡） | `config.env.example`（在 git 裡）；首次啟動時複製成 `config.env`（不進 git，更新不會覆蓋） |
| `OPERATIONS.md`、`PRODUCTION_CHECKLIST.md` | `docs/operations.md`、`docs/production-checklist.md` |
| `AGENTS.md`（agent 接入指南） | `docs/agent-integration.md` |
| `docs/HANDOFF.md` | `AGENTS.md`（給在這個倉庫裡工作的 AI 助手和人） |
| `docs/` 下的中文文件名 | `install-macos.md`、`install-windows.md`、`install-server.md`、`admin-console.md` |
| `真實網站測試.command` | `tests/realworld/start-bridge.command` |

**代碼結構**
- `webmodel/engine.py`（近 2000 行的一個類）拆成 `webmodel/engine/` 包：`core`、`sessions`、`actions`、`approvals`、`data`、
  `pages`、`workflows`、`runs`、`history`、`admin`。方法的源碼原樣搬移，沒有改邏輯。
- `security.py` → `security/`（`identity`、`network`、`vault`、`risk`、`files`、`ratelimit`）；`db.py` → `db/`（按表分文件）；
  `tools.py` → `tools/`（`agent`、`admin`、`registry`、`types`、`context`）。原來的導入方式（`from webmodel.engine import Engine`、
  `from . import security as S`）照常可用。
- 管理台的 `Admin.tsx` 拆成每個頁面一個文件。
- macOS 的啟動腳本不再自己實現一遍啟動流程，和 Windows 一樣調用 `webmodel/local.py`。
- 版本號只寫在 `webmodel/version.py`。
- 模塊之間不再使用對方的私有名字（`security.is_ip`、`host_listed`、`reset_principal`，`scheduler.schedule_tz`）。

**修復**
- 包配置只包含頂層包：用 Docker 或 `pip install .` 正式安裝會缺少子包。現在用自動發現，CI 構建 wheel 並檢查。
  （拆包之前只有一個頂層包，所以這個問題是這次拆包才會出現的，沒有發布過有問題的版本。）
- macOS 啟動腳本裡寫死的 `WM_TZ="Asia/Jakarta"` 去掉了：默認用本機時區。
- macOS 上演示站改為只監聽本機（之前 `http.server` 沒有指定地址，局域網裡能訪問到）。
- macOS 上停止服務前先核對進程號確實是 webmodel 的進程（之前直接按 pid 文件結束進程）。

**移除**
- 舊版管理台 `webmodel/admin.html` 和 `/admin/classic`（早已不再維護，也不支持 3.2 之後的功能）。
- `requirements.txt`（依賴只在 `pyproject.toml` 裡維護）。

**新增**
- `ruff` 代碼檢查並進 CI；`tests/check_wheel.py`；CI 在 macOS 上實際執行安裝腳本（之前只有 Windows）。
- `CONTRIBUTING.md`、`SECURITY.md`、`.editorconfig`、Pull Request 模板。

**沒有做的**（如實）：`_act_locked`（近 300 行的單個函數）沒有拆；`engine/` 各文件仍共享同一個對象上的狀態；
倉庫還沒有 LICENSE（選哪種許可證要由負責人決定）。

**驗證情況**：Linux 上 38 項單元 + 136 項集成 + 31 項管理台 + 13 項本機安裝測試通過，斷言沒有為了重構而修改
（只有兩處測試改了它們引用的內部名字）；macOS 和 Windows 見 CI。

## 3.5.0（2026-12-11）

會話歷史：agent 臨時做的操作（沒存成工作流的），會話結束後它的主人還能回看。數據庫無需遷移。

**新增**
- 管理台「會話」頁加「歷史」分頁：列出 agent 用 `open_session` 打開過的會話（進行中和已結束的），點開是和運行一樣的時間軸，
  每一步有動作、結果、填入的值、截圖。**每個人只看到自己的，管理員看到所有人的**；詳情和截圖接口同樣按人限制。
- 管理員接管會話時做的操作記在這個會話的時間軸上（帶操作人）。
- 工具 `search_sessions`（所有角色可用，結果按人過濾）；`get_run` 能打開會話歷史（類型 `session`）。
- 步驟在執行前就失敗（找不到目標、頁面不對）或停下來等審批時，現在也會截圖；工作流運行的時間軸同樣受益。

**行為變化**
- `WM_STEP_SHOTS` 默認從 `runs` 改為 `all`：臨時會話的每一步也截圖（每步多花約 0.1–0.3 秒，每張幾十到一百多 KB，
  按保留期清理）。不想要就設回 `runs` 或 `off`。
- 會話歷史存在 `runs` 表裡（`kind='session'`），但不出現在「運行」列表、`list_runs`、統計圖和成功率裡。
- 服務重啟時，還開著的會話在歷史裡記為「已結束」，原因寫明是服務重啟。

**沒做的**（有意不做）：錄屏回放、按頁面內容搜索、從歷史會話直接生成工作流。

**驗證情況**：Linux 上 38 項單元 + 136 項集成 + 31 項管理台 + 12 項本機安裝測試通過；macOS 和 Windows 見 CI。

## 3.4.0（2026-12-11）

允許訪問哪些網站改成在管理台設置，保存後立即生效，不用重啟；本機默認不限制公網網站。數據庫自動加一張 `settings` 表。

**新增**
- 管理台「系統 → 允許訪問的網站」：選「不限制」或「只允許下面列出的網站」，編輯列表，選頁面資源的來源，保存即生效。
  已經打開的會話也按新設置執行。可以「恢復為啟動配置」。
- 管理工具 `get_network_policy`、`set_network_policy`、`reset_network_policy`（只有 admin；每次修改記入審計日誌
  `network_policy_changed`）。
- 環境變量 `WM_RESTRICT_HOSTS`：`0` 不限制、`1` 只允許列出的網站。沒設時沿用舊行為（設了 `WM_ALLOWED_HOSTS` 就限制）。

**行為變化**
- 本機安裝（`config.env`、`python -m webmodel local start`）默認 `WM_RESTRICT_HOSTS=0`：任何公網網站都能打開，
  `WM_ALLOWED_HOSTS` 只用來放行本機演示站這類內網地址。之前默認只允許演示站。
- 服務器部署不變：設了 `WM_ALLOWED_HOSTS` 仍然只允許這些網站。
- 在管理台保存過之後，以管理台保存的為準，環境變量裡的三項（`WM_RESTRICT_HOSTS`、`WM_ALLOWED_HOSTS`、
  `WM_SUBRESOURCE_POLICY`）不再生效，直到點「恢復為啟動配置」。
- 「不限制」不放開內網：內網、回環、雲元數據地址仍然要列出才能訪問；webmodel 自己的端口仍然不能從會話裡打開。

**修復**
- macOS 啟動腳本裡「允許訪問」那一行在系統自帶的 bash 3.2 下顯示成亂碼（變量名後面緊跟全角括號）。

**驗證情況**：Linux 上 37 項單元 + 123 項集成 + 28 項管理台 + 12 項本機安裝測試通過；macOS 和 Windows 見 CI。
公網網站在「不限制」下能打開這一點沒有自動化測試（測試環境不能上公網），只測了判定邏輯。

## 3.3.0（2026-12-10）

Windows 支持，以及三個系統通用的啟動和測試入口。數據庫無需遷移；macOS 的 `.command` 腳本沒有改動。

**新增**
- `windows\install-and-start.bat`、`stop.bat`、`run-tests.bat`、`demo.bat`：Windows 10 / 11 上雙擊安裝和啟動。
  已有 Python 3.10+ 就用它，否則用 uv 準備 Python 3.12（不需要管理員權限）。
- `python -m webmodel local start|stop|status`（`webmodel/local.py`）：三個系統通用的本機啟動程序。讀 `config.env`、
  首次啟動創建用戶並寫 `keys.txt`、後台啟動服務和演示站、等待就緒、打開管理台。停止時先核對進程號確實是 webmodel
  的進程再結束它。
- 瀏覽器查找認識 Windows：Google Chrome（系統級和用戶級安裝），沒有時用 Microsoft Edge。
- `tests/run_all.py`：全量測試的跨平台入口（`tests/run_all.sh` 改為調用它）；新增 `tests/test_local.py`（12 項）。
- CI 改為在 Linux、Windows、macOS 上各跑全部測試，並在 Windows 上實際執行安裝腳本。
- `docs/Windows安裝手冊.md`；`.gitattributes`（固定 `.bat` / `.command` 的換行符）。

**修復（影響 Windows）**
- 密鑰庫的 key、保存的登錄狀態、`keys.txt` 在 Windows 上用訪問控制列表限制為只有當前賬號可讀（之前的 `chmod 600`
  在 Windows 上不起作用）。
- 依賴裡加上 `tzdata`（僅 Windows）：Windows 沒有系統時區庫，之前設了 `WM_TZ` 定時任務會報錯。`WM_TZ` 寫錯時
  現在退回本機時間並記一條警告，不再報錯。
- `list_files` 返回的下載路徑統一用 `/`（之前在 Windows 上會是 `\`，拼不成下載地址）。
- 輸出被重定向到文件或管道時在 Windows 上統一用 UTF-8（之前按系統代碼頁，遇到個別字符會報錯）。

**驗證情況（如實）**：Linux 和 macOS 上 32 項單元 + 112 項集成 + 26 項管理台 + 12 項本機安裝測試通過。Windows 上由 GitHub Actions 驗證（Windows Server 2025 + Chrome）：
同樣的全部測試通過，`windows\install-and-start.bat`、`demo.bat`、`stop.bat` 實際執行通過。還沒有人在個人的 Windows 10 / 11 電腦上手動裝過，
見 PRODUCTION_CHECKLIST.md「尚未驗證」。

**CI 首輪發現並修掉的兩個問題**：工作流文件在作業級 `env` 裡用了 `runner` 上下文（GitHub 直接拒絕整個文件）；`examples/quick_demo.py` 在沒有鍵盤輸入時（腳本或 CI 裡運行）等回車會報錯，現在停在審批這一步並正常退出。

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
