# 生產就緒評估：問題 → 實現 → 驗證

逐條對應歷次評估指出的問題。「測試」一欄是 `tests/test_production.py` 或 `tests/unit` 裡的用例編號。
各節按當時的版本寫成，裡面的文件名是當時的名字（4.0 之後 `engine.py`、`security.py`、`db.py`、`tools.py` 都拆成了同名的包）。

## 安全

| 問題 | 實現 | 測試 |
|---|---|---|
| 域名白名單可被 goto 或點擊鏈接繞過；SSRF | `security.install_guard`：在瀏覽器上下文層攔截**每一個**請求，檢查白名單並封禁內網、回環、元數據地址 | B1–B4, unit `test_check_url_*`, `test_allowlist` |
| 確認框自動點「確定」 | 默認取消；只有步驟寫明 `"dialog":"accept"` 時才確定；對話框內容記錄在 `recent_dialogs` | F1, F2 |
| 密碼明文寫進工作流 | 密碼類字段自動轉為密鑰參數（`secret_params`），永不落盤；新增加密密鑰庫，用 `{{secret:x}}` 或 `secret:x` 引用；返回、審計、運行記錄全部脫敏 | D2, D9, D10, E2, E8, E10, unit `test_vault_roundtrip` |
| 會話沒有歸屬，id 只有 32 位 | 會話 id 128 位並綁定創建者；只有 admin 能看到同租戶的會話 | C1, C2 |
| 單一共享 token，沒有用戶和角色 | 用戶表（key 存哈希）、viewer / operator / admin 三種角色、多租戶；CLI 和管理台管理用戶 | A1–A5, unit `test_db_versions_and_users` |
| `storage_state_path` 可指定任意路徑 | 改為只接受**名稱**，文件固定在 `states/<租戶>/` 下；`save_login_state` 工具 | 登錄狀態相關流程 |
| 頁面內容可能注入指令 | 頁面文字標註為不可信；疑似注入的元素帶 ⚠ 並返回 `injection_warning`；agent 說明明確禁止執行頁面指令 | J1, unit `test_injection_detector` |
| 沒有審計 | 每一步、每次審批、發布、登錄、遠程操作都寫審計表；管理台可以查詢 | L2, E8 |
| Agent 可以自己批准自己 | 管理工具不出現在 agent 工具列表和 MCP 中；申請人不能審批自己的申請 | A6, D5, P1, unit `test_separation_of_duties` |
| 沒有限流 | 每用戶令牌桶限流 | unit `test_rate_limiter` |
| 無鑑權也能對外啟動 | 沒有用戶時拒絕啟動 | 手動驗證 |

## 正確性

| 問題 | 實現 | 測試 |
|---|---|---|
| 「ok」不代表業務成功 | 步驟級 `expect`（text / no_text / url_contains / title_contains / element / no_element）；工作流級 `success` | D1, D7, G1, G6, E3 |
| 自動修復可能點錯 | 修復策略 safe / auto / off；寫操作和高風險操作的修復要審批；只在成功後寫回；保留舊定位器（頁面回滾也能用）；頁面模型有版本，可回滾 | K1–K4 |
| 探索會真的點按鈕 | 探索時攔截所有非 GET 請求；高風險按鈕只有在明確是「打開菜單或彈窗」時才點 | H1 |
| 單頁應用網址不變時模型不刷新 | 每步後計算 DOM 指紋，變化就重新建模 | G5, G6 |
| 知識庫無限增長 | 動態元素只保留最近 300 個（按最後出現時間淘汰）；工作流步驟自帶元素快照，淘汰後也能重放 | 代碼路徑 `prune_dynamic` |
| 意外彈窗或 Cookie 橫幅 | 點擊被遮擋時自動關閉（關閉、我知道了、拒絕…），保護目標所在的對話框；免費重試一次 | G1, G2 |
| 工作流沒有分支 | `when` 前置條件、`optional`、`retry`；「第幾行」可參數化（按行內容定位） | E3, E4, E5 |
| 等待策略依賴網絡空閒 | 改為等待 DOM 穩定（MutationObserver），不再依賴 networkidle | 全部流程 |
| 組件庫控件 | 掛在 body 下的下拉選項（Element、Ant、MUI）、可搜索下拉、只讀日期框（直接設值）、上傳、下載、滾動查找、表格提取 | G1, G3, G4 |
| 驗證碼和雙因素認證 | 自動檢測 → 狀態 `needs_human` 並通知 → 管理台遠程接管 → 繼續 | I1–I3 |
| 登錄過期 | 站點配置自動重新登錄：遇到登錄頁就運行登錄工作流，回到原頁面繼續 | L1, L2 |

