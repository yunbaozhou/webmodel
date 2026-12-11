# 真實網站測試

開發環境訪問不了公網，所以真實網站的測試在能上網的機器上跑：`bridge.py` 起一個隔離的 webmodel 實例
（端口 18900，數據在 `tests/realworld/.run/`，不碰正式服務和它的數據），然後執行放進 `inbox/` 的請求，
把結果寫到 `outbox/`。請求只能用 operator 的 agent 工具；審批和驗證碼接管留給人，在
http://127.0.0.1:18900/admin 用 `.run/keys.env` 裡的 ADMIN_KEY 登錄處理。

- macOS：雙擊項目根目錄的 `tests/realworld/start-bridge.command`。
- 允許訪問的網站寫在 `hosts.txt`。
- 約定：只查詢和取數；預訂流程不提交訂單、不支付、不填真實個人信息；遇到驗證碼只轉人工，不繞過；控制頻率。
- 40 分鐘沒有請求會自動退出；也可以放一個 `{"op": "stop"}` 請求讓它退出。

測試記錄見 `REPORT.md`。
