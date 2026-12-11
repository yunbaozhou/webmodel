# webmodel Windows 安裝手冊

對應 webmodel 4.0 · 2026-12-11

> **先讀這一段。** Windows 支持是 3.3 新增的。目前的驗證來自 GitHub Actions 的 Windows 機器（Windows Server 2025 + Google Chrome）：
> 全部自動化測試通過，本手冊裡的 `install-and-start.bat`、`demo.bat`、`stop.bat` 也在上面實際執行通過。
> **還沒有人在個人的 Windows 10 / 11 電腦上手動裝過**，所以只有 Edge 沒有 Chrome、沒有 Python、中文用戶名、殺毒軟件攔截
> 這些情況還沒遇到過。第一次在你的電腦上安裝時，請按第 6 節跑一遍測試，有問題把結果發給開發者。

適用於 Windows 10（1809 及以上）和 Windows 11，64 位。裝好之後的使用方法和 macOS 完全一樣，見
[管理台使用手冊](admin-console.md)；agent 接入見docs/agent-integration.md。

## 1. 準備

| 項目 | 說明 |
| --- | --- |
| 瀏覽器 | 用 Google Chrome；沒裝 Chrome 時自動用 Windows 自帶的 Microsoft Edge。兩個都沒有才會下載 Chromium（約 150 MB） |
| Python | 不用自己裝。已經裝了 Python 3.10 以上就用它；沒有的話安裝腳本會裝 `uv`（裝在你的用戶目錄，不需要管理員權限），由它下載一份只給這個文件夾用的 Python 3.12 |
| 網絡 | 第一次安裝要從 pypi.org 下載依賴；沒有 Python 時還要訪問 astral.sh 和 github.com |
| 代碼 | 推薦用 git：`git clone https://github.com/yunbaozhou/webmodel`（以後更新雙擊 `scripts\windows\update.bat`）；也可以在 GitHub 頁面下載 ZIP 解壓。放在你自己有寫權限的地方，比如 `C:\Users\你的名字\webmodel`，不要放在 `C:\Program Files` 裡 |

## 2. 安裝並啟動

雙擊 `scripts\windows\install-and-start.bat`。

第一次運行大約需要幾分鐘，它會依次：建立 Python 環境（`.venv` 文件夾）→ 安裝依賴 → 檢查瀏覽器 → 創建三個用戶並把
API key 寫進 `keys.txt` → 啟動服務和演示站 → 用瀏覽器打開管理台。看到下面這段就是成功了：

```
==================== webmodel 已啟動 ====================
 管理台   http://127.0.0.1:8800/admin
 ...
```

窗口可以關掉，服務在後台繼續運行。之後每次開機後要再雙擊一次（它不會開機自啟）；重複運行是安全的，已有的用戶、
key 和數據都會保留。腳本前半段的提示是英文的（批處理文件裡寫中文在部分系統上會亂碼），啟動部分是中文。

- 如果 Windows 彈出「Windows 已保護你的電腦」（SmartScreen）：這是因為文件來自網絡下載。點「更多資訊」→「仍要執行」。
- 如果防火牆詢問是否允許 Python 訪問網絡：服務只監聽本機（127.0.0.1），選「取消」也不影響使用。

## 3. 登錄管理台

用記事本打開項目文件夾裡的 `keys.txt`，複製 `ADMIN_KEY=` 後面的那一串，粘貼到 http://127.0.0.1:8800/admin 的登錄框。

- `ADMIN_KEY`：你自己用，登錄管理台、審批、發布。
- `OP_KEY`：給 agent 用。**不要把 ADMIN_KEY 給 agent。**
- `VIEW_KEY`：只讀。

`keys.txt` 已設成只有你這個 Windows 賬號能讀。不要把它發給別人，也不要提交到 git（`.gitignore` 已排除）。

## 4. 配置

**允許 agent 打開哪些網站在管理台裡設置**（管理台 → 系統 → 允許訪問的網站），保存後立即生效，不用重啟。默認不限制公網網站；
公司內網的系統要加到列表裡才能訪問。詳見 [管理台使用手冊](admin-console.md)「系統」一節。