## 規模與運維

| 問題 | 實現 | 測試 |
|---|---|---|
| JSON 文件存儲，沒有版本和並發保護 | SQLite（WAL）+ 事務；頁面模型和工作流全量版本歷史 | unit `test_db_versions_and_users`, E9, K4 |
| 長任務同步阻塞 | 後台運行（`background=true`）+ 並發池（`WM_WORKERS`）+ `get_run` 輪詢；需要審批或人工時暫停，之後可以繼續 | E1, E3, E4 |
| 瀏覽器崩潰不恢復 | 每次調用前檢查連接，斷開就重啟並清理失效會話；有重啟計數指標 | unit `test_browser_crash_recovery` |
| 出錯後難以排查 | Playwright trace（失敗時保存，可下載回放）+ 審批截圖 + JSON 結構化日誌 + Prometheus 指標 | E6, N1 |
| 沒有數據保留策略 | 定時按保留天數清理（運行記錄、審計、截圖、trace、下載） | T1 |
| 單進程、重啟會話丟失 | **按單節點設計**：數據持久化，會話不持久化（瀏覽器狀態無法安全序列化）；水平擴展見 docs/operations.md | 文檔 |
| 測試覆蓋不足 | 單元測試 15 項 + 生產集成測試 71 項（REST、MCP HTTP、MCP stdio），`tests/run_all.sh` 一鍵運行 | 全部 |

## 平台

| 功能 | 實現 | 測試 |
|---|---|---|
| 管理後台 | `/admin`：審批（帶截圖）、運行記錄（trace、繼續、取消）、會話接管、工作流（版本、發布、停用、腳本）、頁面（模型、版本、回滾）、定時任務、密鑰、站點、變更、審計、用戶、指標 | U1 + 頁面渲染檢查 |
| 工作流發布流程 | 草稿 → 發布 → 停用；發布需要 admin；只有已發布的工作流能定時、能無人值守地執行高風險步驟 | E4, M2 |
| 定時任務 | cron 表達式（支持時區），支持運行工作流和監控頁面兩種類型；可以立即觸發 | M1–M7, unit `test_cron_*` |
| 改版監控 | 重新分析時對比差異並記錄變更 + 監控定時任務 + webhook 通知 | M5, M7, H3 |
| 通知 | webhook 事件：審批、人工處理、運行失敗、頁面變更、定時任務失敗 | 代碼路徑 |

## 3.1 加固（2026-12-10 代碼審查發現的問題）

「測試」一欄：字母加數字是 `tests/test_production.py` 的用例，`unit` 開頭是 `tests/unit/test_core.py`。

