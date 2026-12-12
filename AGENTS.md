# AGENTS.md：在這個倉庫裡工作之前先讀

給接手這個項目的 AI 助手（和人）。最後更新：2026-12-12，版本 4.5.0。回答項目負責人時用繁體中文。

webmodel 是給 AI agent 用的網頁自動化服務：把頁面變成結構化「頁面模型」，agent 讀模型、批量下步驟，系統用 Playwright
確定性執行；做成的流程存成工作流，經人審批發布後可以定時無人值守運行。功能介紹見 README.md，怎麼開發見 CONTRIBUTING.md。

## 負責人已經定下來的決定

1. **部署形態：給團隊在服務器上共用。** 負責人的 Mac 是開發和試用環境。
2. **管理台風格：Linear / Vercel 式極簡深色科技風**（可切換淺色）。
3. 目標是可以直接投產；要用真實的第三方網站驗證。
4. 要有「從指定網站取數據、agent 拿到數據做分析」的能力（`extract_data`、`network_data`）。
5. **要能裝在 macOS、Windows、Linux 上。** 新功能不能只在一個系統上能用：路徑用 `pathlib`、文件讀寫寫明 `encoding`、
   不直接調 `chmod`（用 `security.private_file`）、不寫只有 bash 能跑的入口。
6. 代碼在 GitHub 的 `yunbaozhou/webmodel`（公開）。Conventional Commits；每個功能一個分支加一個 Pull Request，
   CI 在三個系統上通過後由負責人合併（或由他明確說「合併」）。
7. **能在管理台配的就不要寫死在配置文件裡，改完不能要求重啟**（例：允許訪問的網站）。
8. **這是生產代碼庫，按標準倉庫的樣子維護**：倉庫裡不放歸檔、備份、更新包和一次性腳本；代碼按職責分模塊，
   不出現循環依賴；`ruff check .` 必須乾淨；同一件事只實現一次（例：三個系統的啟動腳本都調用 `webmodel/local.py`）。
9. 普通用戶要能在管理台回看自己的 agent 做過什麼（會話歷史）。
10. **審批歸用戶，不是統一由管理員批。** 每個人給 agent 建 agent key，審批發給主人；哪些操作要審批也由每個人自己定
    （可以全部放行）。管理員只是兜底。
11. **頁面第一次打開就要探索完整**，存下所有關鍵元素，以後的執行直接復用，不重複摸索；探索和腳本執行都要快。
12. **「不限制」就是所有地址都能訪問**（含內網），只有 webmodel 自己的地址例外。
15. **審批通過後不需要人去通知 agent**：調用自己等結果並繼續；暫停的運行由服務自己恢復。
16. **哪些數據能刪**：會話歷史、運行記錄（本人或管理員）、頁面模型（管理員）、工作流、定時任務、密鑰。審批記錄、審計日誌不刪；
    用戶和 agent key 只停用。
17. **管理台是生產系統的樣子**：說明文字收進「i」提示，頁面只留要操作的東西；寬度跟隨屏幕；能在後台改的設置都放進
    「系統 → 服務設置」（`engine/service_settings.py` 的 `EDITABLE`），新增設置時先看有沒有和別處重複。
14. **腳本卡住時交給 agent**：運行遇到和腳本不同的情況就暫停，agent 判斷、修正後接著跑；跑通的修正存為新草稿，
    由管理員發佈。定時運行等 10 分鐘沒人接手才算失敗。
13. **交付形態是每家企業各自部署**，現在不做多租戶管理；但新數據都按租戶存，以後要開多租戶不用遷移。

## 不能做的事

- 不讀取、不打印、不代填任何密鑰：`keys.txt`、`wm_data/secret.key`、`tests/realworld/.run/keys.env`，以及負責人在聊天裡
  貼出的 token。需要登錄或輸入密碼的地方讓負責人自己來。
- 不繞過網站的反自動化保護（驗證碼、反爬網關）：只報告。攜程和 Trip.com 就是這種情況（HTTP 432）。
- 真實網站測試只查詢和取數；預訂類流程不提交訂單、不支付、不填真實個人信息。
- 不用管理員 key 替 agent 批准它自己的操作。

## 代碼結構（細節見 README「目錄」）

入口（`server.py`、`cli.py`）→ `tools/`（工具註冊表）→ `engine/`（引擎，按職責分文件）→ 領域模塊
（`executor.py`、`analyzer.py`、`planner.py`、`db/`、`security/`、`egress.py`）→ `config.py`、`obs.py`。
依賴只朝這個方向走。管理台源碼在 `console/`，構建產物在 `webmodel/console/`（要提交；CI 校驗兩者一致）。
界面文字以繁體中文為鍵，`console/src/en.json` 是英文，`zh-hans.json` 由 `console/scripts/i18n.py` 生成。

還沒拆乾淨的地方（下一步重構的候選，動之前先想好回歸測試）：
- `engine/actions.py` 的 `_act_locked` 一個函數近 300 行，是整個系統最核心也最長的一段。
- `engine/` 用 mixin 把一個大類分到多個文件：文件有邊界了，但各部分仍共享 `self` 上的狀態，還不是彼此獨立的服務。
- `executor.py` 裡在頁面中執行的 JavaScript 以字符串內嵌；`tests/test_production.py` 是腳本式的檢查清單而不是 pytest。

## 開發流程