其他配置用記事本編輯項目文件夾裡的 `config.env`（第一次啟動時由 `config.env.example` 生成，不進 git），保存後重新雙擊 `scripts\windows\install-and-start.bat` 生效。完整的配置項見
docs/operations.md 第 2 節。兩個 Windows 上常用的：

| 配置 | 用途 |
| --- | --- |
| `WM_PORT=8801` | 8800 端口被別的程序佔用時換一個 |
| `WM_CHROME=C:\路徑\chrome.exe` | 瀏覽器裝在非標準位置時指定它 |

## 5. 停止、試用、測試

| 要做的事 | 雙擊 |
| --- | --- |
| 停止服務 | `scripts\windows\stop.bat` |
| 跑一遍演示（登錄演示站 → 申請退款 → 停在審批） | `scripts\windows\demo.bat`，然後到管理台「審批」裡看 |
| 跑全部測試 | `scripts\windows\run-tests.bat` |
| 更新到新版本（用 git 取得代碼時） | `scripts\windows\update.bat`：拉取最新代碼、重裝依賴、重啟；數據、key 和 `config.env` 不動 |

停止在 Windows 上是直接結束進程（沒有優雅關閉）：數據不會損壞，但正在進行的運行會被標記為失敗，重新運行即可。

## 6. 驗證這台電腦上的安裝

雙擊 `scripts\windows\run-tests.bat`，大約 5 分鐘。它用獨立的端口和臨時數據目錄，不影響正在運行的服務。結束時最後幾行應該是：

```
== all stages passed
== finished with exit code 0 (0 = all passed). Full output: test-report.log
```

如果不是，請把項目文件夾裡的 `test-report.log` 發給開發者。

## 7. 和 macOS / Linux 的差別

- 啟動、停止用 `windows\` 裡的 `.bat`；macOS 用項目根目錄的 `.command`。兩邊讀同一個 `config.env`，數據目錄格式相同。
- 敏感文件（`keys.txt`、密鑰庫的 `wm_data\secret.key`、保存的登錄狀態）用 Windows 的訪問控制列表限制為只有當前賬號可讀，
  相當於 macOS / Linux 上的 600 權限。
- 時區數據來自 `tzdata` 這個依賴（Windows 沒有系統自帶的時區庫），安裝時自動裝上。
- 團隊共用的服務器仍然建議用 Linux（見 [服務器安裝手冊](install-server.md)）。Windows 服務器上可以這樣跑，但沒有做成
  Windows 服務，不會開機自啟，也沒有 HTTPS；需要的話要自己用「工作排程器」和反向代理配。

## 8. 排錯

| 現象 | 原因與處理 |
| --- | --- |
| 窗口一閃就關了 | 在文件夾地址欄輸入 `cmd` 回車，然後運行 `scripts\windows\install-and-start.bat`，就能看到報錯 |
| `== FAILED`，上面有 pip 的網絡錯誤 | 訪問不了 pypi.org。公司網絡需要代理時，先在同一個窗口執行 `set HTTPS_PROXY=http://代理地址:端口` 再運行腳本 |
| 安裝 uv 失敗 | 公司電腦可能禁止 PowerShell 下載。自己從 python.org 安裝 Python 3.12（勾選「Add python.exe to PATH」），再運行腳本 |
| `端口 8800 被別的程序佔用` | 在 `config.env` 裡加一行 `WM_PORT=8801`，管理台地址相應變成 `:8801` |
| `服務沒有啟動成功` | 提示下面就是 `server.log` 的最後幾行，按裡面的報錯處理；也可以把 `server.log` 發給開發者 |
| 管理台能打開，但 agent 打不開任何頁面 | 看報錯：提到 `WM_ALLOWED_HOSTS` 或 `private/internal` 的，到管理台「系統 → 允許訪問的網站」把目標加上；否則可能是安全軟件攔截了 Python 啟動瀏覽器 |
| 殺毒軟件攔截或隔離了 `.venv` 裡的文件 | 把項目文件夾加入排除列表後，刪掉 `.venv` 文件夾重新運行安裝腳本 |
| 想徹底重裝 | 先 `scripts\windows\stop.bat`，然後刪除 `.venv`。要連數據一起清掉，再刪除 `wm_data` 和 `keys.txt`（**不可恢復**） |