| 問題 | 實現 | 測試 |
|---|---|---|
| operator 可以直接調 `/v1/admin/remote_control` 按座標點擊，繞過風險分級和審批 | `remote_control` 限 admin；`authorize` 對所有管理工具默認要求 admin（只讀清單除外） | S1, S2, P1 |
| 在表單裡按 Enter 提交不觸發審批；「確定 / OK / 是」被當成普通點擊 | 頁面模型記錄每個元素所在表單的提交按鈕文字和所在彈窗的文字；Enter 按表單分級，確認類按鈕按彈窗分級；不帶元素的 Enter 按當前焦點判斷 | S3–S6, unit `test_classify_enter_and_confirm_dialogs` |
| 審批不綁定內容：批准後可以改金額再點 | 申請審批時記錄頁面所有可見輸入值的摘要並展示給審批人；使用審批單時重新計算，不一致就作廢並重新申請。有效期改為從批准時間起算 | S7, S8 |
| 自動關彈窗會點「同意 / OK / 接受全部」 | 只點關閉、拒絕、取消類按鈕；只有同意類按鈕的彈窗不處理，步驟報錯 | S9, G1, G2 |
| `target` 模糊匹配會把「提交」匹配到「提示」 | 只接受精確或包含匹配；相似度匹配僅限 4 個字符以上且相似度 ≥ 0.8 | unit `test_find_by_text_does_not_guess_between_short_labels` |
| 按查詢參數路由的老系統所有頁面併成一個模型 | 頁面 id 保留路由類查詢參數（method、action、r 等，值必須像標識符），id、搜索詞、token 不進入 | Q1, Q2, unit `test_page_id_keeps_routing_query_only` |
| 重定向不經過請求攔截：白名單內的頁面可以 302 或 fetch 到內網地址（實測可讀到內容） | 內置出口代理，瀏覽器所有連接在連接層再檢查一遍；跳轉落地後再校驗一次頁面地址；禁用 service worker；對非白名單域名連接到已檢查的 IP | N2–N4, unit `test_egress_proxy_*` |
| 白名單沒有端口粒度，本機配置等於放行本機所有端口，包括管理台自己 | 白名單支持 `域名:端口`；會話永遠不能打開 webmodel 自己的端口；本機默認配置改為 `127.0.0.1:8765` | N5, unit `test_allowlist_ports_and_own_port` |
| 公網網站依賴大量 CDN 域名，嚴格白名單下無法使用 | `WM_SUBRESOURCE_POLICY=public`：跳轉和寫請求仍受白名單限制，只讀資源可來自公網（內網始終拒絕） | unit `test_public_subresource_policy` |
| 同名保存會把已發布的工作流降為草稿，定時任務隨之失效 | 工作流頭記錄增加「已發布版本」指針；保存只產生草稿；運行和定時默認用已發布版本 | W1–W4, unit `test_workflow_published_pointer_and_recreate` |
| 刪除工作流後同名重建報 `IntegrityError` | 版本號延續歷史最大值 | W5 |
| 重啟或瀏覽器崩潰後，運行永遠卡在「運行中 / 待審批」 | 服務啟動時對賬；瀏覽器崩潰時把暫停的運行標記失敗 | unit `test_reconcile_and_retention` |
| `cancel_run` 對正在執行的運行只改狀態，瀏覽器繼續跑 | 真正中斷執行並關閉會話；只有發起人或 admin 能繼續 / 取消 | R1–R3 |
| 定時任務停機後補跑、同一任務重疊執行 | 超過寬限時間的任務跳過並通知；上一次沒跑完時跳過 | unit `test_scheduler_misfire_and_overlap` |
| 審計日誌 14 天後被自動刪除 | 審計單獨的保留期（默認 180 天） | unit `test_reconcile_and_retention` |
| 沒有數據庫遷移機制 | 啟動時自動遷移（`PRAGMA user_version`），3.0 數據庫可直接升級 | unit `test_migration_of_a_3_0_database` |
| `tests/run_all.sh` 會殺掉正在運行的本機服務，並 `rm -rf $WM_DATA` | 獨立端口、每次新建臨時數據目錄、只結束自己啟動的進程 | 腳本本身 |
| 用戶管理不分租戶 | 停用、輪換 key 限定在調用者的租戶內 | 代碼路徑 |

## 取數能力（3.1 新增）

| 功能 | 實現 | 測試 |
|---|---|---|
| 從結果列表取結構化數據 | `extract_data`：自動識別頁面上重複的記錄（卡片、列表、表格行），返回每條記錄的文本行和鏈接；翻頁、滾動加載、去重；最後一頁只剩一兩條也能識別 | X1–X3, X9 |
| 數據集導出 | `save_as` 存成 CSV（帶 BOM，Excel 可直接打開）和 JSON，經文件接口下載 | X4 |
| 直接取接口數據 | `network_data`：每個會話保留最近的接口 JSON 響應，返回清單和結構摘要，按路徑取其中一段 | X5–X7 |
| 無人值守採集 | 提取步驟（含翻頁）被錄進工作流，發布後可定時運行 | X8 |

## 3.2：管理台重做與真實網站測試（2026-12-10）

「C」開頭是 `tests/test_console.py`（真瀏覽器操作管理台），其餘同上。