1. 在沙箱裡 `git clone` 倉庫，開分支，改代碼。
2. `ruff check .`，`python tests/run_all.py`（單元 + 集成 + 管理台 + 本機安裝，約 5 分鐘）。改了管理台先 `npm run build`。
3. 推分支、開 Pull Request。CI 會在 Linux、Windows、macOS 上跑全部測試，並在 Windows 和 macOS 上實際執行安裝腳本。
   **Windows 沒有測試機，Windows 上的結論只能來自 CI。**
4. 合併後，負責人的 Mac 用 `scripts/macos/update.command` 更新（`git pull` 後重新安裝依賴並重啟服務）。
5. 文檔跟著改：README、CHANGELOG、`docs/` 下受影響的手冊、本文件。改了管理台的頁面名或按鈕文字，要同步改
   `docs/admin-console.md`。手冊裡的截圖在 `docs/images/`，來自 `SHOTS=目錄 python tests/run_all.py`。

版本號只寫在 `webmodel/version.py`（`console/package.json` 裡的要手動跟上）。標籤：助手這邊的 git 代理拒絕推送 tag，
版本標籤要由負責人在 GitHub 的 Releases 頁面建。

## 負責人的 Mac（開發和試用環境）

- 項目在 `~/Documents/webmodel`，是 `main` 分支的 git 工作目錄。服務在 http://127.0.0.1:8800/admin ，數據在 `wm_data/`。
- 助手有三個環境，能力不同：
  - **Mac 本機**：服務真正運行的地方，也是唯一能訪問公網網站的地方。助手不能直接在這裡執行命令；要執行就用倉庫裡的
    `.command` 腳本，由負責人雙擊，或者助手經他批准「電腦操作」後在訪達裡雙擊（終端機只能看和點，不能輸入）。
  - **Mac 上的 Linux 虛擬機**：能讀寫項目文件夾，但不能刪文件，所以**不要在這裡用 git**（會留下 `.lock`）；沒有瀏覽器，
    訪問不到 Mac 的 127.0.0.1。只用來看日誌和測試報告。
  - **雲端沙箱**：有 Python、Node、Chrome，能跑全部測試和構建管理台，能推送到 GitHub；訪問不到公網網站和 Mac。
- 不要未經要求重啟負責人正在運行的服務；需要重啟時說明原因，由他決定。
- 真實網站測試：`tests/realworld/start-bridge.command` 在 Mac 上起一個隔離實例（端口 18900）和一個文件橋，助手以
  operator 身份像普通 agent 一樣操作。做法和結論見 `tests/realworld/README.md`、`REPORT.md`。演示站測不出真實網站的問題：
  在真實系統上每發現一個問題，都要在 `demo/lab/` 補一個能重現它的頁面和測試。

## 還要做的事（按順序）

1. **在負責人自己的業務系統上試點。** 這是現在最大的未知數：真實網站一測就暴露了 9 個演示站測不出的問題。
2. **Windows 真機試裝**：CI 上已通過，還沒有人在個人的 Windows 10 / 11 電腦上手動裝過（沒覆蓋到的情況見
   `docs/production-checklist.md`「尚未驗證」）。
3. **團隊服務器上線**：按 `docs/install-server.md` 實際部署一次（Docker 鏡像構建或 systemd、反向代理下的事件流、
   備份與恢復演練）。這些步驟都還沒有在真實服務器上跑過。
4. **登錄與租戶**：OIDC 單點登錄，管理台用登錄態而不是粘貼 API key；多租戶管理（負責人決定要運營雲端服務時再做）。
5. **重構核心**：把 `_act_locked` 拆成可單獨測試的階段（見上面「還沒拆乾淨的地方」）。
6. **管理台後續**：實時畫面改成視頻流；工作流編輯器支持新增針對元素的步驟；告警規則；前端單元測試。
7. **工作流能力**：步驟間變量傳遞、循環、分支、子流程；DOM 失敗時的視覺模型兜底。
8. **後端擴展（有實際需要再做）**：PostgreSQL + 獨立執行節點。單節點 SQLite 在 8 個並發會話的量級夠用。

## 已知限制

- 元素有沒有綁點擊事件，靠 `analyzer.PAGE_HOOK_JS` 在頁面腳本運行前記錄。**新建瀏覽器 context 的地方都要調 `analyzer.prepare_context(ctx)`**，
  否則 uni-app、Taro 這類頁面的按鈕進不了模型。在頁面裡等條件不要用 `page.wait_for_function`（嚴格 CSP 的網站會拒絕），用 `page.evaluate` 輪詢。

- Playwright 對「無法投遞的事件」的處理是讓下一次任意調用報錯。`analyzer.tolerate_late_events` 在瀏覽器啟動時把
  「was not bound in the connection」這一類丟棄（依賴驅動的私有鉤子 `_on_event_listener_error`；升級 Playwright 後
  `tests/unit/test_browser_guard.py` 會告訴你它還在不在）。

- 風險分級是基於文字的啟發式；沒有文字的圖標按鈕識別不出來（對這類系統用 `WM_APPROVAL_MODE=writes`）。
- 會話在內存裡，重啟即丟；單節點。
- 管理台用 API key 登錄，key 存在瀏覽器標籤頁的 sessionStorage 裡。
- 有反爬網關的網站用不了。
- 會話歷史沒有錄屏回放、不能按內容搜索；從歷史會話生成工作流排在 4.4。
- 幾百個元素的頁面首次建模要 7–10 秒。
- Windows 上停止服務是直接結束進程；沒有做成 Windows 服務，不會開機自啟。
- 倉庫沒有 LICENSE 文件：公開倉庫沒有許可證意味著別人無權使用這些代碼，選哪種許可證要由負責人決定。
