# webmodel 服務器安裝手冊（團隊共用）

對應 webmodel 4.0 · 2026-12-11

> **先讀這一段。** 這份手冊是按項目裡的 `Dockerfile`、`docker-compose.yml` 和 `deploy/` 下的文件寫的，
> 但**還沒有在一台真實的服務器上完整走過一遍**（開發環境沒有 Docker，也沒有可用的服務器）。
> 第一次安裝請預留排錯時間，把遇到的問題記下來，再回頭修這份手冊。本機（macOS）的安裝是實測過的，見
> [本機部署與使用教程](install-macos.md)。

裝好之後，團隊成員用瀏覽器打開 `https://你的域名/admin` 使用管理台（見 [管理台使用手冊](admin-console.md)），
agent 通過 `https://你的域名/mcp` 或 REST 接口接入（見docs/agent-integration.md）。

## 1. 準備

| 項目 | 要求 |
| --- | --- |
| 服務器 | Linux x86_64 或 arm64；4 GB 內存起（每個瀏覽器會話約 150–300 MB，默認最多 8 個並發）；2–4 核；20 GB 磁盤 |
| 網絡 | 能訪問要自動化的業務系統。最好放在**只能**訪問這些系統的網段裡 |
| 域名和證書 | 一個內部域名，例如 `webmodel.mycorp.com`。服務本身只提供 HTTP，必須在前面放 TLS 反向代理 |
| 軟件 | 方式 A：Docker 24+ 和 docker compose。方式 B：Python 3.10+（建議 3.12） |
| 單節點 | 同一份數據只能有一個服務進程；瀏覽器會話在內存裡，不能多實例負載均衡 |

在服務器上取得代碼：`git clone https://github.com/yunbaozhou/webmodel`（以後升級用 `git pull`）。
管理台已經構建好放在 `webmodel/console/` 裡，服務器上不需要 Node。

## 2. 決定配置

無論哪種方式，都要先定下面幾項（完整列表見 docs/operations.md 第 2 節）：

| 變量 | 怎麼填 |
| --- | --- |
| `WM_ALLOWED_HOSTS` | agent 可以打開的系統，逗號分隔，可帶端口：`erp.mycorp.com,oa.mycorp.com:8443`。設了它，服務啟動時就只允許這些網站（團隊服務器建議這樣）。之後增減網站在管理台「系統 → 允許訪問的網站」裡改，立即生效，不用重啟；在管理台保存過之後以管理台為準 |
| `WM_SECRET_KEY` | 密鑰庫的加密 key。生成一次：`python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`。**抄一份放到服務器之外**；丟了密鑰庫就解不開 |
| `WM_TZ` | 定時任務的時區，例如 `Asia/Shanghai`、`Asia/Jakarta` |
| `WM_SUBRESOURCE_POLICY` | 內部系統用 `strict`（默認）。只有要訪問依賴公網 CDN 的網站時才用 `public` |
| `WM_APPROVAL_MODE` | `risky`（默認：刪除、支付、提交等要審批）或 `writes`（所有提交類操作都要審批；系統裡有很多只有圖標的按鈕時用這個） |
| `WM_WEBHOOK_URL` | 可選：飛書 / 釘釘 / 企業微信機器人地址，有審批申請、運行失敗時通知 |
| `WM_UPSTREAM_PROXY` | 可選：服務器要經公司代理才能訪問目標系統時填，如 `http://proxy.corp:3128` |

## 3A. 用 Docker 安裝

在項目目錄裡：

```bash
# 1. 寫配置（docker compose 會讀同目錄的 .env）
cat > .env <<'ENV'
WM_ALLOWED_HOSTS=erp.mycorp.com,oa.mycorp.com
WM_SECRET_KEY=上一步生成的 key
WM_TZ=Asia/Shanghai
ENV
chmod 600 .env

# 2. 數據目錄：容器裡的服務以 uid 10001 運行，必須能寫它
mkdir -p wm_data && sudo chown 10001 wm_data

# 3. 構建鏡像（會下載 Chromium 和系統依賴，幾分鐘）
docker compose build

# 4. 創建用戶。每條命令最後一行打印 API key，只顯示這一次，請當場保存
docker compose run --rm webmodel webmodel user add 張三 --role admin
docker compose run --rm webmodel webmodel user add 李四 --role admin        # 審批需要申請人以外的管理員
docker compose run --rm webmodel webmodel user add dify-agent --role operator

# 5. 啟動
docker compose up -d
curl -s http://127.0.0.1:8800/health      # 期望看到 "ok": true, "browser": true, "egress_proxy": true
```

數據在項目目錄的 `wm_data/`（掛載到容器的 `/data`）。compose 文件只把 8800 端口綁定在本機 `127.0.0.1`，對外訪問由第 4 步的反向代理提供。

## 3B. 不用 Docker（systemd）

```bash
sudo useradd --system --home /srv/webmodel --shell /usr/sbin/nologin webmodel
sudo mkdir -p /srv/webmodel/data && sudo cp -r <項目目錄> /srv/webmodel/app && sudo chown -R webmodel /srv/webmodel

sudo -u webmodel python3 -m venv /srv/webmodel/venv
sudo -u webmodel /srv/webmodel/venv/bin/pip install /srv/webmodel/app
sudo /srv/webmodel/venv/bin/playwright install-deps chromium      # 瀏覽器需要的系統庫（要 root）
sudo -u webmodel /srv/webmodel/venv/bin/playwright install chromium

sudo cp /srv/webmodel/app/deploy/webmodel.env.example /etc/webmodel.env
sudo chmod 600 /etc/webmodel.env && sudo nano /etc/webmodel.env    # 填第 2 節的配置

# 創建用戶（數據目錄要和服務用的是同一個）。最後一行打印 API key，只顯示這一次
sudo -u webmodel env WM_DATA=/srv/webmodel/data /srv/webmodel/venv/bin/webmodel user add 張三 --role admin
# 同樣再建第二個 admin 和 agent 用的 operator

sudo cp /srv/webmodel/app/deploy/webmodel.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now webmodel
systemctl status webmodel && curl -s http://127.0.0.1:8800/health
```