| 項目 | 實現 | 測試 |
|---|---|---|
| 管理台是 236 行單文件，接管靠 3 秒輪詢 | 新管理台：總覽、審批、運行時間軸、會話、工作流編輯器、頁面模型、數據集、定時、密鑰、審計、用戶、系統；深 / 淺色，三種語言，窄屏可用，嚴格 CSP | C1–C26 |
| 審批人看不到將要提交什麼 | 審批卡片顯示截圖和頁面上將提交的表單內容；批准後 agent 才能繼續 | C5–C7 |
| 排查失敗只能下載 trace | 運行時間軸：每步截圖、耗時、定位方式、修復、寫請求，可回放；暫停後繼續的運行保留全部步驟 | C9, C10 |
| 沒有實時更新 | `/v1/events` 事件流；新審批、運行狀態、會話變化即時反映 | C21 |
| 工作流只能整體替換 | 編輯器保存為新草稿，已發布版本不受影響；版本對比；編輯接口不接受調用方提供的元素身份 | C12–C14 |
| 頁面模型只有文字清單 | 頁面截圖上疊加元素框，與列表互相定位 | C15 |
| 會話關閉後審批單永遠掛在待辦裡 | 會話關閉時它名下未用的審批單自動過期 | 代碼路徑 |
| 網站拒絕訪問時返回「正常」的空頁面 | 報告 `access_refused` / `http_status`；`goto` 到被拒絕或出錯的頁面算失敗 | N6–N8 |
| 大頁面每次調用 60 秒以上 | 定位器驗證有時間預算，已知元素不重複驗證 | Y5 |
| 真實表單裡沒有標籤的控件、被當成控件的 `<label>`、同名匹配錯類型 | 鄰近文字 / 表單項標籤 / 佔位文字命名；跳過 `<label>`；按動作優先匹配角色 | Y1, Y2, Y4, Y6 |
| 純文字關閉控件的彈窗、被遮擋後等滿超時 | 文字關閉詞；點擊前試探可操作性 | Y3 |
| Element Plus 2 / Ant Design 新版下拉框點不開 | 點選擇框外層，不行再用鍵盤 | Y6，並在 element-plus.org 實測 |
| 沒有備份工具和服務器部署文件 | `webmodel backup`；`deploy/`（systemd、Caddy、備份腳本）；CI 工作流 | unit `test_backup_*`；部署文件未實跑 |

## 3.3：Windows 支持（2026-12-10）

| 問題 | 實現 | 測試 |
| --- | --- | --- |
| Windows 上沒有啟動方式（只有 `.command` 和 bash） | `windows\*.bat` + 三個系統通用的 `webmodel/local.py`（`python -m webmodel local start/stop/status`） | `tests/test_local.py` L1–L10；CI 的 windows-install 任務實際執行 `.bat` |
| `config.env` 只由 shell 腳本載入 | `local.py` 自己解析（記事本保存的 BOM、CRLF、引號、註釋都能讀） | L3、L11、L12 |
| 找不到 Windows 上的瀏覽器 | `analyzer.browser_candidates`：Chrome（系統級 / 用戶級），其次 Edge | 單元 `test_browser_candidates_per_platform` |
| `chmod 600` 在 Windows 上不保護密鑰文件 | `security.private_file`：Windows 用 `icacls` 只留當前賬號 | 單元 `test_private_file_and_vault_key`；CI 檢查 `keys.txt` 的訪問列表只有一個賬號 |
| Windows 沒有時區庫，`WM_TZ` 報錯 | 依賴加 `tzdata`（僅 Windows）；未知時區退回本機時間並警告 | 單元 `test_unknown_time_zone_falls_back_to_local_time` |
| 下載文件列表在 Windows 上是反斜杠路徑 | `list_files` 用 `as_posix()` | 單元 `test_listed_download_paths_use_forward_slashes` |
| 重定向輸出按系統代碼頁編碼會報錯 | `cli._utf8_output`；啟動程序給子進程設 `PYTHONUTF8=1` | 只能在 Windows 上驗證（CI） |
| 停止時按 pid 文件殺進程，進程號可能已被別的程序複用 | 先核對命令行確實是 `-m webmodel serve` / `-m http.server` 才結束 | L10 |
| 測試入口只能在 bash 裡跑 | `tests/run_all.py`（`run_all.sh` 調用它） | 本身就是測試入口 |

## 3.4：允許訪問的網站改為管理台設置（2026-12-11）

