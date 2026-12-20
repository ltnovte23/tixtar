# Tixtar 搬站與驗收

現有網域可沿用。需另有能持續執行 Docker Compose 的 Linux 主機，例如自備常開設備。網域續約不附 Django 主機。以下只適用新建、空白的目的端，已有服務或資料時先停止並規劃合併。現有單機教學與正式部署指令見 README.md。

## 來源端 Windows

先做一次演練。正式搬移時暫停網站寫入和排程，等待工作完成，再重新備份。保留原 SQLite、media、private 及 R2 物件。從專案根目錄執行以下 PowerShell。

```powershell
$dest = Join-Path backups ("move-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $dest -ErrorAction Stop
Copy-Item db.sqlite3 $dest
.\.venv\Scripts\python.exe -X utf8 manage.py dumpdata --all --natural-foreign --exclude contenttypes --exclude auth.permission --exclude sessions --exclude admin.logentry --exclude django_celery_beat --output "$dest/site.json"
if ($LASTEXITCODE -ne 0) { throw "資料匯出失敗，請停止搬移" }
Copy-Item media $dest -Recurse
if (Test-Path private) { Copy-Item private $dest -Recurse }
Get-FileHash "$dest/site.json"
```

只在 SQLite 已完全停止且沒有待寫入 WAL 時直接複製資料庫，否則請用 SQLite backup API。JSON 包含帳號資料和可能的 OAuth 密鑰，限用加密傳輸、受限目錄，勿提交到 Git 或掛到公開網站。匯出略過登入工作階段、後台歷史及 Beat 排程，另記錄自訂排程，切換前逐一核對。先檢查已安裝的 app，再執行匯出。

## 新主機私下驗證

將目前版本的專案原始碼放到新主機，含 apps/tixtar/photo_credits.json 和 migrations。將上一步的 site.json、media 和 private 安全傳到新主機的受限目錄，以下假設為 /srv/tixtar-import。比對 sha256sum。R2 只需確認原 bucket 權限，勿搬動物件。參考 .env.vps.example 在新主機單獨建立 deploy/.env.vps，權限 600，不覆寫舊檔。設定 APP_IMAGE=tixtar-stage:local、原網域、正式密鑰、資料庫、Redis、R2、Resend 和新的 Tunnel token。保留原登入相關設定，確認 PostgreSQL 連線資料一致。不要同時使用兩個不同來源的 connector 服務同一 Tunnel。

在新主機的專案根目錄執行。先確認沒有同名專案或既有 volume。只在全新環境使用以下流程。

```sh
set -eu
dc() { docker compose --env-file deploy/.env.vps -f deploy/compose.vps.yml -f deploy/compose.stage.yml "$@"; }
dc config --quiet
dc build web
dc up -d --wait db redis
dc run --rm web python manage.py migrate --noinput
dc run --rm web python manage.py shell -c 'from django.contrib.auth import get_user_model; from apps.tixtar.models import Event,EventList; assert not any(m.objects.exists() for m in [get_user_model(),Event,EventList]), "目的端已有資料"'
umask 077
dc exec -T db sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "before-import-$(date +%s).dump"
dc run --rm -T web python manage.py loaddata --format=json - < /srv/tixtar-import/site.json
tar -C /srv/tixtar-import/media -cf - . | dc run --rm -T web tar -C /app/media -xf -
if test -d /srv/tixtar-import/private; then
  tar -C /srv/tixtar-import/private -cf - . | dc run --rm -T web tar -C /app/private -xf -
fi
dc up -d --wait web
dc exec -T web python manage.py check --deploy
dc exec -T web python manage.py shell -c 'from apps.tixtar.models import Event,EventList,Plan,EventRecord; print([(m.__name__, m.objects.count()) for m in [Event,EventList,Plan,EventRecord]])'
dc ps
```

若匯入失敗，勿啟動排程或 Tunnel。比對來源筆數、關聯和檔案雜湊。用 SSH 本機轉送 18000 連接新主機的 127.0.0.1:18000，檢查首頁、登入、探索、靜態資源、頭貼、私人圖片及票根。核對 Django Site、Google OAuth 回呼與 Resend。只在確定原排程已停後執行下列命令，測試新 CSV 的授權下載。

```sh
dc --profile jobs up -d --wait
```

## 最後切換

在 Cloudflare 將 tixtar-demo.ltnovte23.app 的 Published application 指向新 Tunnel 的 HTTP 服務 `http://web:8000`。保留原路由記錄以便回復。不要把 PostgreSQL 或 Redis 對外開放。

```sh
dc --profile jobs --profile public up -d --wait
dc --profile jobs --profile public ps
```

關閉舊電腦後用行動網路驗證 HTTPS、登入、圖片、排程和匯出。若失敗先凍結新站寫入，停用新 Tunnel 和工作程序，核對切換後資料差異，再回復舊路由與舊服務。日後使用相同組合檔及兩個 profile 啟停。一般 down 保留 volume，down -v 會刪除資料。
