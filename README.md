# Tixtar

Tixtar 是演出探索與個人行程管理平台。可以搜尋演出、追蹤藝人和主辦方、管理票夾與行事曆、交流票券，並把參加紀錄整理成年度回顧。

- [正式網站](https://tixtar-demo.ltnovte23.app/)
- [從 GitHub 下載 main 分支 ZIP](https://github.com/ltnovte23/tixtar/archive/refs/heads/main.zip)
- [GitHub Actions 建置與測試](https://github.com/ltnovte23/tixtar/actions)
- [Docker 實測步驟與結果](#docker-實測步驟與結果)

## 期末展示與驗收

先在正式網站開啟「探索活動」及「公開行事曆」查看現有內容。票券交流、新增、移除、照片及 CSV 等功能需要登入，可使用自己的正式站帳號，或在本機啟動以下展示模式。

| 專題項目 | 已實作的內容與驗收方式 |
| --- | --- |
| Django 與資料庫 | 帳號、活動、清單、票券、參加紀錄與私人相簿。資料表由 Django migrations 建立。 |
| AJAX 與 Redis | 「探索活動」、「我的行程」與票券等列表可搜尋、分頁，局部更新畫面。Docker 模式使用 Redis 快取，更新清單或演出後會讓相關快取失效。 |
| 登入與郵件 | 電子郵件驗證、更正填錯的信箱、密碼重設及 Google 登入。本機的驗證碼和重設連結在啟動網站的終端機顯示，正式站使用 Resend 寄信。 |
| 行事曆及個人管理 | 可設定參加狀態、同步票夾與行事曆、匯出 ICS、收藏清單並追蹤藝人或主辦方。 |
| 票券交流 | 原價讓票、換票、求票。可搜尋刊登，從公開活動挑選節目與場地，並刪除自己的刊登。 |
| 私人圖片與 CSV | 在「回憶相簿」上傳 JPG、PNG 或 WebP，可下載重新編碼的 JPG；Docker 模式由 Celery Worker 背景匯出 CSV，有設定時私人圖片可存至 Cloudflare R2。 |
| 排程與部署 | Docker Compose 包含 PostgreSQL、Redis、Gunicorn、Celery Worker 與 Beat。正式站的郵件提醒由 Cloudflare Cron 觸發。GitHub Actions 檢查 Django、遷移與靜態檔，並執行測試。 |

### 老師下載後的本機展示

安裝 [uv](https://docs.astral.sh/uv/getting-started/installation/)，將 ZIP 解壓縮後進入有 `manage.py` 的資料夾，也可用 `git clone https://github.com/ltnovte23/tixtar.git`。首次安裝需網路下載 Python 與套件。

Windows PowerShell

```powershell
uv sync --locked
$env:PYTHON_DOTENV_DISABLED = "1"
$env:DJANGO_SECRET_KEY = uv run --no-sync python -c "import secrets; print(secrets.token_urlsafe(48))"
uv run --no-sync python manage.py migrate --settings=config.settings.demo
uv run --no-sync python manage.py seed_demo --settings=config.settings.demo
uv run --no-sync python manage.py runserver 127.0.0.1:8000 --settings=config.settings.demo
```

macOS 或 Linux

```sh
uv sync --locked
export PYTHON_DOTENV_DISABLED=1
export DJANGO_SECRET_KEY="$(uv run --no-sync python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uv run --no-sync python manage.py migrate --settings=config.settings.demo
uv run --no-sync python manage.py seed_demo --settings=config.settings.demo
uv run --no-sync python manage.py runserver 127.0.0.1:8000 --settings=config.settings.demo
```

開啟 [本機 Tixtar](http://127.0.0.1:8000/)，以 `tixtar-demo` 和第一次執行 `seed_demo` 時顯示的隨機密碼登入。如果忘了密碼，可執行 `uv run --no-sync python manage.py changepassword tixtar-demo --settings=config.settings.demo`。在 `demo.sqlite3` 中會有三筆假活動、一個公開清單、一筆參加紀錄和一筆示範刊登，可在探索及票券交流搜尋「展示」。

本機展示只需 SQLite，照片與匯出檔存在本機，驗證及重設郵件顯示在終端機。要驗收 Redis、Worker 與 Beat，使用下方 Docker 展示環境。Google OAuth、實際寄信和 Cloudflare R2 需要個別設定服務憑證。Docker 映像可依 GitHub 內的 Dockerfile 自行建置，從 GHCR 直接下載則需要套件讀取權限。

GitHub 包含 Django 原始碼、網頁模板、CSS 和 JavaScript、資料庫遷移、展示資料指令、套件鎖定檔、Docker 設定、測試與操作說明。正式站的活動資料庫、會員帳號、私人照片、實際刊登、備份及密鑰保留於各自的服務。

## 登入後的使用流程

1. 在 `/tixtar/` 進入「探索活動」，用城市、國家、類型、日期、票價或售票狀態篩選。活動由系統按時間分區，尚未填日期的演出另列。熱門演出依收藏人數排序。
2. 建立活動只須填名稱。公開活動的藝人和主辦方會進入名錄，多個名稱用「、」分隔。手動按「＋ 新增」會立即公開該名稱。私人場次若不想共用名稱，請直接填字。重複場次可開啟原活動比對，確認是不同場次才繼續。
3. 點海報查看詳情、票價、座位圖、交通和應援。按愛心收藏，或選擇購票與參加狀態。收藏和狀態屬於個人，只有建立者能透過前台編輯、刪除自己的活動。沒有建立者的舊活動由管理員維護。
4. 在「藝人與主辦方」按名稱及別名查詢，從介紹頁追蹤和訂閱新演出。照片、別名、粉絲名稱、社群及介紹資料需由管理員補充。管理後台可處理回報、下架或恢復活動。合併名稱前請備份，合併會保留最早建立的主資料，將其他名稱加到別名，並轉移追蹤與演出關聯。
5. `/tixtar/calendar/` 會前往探索頁的公開行事曆。`/tixtar/calendar/mine/` 提供私人月、週、清單模式及 .ics 下載。活動詳情可前往 Google Calendar 新增單場，沒有結束時間時暫估兩小時。Google 連結會帶入活動名稱、場地和日期，使用私人場次時請留意。時間均以台北時區呈現。
6. 在活動詳情勾選提醒並儲存，全部清空再儲存即取消。提醒涵蓋開賣、演出、自訂時間、取票、資訊更新和追蹤通知。每週摘要另在行事曆訂閱，週一上午九點寄送。正式站由 Cloudflare Cron 觸發；Docker 展示使用單一 Celery Beat 和 Worker。實際寄信需有效的 Resend 設定及已驗證的主要信箱。停機超過 15 分鐘可能略過逾時提醒。
7. 新增參加紀錄可填心得、評分、歌單、同行朋友與費用。從清單或年度回顧點紀錄可以修改。私人相簿 `/files/` 可上傳票根、座位視角等照片，按年份、藝人和演出整理。匯出 CSV 包含私人消費欄位。
8. `/tixtar/recap/` 可切換年度、設定台幣預算、下載或分享回顧圖片。統計依參加紀錄的日期計算，花費含預訂，參加數只算截至今天的紀錄並排除未能參加。僅切換卡片狀態不會自動建立含消費明細的紀錄。分享前請確認最常見藝人的名稱可否公開。瀏覽器不支援系統分享時改用下載。

## 選擇 Docker 執行模式

Dockerfile 使用 Python 3.13，在 dependencies 階段用 uv.lock 安裝套件，再將虛擬環境複製至 runtime。兩種模式都以一般使用者執行，啟動網站時先跑 migrate、設定 Site 和 collectstatic。請在專案根目錄執行下列指令。

### 開發與單容器教學

準備含 DJANGO_SECRET_KEY 的 .env。開發環境使用 Django runserver，僅綁定 [localhost:18001](http://localhost:18001/)。它會讀取 .env 的 R2 和 Resend 設定，實際上傳和寄信會使用對應服務。請勿將 DEBUG 開發站接到公開 Tunnel。

```powershell
docker compose -f compose.dev.yml up -d --build --wait
docker compose -f compose.dev.yml ps
docker compose -f compose.dev.yml logs -f web
```

按 Ctrl+C 退出日誌。開發站會以唯讀方式掛載 apps、config、templates 與 manage.py。修改 Python 程式後自動重載，修改模板與靜態檔後重新整理瀏覽器。變更套件、Dockerfile 或啟動腳本後請重新建置。SQLite 和 CSV 位於獨立的 devdata 資料卷，未設定 R2 時照片存入 devmedia。開發站在同一程序執行 CSV 任務，不啟動額外的 Worker 或 Beat。測試背景排程請使用下方正式模式。

```powershell
docker compose -f compose.dev.yml down
```

也可以單獨建置教學映像。直接 docker run 不掛載原始碼，以下範例使用暫存資料，停止後會清除容器。

```powershell
docker build --target development -t tixtar:dev .
docker run --rm -p 127.0.0.1:18001:8000 tixtar:dev sh -c 'export DJANGO_SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))"); exec sh docker/web.sh development'
```

### 正式模式

預設建置目標 production 使用 Gunicorn。Web、Worker 和 Beat 共用同一映像，只有 Web 執行網站初始化。課堂展示的資料庫、快取、權杖、連接埠與操作指令見下方 Docker 展示環境。

## 私人圖片、CSV 和容器展示

登入後在「我的行程」選擇「私人圖片與 CSV 匯出」，或開啟 `/files/`。每位會員可保存多張私人照片。新增參加紀錄時可一併上傳，也可以從私人圖片上傳後指定演出或自己的參加紀錄。既有圖片沿用原本的儲存鍵，無須搬移。圖片經過格式檢查、縮圖和 JPEG 重新編碼。CSV 只匯出該會員名下清單的參加紀錄，由 Celery Worker 建立，下載時再次檢查會員身分。

本機照片放在 media，匯出檔放在 private。兩者都不經 WhiteNoise 公開。R2 可在 .env 設定 R2_ACCOUNT_ID、R2_BUCKET_NAME、R2_ACCESS_KEY_ID、R2_SECRET_ACCESS_KEY，請使用私有 bucket 和該 bucket 專用讀寫權限。四項都留空時使用本機，部分設定則會報錯。重新啟動後新照片寫入 R2，讀取時產生 60 秒簽名網址，勿分享。舊照片仍從原儲存位置讀取，不會自動搬移。手動測試可執行 `uv run python upload_file_to_r2.py "照片路徑"`，會在 manual-uploads 新增物件。

### Docker 展示環境

展示照片下載時，登入後前往 `/files/`，上傳演出照片，再按「下載 JPG」。下載檔為處理後的 `tixtar-show.jpg`。本機照片由 Django 傳送，R2 照片經會員驗證後導向短效簽名網址。從相簿按「選擇或更改場次」可以重新連結照片。

Docker 使用獨立的新 PostgreSQL，未複製 SQLite、Google SocialApp、會員或媒體檔。請保管 .env 和 .env.docker，切勿提交或公開完整 compose config。僅首次且沒有舊 volume 時才執行 `python docker/init_env.py`，本機已產生，無須重跑。如果既有 volume 缺少原密碼請還原原設定。

先啟動 Docker Desktop，在專案根目錄使用 PowerShell。Compose 預設讀取 `compose.yml`。全新安裝才需要以下兩行，填妥 .env 後再啟動。既有環境請保留兩份設定檔。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python docker/init_env.py
```

在 .env 設定 `DJANGO_ALLOWED_HOSTS=tixtar-demo.ltnovte23.app` 和 `DJANGO_CSRF_TRUSTED_ORIGINS=https://tixtar-demo.ltnovte23.app`。Compose 會加入 localhost，並讓 Django 依可信代理的 X-Forwarded-Proto 判斷 HTTPS。請保留網站的回環位址綁定。

依展示階段分別執行下列指令。建立管理員只需一次，最後一行用於展示結束。

```powershell
docker compose --env-file .env --env-file .env.docker config --quiet
docker compose --env-file .env --env-file .env.docker up -d --build --wait
docker compose --env-file .env --env-file .env.docker ps
docker compose --env-file .env --env-file .env.docker logs --tail 30 worker beat
docker compose --env-file .env --env-file .env.docker exec web python manage.py createsuperuser
docker compose --env-file .env --env-file .env.docker down
```

本機瀏覽器使用 http://localhost:18000/ 。只在本機開放這個連接埠，公開主機仍強制 HTTPS。PostgreSQL、Redis、圖片和私有 CSV 各用獨立 volume。一般 down 會保留資料，**down -v 會刪除 volume 資料**。更新設定後重跑 up。Web 等候 PostgreSQL 和 Redis，再依序遷移、設定預設 Site、蒐集靜態檔、啟動 Gunicorn。Worker、單一 Beat 與選用的 Tunnel 等待 Web 健康檢查成功。

### Docker 實測步驟與結果

從 GitHub 下載或 clone 後，啟動 Docker Desktop 或 Docker Engine，依照上方「Docker 展示環境」使用 `compose.yml` 建立 `.env.docker` 並啟動。使用 macOS 或 Linux 時，可以執行 `test -f .env || cp .env.example .env` 和 `python3 docker/init_env.py` 取代 PowerShell 的首次設定指令。Docker 指令相同。開始驗證前先確認以下設定。

- **R2 照片**需要在 `.env` 填入 `R2_ACCOUNT_ID`、`R2_BUCKET_NAME`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`。使用有讀寫權限的私有測試 bucket。四項留空時，照片會走本機儲存流程。
- **提醒寄信**需要在 `.env` 填入 `RESEND_API_KEY` 和 `RESEND_FROM_EMAIL`，寄件地址須符合 Resend 的網域驗證及寄送限制。請使用自己能收信的地址，完成註冊驗證並以該地址為主要信箱。R2 與 Resend 憑證由驗證者自行提供。
- **Redis、CSV 與 Beat 啟動檢查**可使用 Compose 內建的 PostgreSQL 和 Redis。保持預設單一 Beat。驗收可全程使用本機，Compose 啟動時使用預設服務即可。

```sh
docker compose --env-file .env --env-file .env.docker ps
docker compose --env-file .env --env-file .env.docker exec web python -m docker.check_demo
docker compose --env-file .env --env-file .env.docker exec redis redis-cli ping
```

預期 Web、PostgreSQL、Redis、Worker 和 Beat 都顯示 `healthy`。檢查程式應顯示 `PostgreSQL and Redis OK` 和 `Beat schedules registered`，Redis 應回應 `PONG`。

開啟 [本機 Tixtar](http://localhost:18000/) 並登入。若尚未設定 Resend，仍可在全新、僅本機使用的 Docker 資料庫建立測試會員，驗證 Redis 與 CSV。先進入 Django shell。

```sh
docker compose --env-file .env --env-file .env.docker exec web python manage.py shell
```

在 shell 內依序貼上以下程式。這會建立普通會員 `docker-review` 並顯示一次隨機密碼。如果帳號已存在，請改用原密碼，或用 `python manage.py changepassword docker-review` 在 Web 容器中重設。

```python
from secrets import token_urlsafe
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
password = token_urlsafe(18)
user = get_user_model().objects.create_user("docker-review", "docker-review@example.invalid", password)
EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
print(password)
exit()
```

登入後，先建立一個測試清單和一場私人測試演出，再從清單的「新增參加紀錄」選擇該演出並填入一筆金額，供 CSV 檢查。實際寄信時，請登入用真實信箱完成註冊驗證的帳號。

1. **R2 照片上傳與下載**

   到 [回憶相簿](http://localhost:18000/files/) 選一張測試 PNG，按「上傳並選擇場次」，儲存後按「下載 JPG」。在 R2 後台確認 `members/` 下新增了 JPEG，也可在瀏覽器開發工具的網路面板確認下載請求轉向 R2 的短效簽名網址。開啟下載的 `tixtar-show.jpg` 核對圖片。如果有第二個測試帳號，登入該帳號後開啟站內的照片下載路徑，應回傳 404。最後在相簿刪除測試照片，確認 R2 物件也一併移除。
2. **Redis 列表快取**

   開啟「我的行程」或在登入的瀏覽器開啟 [我的清單資料](http://localhost:18000/tixtar/api/lists/)。執行以下指令應看到清單頁的快取鍵。回到網站修改並儲存測試清單的名稱，立刻重新開啟清單，應顯示新名稱。

   ```sh
   docker compose --env-file .env --env-file .env.docker exec redis redis-cli -n 1 --scan --pattern '*overview:*:lists:*'
   ```
3. **Celery Worker 匯出 CSV**

   在 [回憶相簿](http://localhost:18000/files/) 的「匯出參加紀錄」區塊按「產生 CSV」，完成後按「下載 CSV」。開啟 `tixtar.csv` 檢查活動名稱、日期、金額及合計。以下 Worker 日誌應顯示 `apps.core.tasks.export_records` 已接收並成功執行。有第二個測試帳號時，可先用該帳號建立一筆不同名稱的參加紀錄，再核對第一個帳號的 CSV。
4. **Celery Beat 提醒寄信**

   開啟私人測試演出的詳情，在「電子郵件提醒」填入依台北時間往後 2 至 3 分鐘的「自訂提醒」，按「儲存提醒」。到期後等候下一次每分鐘排程，核對 Beat 出現 `Sending due task tixtar-reminders`、Worker 成功執行 `apps.tixtar.tasks.dispatch_reminders`，並確認信箱收到一封「Tixtar ｜ 自訂提醒」，信內的演出名稱應和測試活動一致。驗證完成後可清空提醒欄位並再次儲存。

```sh
docker compose --env-file .env --env-file .env.docker logs --since 10m worker beat
```

#### 2026 年 12 月 31 日實測紀錄

本次使用獨立的 Docker Compose 專案，透過應用程式的網站端點和實際的 Cloudflare R2、Resend 服務驗證。

| 項目 | 實測結果 |
| --- | --- |
| Cloudflare R2 | PNG 成功上傳至私有 bucket，可透過短效簽名網址下載 JPEG。第二個帳號存取站內下載路徑時收到 404，測試物件已刪除。 |
| Redis | 清單 API 成功寫入快取，修改清單使舊快取失效，下一次查詢立即顯示新名稱。 |
| Celery Worker | Worker 完成排入 Redis 佇列的 CSV 匯出，檔案可下載，內容只有登入會員名下的參加紀錄。 |
| Celery Beat 與 Resend | Beat 派送到期提醒，Worker 成功處理。約台北時間 23:27，Gmail 收件匣收到一封含測試演出名稱的自訂提醒。 |

### 驗證啟動順序

課堂版 Beat 使用 django-celery-beat 的 DatabaseScheduler，將排程保存在 PostgreSQL。不要同時在 Windows 啟動另一個連到相同佇列的 Beat。啟動後依序執行下列檢查。第一行會在容器內以公開主機名稱和 HTTPS 代理標頭檢查首頁、登入、CSS、Site、Google 設定數量、PostgreSQL、Redis 讀寫和 Beat 排程。第二行檢查 Worker 回應。最後兩行用來核對排程是否確實執行，以及外部 HTTPS 是否可用。

```powershell
docker compose --env-file .env --env-file .env.docker exec web python -m docker.check_demo
docker compose --env-file .env --env-file .env.docker exec worker celery -A config inspect ping
docker compose --env-file .env --env-file .env.docker logs --since 2m worker | Select-String 'heartbeat completed'
curl.exe --max-time 15 -sS -o NUL -w "%{http_code}" https://tixtar-demo.ltnovte23.app/
```

PostgreSQL 和 Redis 可並行啟動。Web 在兩者健康後執行 `docker/web.sh`，每次啟動依序執行 migrate、設定 Site、collectstatic，全部成功後才執行 Gunicorn。Worker 與 Beat 同時等待資料庫、Redis 和 Web 健康。Worker 停止時最多有一分鐘完成手上的工作。

建置完成後執行 `python scripts/check_compose_gates.py`。測試用獨立專案和暫存資料庫先驗證正常啟動、網站回應及單一 Beat，再分別模擬 migrate、collectstatic 失敗，檢查 Web 結束且 Worker、Beat、Tunnel 均未啟動。測試不連接公開 Tunnel。

健康條件控制 Compose 啟動順序。單獨重啟 Web 時，已執行的 Worker、Beat 不會自動停止。若要完整重跑啟動流程，請先建置成功再停止舊服務，使用相同 profile 執行 down 和 up，保留資料卷。

用 `docker compose --env-file .env --env-file .env.docker exec redis redis-cli ping` 確認 PONG。資料庫健康檢查會以應用程式帳號實際執行 SELECT 1。登入後於 /files/ 匯出 CSV，待完成後下載並核對內容。執行一般 down 再 up，重新登入確認原紀錄和下載仍在。舊環境的 private 和 media 並未複製到 Docker volume，搬移前需一併核對所屬會員與檔案鍵。

### 切換 Cloudflare 前

先核對 Windows 服務與容器使用的來源位置。路徑留空，公開端使用 HTTPS，來源使用 HTTP。若尚未準備好容器用的權杖，繼續使用 Windows 服務。啟用容器 Tunnel 後，使用以下命令管理整套服務。請只在展示結束時執行最後一行。

```powershell
docker compose --env-file .env --env-file .env.docker --profile tunnel up -d --build --wait
docker compose --env-file .env --env-file .env.docker --profile tunnel ps
docker compose --env-file .env --env-file .env.docker --profile tunnel down
```

預設不啟動 Tunnel。若保留 Windows cloudflared，可將公開路由指向 http://127.0.0.1:18000 。若改用容器，請使用獨立 Tunnel 或先停用舊連接器，避免同一 Tunnel 混用不同來源。將新 TUNNEL_TOKEN 存在 .env，Cloudflare 路由設 tixtar-demo.ltnovte23.app → http://web:8000，再執行 `docker compose --env-file .env --env-file .env.docker --profile tunnel up -d --wait`。停止時同樣加上 --profile tunnel。不要使用曾公開的權杖。

Google 登入需在新後台將 Google SocialApp 綁定 Tixtar Site，並在 Google Cloud 設定 https://tixtar-demo.ltnovte23.app/accounts/google/login/callback/ 。未設定時仍可使用帳密登入。啟用公開路由前請先核對寄件人和註冊驗證。

## Celery、Beat 與註冊驗證

在專案根目錄執行 `uv sync --locked`、`uv run manage.py migrate`。本機已使用 Memurai 時，先以 `memurai-cli ping` 確認回應 PONG，無須再啟動 Docker。快取、工作佇列與執行結果預設分別使用 Redis DB 1、2、3。

Windows 另開兩個 PowerShell 視窗，各執行一行，原有 Django 網站也需保持執行。

```powershell
uv run celery -A config worker --pool=solo --loglevel=INFO
uv run celery -A config beat --loglevel=INFO
```

同一資料庫只啟動一個 Beat。管理後台的 Periodic Tasks 可調整 tixtar-daily-heartbeat，預設台北時間每天 09:00 寫入 Worker 日誌，不寄信。停止時按 Ctrl+C。排程以資料庫為準。

### Resend

在 Resend 完成寄件網域驗證後，於本機 .env 設定 RESEND_API_KEY 及 RESEND_FROM_EMAIL（例如 Tixtar <noreply@example.com>，請換成已驗證網域）。不要提交金鑰。可用 `uv run manage.py test_resend 自己的信箱` 透過 HTTP API 寄送一封真實測試信。

所有 Django 郵件由 Resend HTTP API 寄送。請先設定 RESEND_API_KEY、RESEND_FROM_EMAIL 並重啟 Django。缺少設定時會顯示寄信錯誤，驗證仍為必填。新會員及尚未驗證信箱的舊會員需通過 allauth 驗證。六位數驗證碼有效 10 分鐘，可嘗試 3 次、重寄 2 次。

## AJAX 列表與 Redis

登入後，行程與演出分別從 `/tixtar/api/lists/`、`/tixtar/api/events/` 取得每頁最多 9 筆的 JSON。兩者接受 `page` 和搜尋字串 `q`。桌面列表每列 3 張，窄螢幕自動減少欄數。行事曆清單同樣每頁 9 筆，月曆與週曆保留完整日期範圍。

開發環境預設使用單一程序的記憶體快取。多程序執行時，請讓同一環境的所有程序連到同一個 Redis，並讓各環境使用不同的資料庫。

1. 若未使用 Memurai，可在專案根目錄執行 `docker compose -p tixtar-local -f compose.redis.yaml up -d redis`。
2. 執行 `docker compose -p tixtar-local -f compose.redis.yaml exec redis redis-cli ping`，確認回傳 `PONG`。
3. 在本機 .env 加入以下設定，重新啟動 Django。若 Redis 有啟用驗證，另設定 REDIS_USERNAME、REDIS_PASSWORD。

```dotenv
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=1
```

執行 `uv run manage.py shell`，確認結果顯示 RedisCache 和 ok。

```python
from django.core.cache import caches
c = caches["overview"]
print(type(c).__name__)
c.set("demo", "ok", timeout=60)
print(c.get("demo"))
```

列表快取有效期為 60 秒。清單或演出儲存、刪除後，交易提交時會讓相關頁面失效。批次更新若繞過 Django 模型訊號，需要另外清除對應版本。Redis 故障時直接讀取資料庫，若失效通知未送達，服務恢復後可能在原有效期內讀到舊結果。

## Cloudflare Tunnel 臨時展示

先執行 `uv run manage.py collectstatic --noinput`。在 Cloudflare 將自己的子網域連到 `http://127.0.0.1:8000`。請替換下列範例網域。只有在來源伺服器限定本機存取且受信任的代理會覆寫 X-Forwarded-Proto 時才啟用代理設定。

```dotenv
DJANGO_ALLOWED_HOSTS=demo.example.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://demo.example.com
DJANGO_TRUST_PROXY=1
```

代理模式會關閉開發除錯畫面。以 `uv run manage.py runserver 127.0.0.1:8000` 重新啟動。使用 Google 登入時，在 Google OAuth 用戶端另加 `https://demo.example.com/accounts/google/login/callback/`，保留本機回呼網址。確認登入、建立清單、搜尋與翻頁正常。展示完畢請停用 Tunnel、移除上述三個變數並重啟伺服器。