| 問題 | 實現 | 測試 |
| --- | --- | --- |
| 加一個網站要改配置文件並重啟服務 | 網絡策略存數據庫，`security.apply_network_policy` 運行中替換；請求攔截器按 `policy_gen` 作廢緩存的判定；管理台「系統」頁可編輯 | 集成 P4–P7（新加的網站立即可開、已打開的會話也生效、移除後立即拒絕）；管理台 C27、C28 |
| 白名單不能關閉又保留內網地址放行 | `restrict_hosts` 開關和列表分開：不限制時列表只用來放行內網地址 | 單元 `test_unrestricted_…`；集成 P8 |
| agent 不能給自己放開訪問範圍 | 三個工具都要 admin；修改記審計 | 集成 P2、P10；單元 `test_network_policy_is_stored_…` |
| 誤操作把所有網站都鎖在外面 / 列表裡寫了不是域名的東西 | 限制時列表不能為空；逐行校驗，粘貼的網址自動取域名 | 集成 P9；單元 `test_normalize_hosts` |
| 數據庫裡的策略損壞導致服務起不來 | 讀取失敗時警告並退回啟動配置 | 單元（同上，最後一段） |

**安全上的取捨（要知道）**：本機默認「不限制」是按使用者的要求改的。不限制時，agent 以及它讀到的網頁裡夾帶的指令，
可以把頁面上的數據發到任何公網網站；審批只攔高風險的頁面操作，不攔「打開一個網址」。內網地址和 webmodel 自己的端口仍然受保護。
處理內部數據的團隊服務器應當選「只允許下面列出的網站」。

## 3.5：會話歷史（2026-12-11）

| 問題 | 實現 | 測試 |
| --- | --- | --- |
| 普通用戶回看不了 agent 的臨時操作（只有 admin 能看的審計日誌裡有） | 每個臨時會話一條 `kind='session'` 的運行記錄，步驟逐條寫入；管理台「會話 → 歷史」 | 集成 H1–H5；管理台 C29、C30 |
| 別人的會話不能被看到 | 列表按發起人過濾；`get_run`、步驟截圖接口對 `session` 記錄只放行本人和 admin | 集成 H9、H10；管理台 C31 |
| 密碼出現在歷史裡 | 密碼框的值不記；其餘經過已有的脫敏 | 集成 H6 |
| 管理員在別人的會話裡動了手腳而本人不知道 | 接管操作寫進該會話的時間軸，帶操作人 | 集成 H7 |
| 會話歷史混進運行統計，成功率失真 | `list_runs`、`search_runs`、`run_stats` 排除 `session` | 集成 H11；單元 `test_session_history_records_…` |
| 失敗的步驟沒有截圖（在執行前就失敗的那幾種） | 提前退出的幾個分支也截圖 | 集成 H8 |
| 服務重啟後會話記錄永遠停在「進行中」 | 啟動時把它們記為已結束並寫明原因 | 單元（同上） |

**要知道的**：截圖裡有頁面上的業務數據。它們和運行截圖放在同一個數據目錄，按同一個保留期清理；能看到的人是會話的主人和管理員。
很長的會話只保留最近 1000 步。

## 4.0：倉庫結構和模塊化（2026-12-11）

行為不變的重構，加上倉庫佈局的整理。

| 問題 | 做法 | 怎麼保證沒改壞 |
| --- | --- | --- |
| `engine.py` 一個類近 2000 行；`security.py`、`db.py`、`tools.py` 各自混著幾種職責 | 拆成包：`engine/`（按職責 10 個文件）、`security/`（6 個）、`db/`（按表）、`tools/`（agent / admin / registry）。方法的源碼原樣搬移 | 全部既有測試不改斷言照跑；依賴圖檢查無循環 |
| 啟動流程在 shell、批處理、Python 裡各實現了一遍 | 三個系統的腳本都只準備 Python 環境，然後調用 `webmodel/local.py` | `tests/test_local.py`；CI 在 Windows 和 macOS 上實際執行安裝腳本 |
| 版本號寫在三處 | 只寫在 `webmodel/version.py`，`pyproject.toml` 動態讀取 | `tests/check_wheel.py` 核對 wheel 的版本 |
| 包配置只列了頂層包，正式安裝（Docker）會漏掉子包 | `packages.find`；CI 構建 wheel 並檢查子包和管理台都在裡面 | `tests/check_wheel.py` |
| 倉庫根目錄堆著腳本、運維文檔；有備份、更新包和不再維護的舊管理台 | `scripts/`、`docs/`（ASCII 文件名）；刪除 `admin.html`、`requirements.txt`；`config.env` 改為示例文件 | 文檔鏈接檢查；全部測試 |
| 模塊之間互相用對方的私有名字 | `security` 包列出公開接口，改名 `is_ip`、`host_listed`、`reset_principal`、`schedule_tz` | lint + 測試 |
| 沒有 lint | `ruff`（E、F、W、I、B），進 CI | CI |