`deploy/webmodel.service` 讓服務只監聽 `127.0.0.1:8800`，以專用賬號運行，文件系統除數據目錄外只讀。
日誌用 `journalctl -u webmodel -f` 看（JSON，每行一條）。

## 4. 反向代理和 HTTPS

用 Caddy 最省事（自動申請和續期證書）。把 `deploy/Caddyfile` 裡的域名改成你的，然後：

```bash
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

用 nginx 也可以，注意兩點：管理台的實時更新（`/v1/events`）和 MCP（`/mcp`）是長連接流，必須關閉緩衝
（`proxy_buffering off; proxy_read_timeout 1h;`）；上傳文件最大 50 MB（`client_max_body_size 60m;`）。

如果只在內網使用、沒有公網域名，請用內部 CA 的證書；不要讓 API key 在明文 HTTP 上傳輸。

## 5. 裝好之後檢查

1. 瀏覽器打開 `https://你的域名/admin`，用 admin key 登錄，左下角的點是綠色（實時連接正常）。
2. 「系統」頁：瀏覽器「正常」、出口代理「已啟用」，「允許訪問的網站」是你填的那些。
3. 用 operator key 打開一個白名單裡的頁面，確認能拿到頁面模型：
   ```bash
   curl -s https://你的域名/v1/open_session -H "Authorization: Bearer <operator key>" \
     -H 'Content-Type: application/json' -d '{"url":"https://erp.mycorp.com/"}'
   ```
   再試一個不在白名單裡的地址，應該返回 403 `not in WM_ALLOWED_HOSTS`。
4. 管理台「會話」裡能看到剛才的會話和實時畫面；關掉它。
5. 做一次備份並確認文件生成（下一節）。

## 6. 備份、恢復、升級

```bash
# 備份（服務不用停）。Docker：
docker compose exec webmodel webmodel backup /data/backups     # 文件在 wm_data/backups/，請再複製到別的機器
# systemd：每天自動備份，保留 14 份
sudo mkdir -p /srv/backups/webmodel && sudo chown webmodel /srv/backups/webmodel
echo '0 3 * * * webmodel /srv/webmodel/app/deploy/backup.sh /srv/backups/webmodel' | sudo tee /etc/cron.d/webmodel-backup
```

備份裡有數據庫、登錄狀態、上傳的文件和頁面截圖，**沒有**密鑰庫的 key（`WM_SECRET_KEY`），兩者要分開保管。

- 恢復：停服務 → 把備份解壓到空的數據目錄 → 用原來的 `WM_SECRET_KEY` 啟動。上線前請實際演練一次。
- 升級：備份 → 換成新版本的代碼（Docker 重新 `docker compose build && docker compose up -d`；systemd 重新 `pip install` 後
  `systemctl restart webmodel`）。數據庫在啟動時自動遷移。重啟會中斷正在進行的會話和運行，它們會被標記為失敗，重新運行即可。

## 7. 日常

- 加人：管理台「用戶」→ 創建並生成 key。每人、每個 agent 一個，離職或洩露時「停用」或「更換 key」。
- 加一個要自動化的系統：管理台「系統 → 允許訪問的網站」把域名加進列表，保存即可，不用重啟。
- 監控：`/health`（不用鑑權）給健康檢查；`/metrics`（admin key）給 Prometheus；建議的告警見 docs/operations.md 第 5 節。
- 清理：運行記錄、截圖默認保留 14 天，審計日誌 180 天，自動清理。

## 8. 排錯

| 現象 | 原因與處理 |
| --- | --- |
| 啟動時報 `no API users configured` | 還沒創建用戶，或創建用戶時用的數據目錄和服務不是同一個 |
| `/health` 裡 `browser` 是 false | 瀏覽器沒起來：systemd 方式通常是缺系統庫（重跑 `playwright install-deps chromium`）；Docker 方式檢查 `shm_size` 和內存 |
| 所有頁面都打不開，日誌裡有 `egress blocked` 或 502 | 目標不在白名單，或服務器訪問不到它（需要 `WM_UPSTREAM_PROXY`？防火牆？） |
| 頁面樣式錯亂、腳本不加載 | 目標系統的靜態資源在別的域名上：在管理台「系統 → 允許訪問的網站」把那個域名也加進列表，或（公網網站）把「頁面裡的圖片、樣式和腳本」改成「可以來自任何公網網站」 |
| 管理台能打開但左下角一直是灰點 | 反向代理緩衝了 `/v1/events`，見第 4 節 |
| 密鑰庫報解密失敗 | `WM_SECRET_KEY` 和保存密鑰時用的不是同一個 |
| 中文頁面截圖裡是方框 | 服務器缺中文字體。systemd 方式先確認執行過 `playwright install-deps chromium`，還不行就安裝 `fonts-noto-cjk` |

更多配置項、安全模型和已知限制見 docs/operations.md；當前還沒做的功能（單點登錄、細粒度權限等）見 docs/production-checklist.md 末尾。