**沒有做的重構**（如實）：`_act_locked`（近 300 行的單個函數）沒有拆；`engine/` 是 mixin 分文件，各部分仍共享 `self` 上的狀態；
`executor.py` 裡的 JavaScript 仍以字符串內嵌；`tests/test_production.py` 仍是腳本式檢查清單。見 AGENTS.md「還沒拆乾淨的地方」。

## 已驗證的環境

3.2 的 28 項單元 + 112 項集成 + 26 項管理台測試在兩個環境各通過一遍（2026-12-10）：Linux + Chrome 158 + Python 3.13（開發沙箱），
以及這台 Mac + Google Chrome + Python 3.12（`scripts/macos/run-tests.command`，結果在 `test-report.log`）。

真實第三方網站（在這台 Mac 上，記錄見 `tests/realworld/REPORT.md`）：books.toscrape.com 翻頁取數、blazedemo.com 預訂流程到購買審批為止、
the-internet.herokuapp.com 多種控件、維基百科表格、element-plus.org 下拉框，修復後全部通過。
**攜程和 Trip.com 被對方的反爬網關拒絕（HTTP 432），查機票的測試沒有完成，也沒有嘗試繞過。**

3.3 的 32 項單元 + 112 項集成 + 26 項管理台 + 12 項本機安裝測試在同樣兩個環境各通過一遍（2026-12-10）：Linux 開發沙箱（另外從乾淨的 git clone 再跑通一遍），以及這台 Mac（`scripts/macos/run-tests.command`）。Mac 上第一遍暴露了一個只在相對路徑的解釋器下出現的測試入口問題，已修。

## 尚未驗證（如實說明）

- **Windows：只在 GitHub Actions 的機器上驗證過**（Windows Server 2025 + Google Chrome + Python 3.12，2026-12-10，Pull Request #1）：
  全部測試通過（32 + 112 + 26 + 12）；`scripts\windows\install-and-start.bat` 從零安裝並啟動、第二次啟動保留 key、`keys.txt` 的訪問列表只剩當前賬號、
  `demo.bat` 跑到審批、`stop.bat` 停掉服務，都實際執行通過。**沒有驗證的**：個人的 Windows 10 / 11 電腦上由人雙擊安裝；
  沒有 Chrome 只有 Edge 的機器；沒有 Python、由腳本安裝 uv 的那條路徑；中文用戶名或帶空格的安裝路徑；殺毒軟件和 SmartScreen 的攔截。

- **你們自己的業務系統**（組件庫、單點登錄、內網代理）：仍然是投產前最重要的一步。
- 真實網站上的登錄、驗證碼接管、上傳下載、定時採集（需要帳號或會真的提交數據）。
- `deploy/` 下的 systemd 單元、Caddy 配置、備份腳本和 CI 工作流：寫好了，沒有條件實跑。Docker 鏡像構建同樣沒有實測。
- 經公司代理上網（`WM_UPSTREAM_PROXY`，僅用代理串代理的方式測過）。
- 真實大模型配合 `instruct` 和 LLM 輔助修復。
- 長時間壓力測試（內存、會話回收）。

## 還沒做的功能（見 AGENTS.md 的路線）

- 單點登錄（OIDC：企業微信 / 飛書 / 釘釘）、細粒度權限、可配置的審批策略。管理台現在用 API key 登錄。
- 會話實時畫面是每秒截圖，不是視頻流。
- 工作流的變量傳遞、循環、分支、子流程；可視化的拖拽編排。
- PostgreSQL、獨立執行節點、多實例。當前是單節點 SQLite。
- DOM 失敗時的視覺模型兜底。
