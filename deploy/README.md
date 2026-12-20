# Tixtar 第十三週部署手冊

本機教學沿用根目錄的 Compose 和 Dockerfile。VPS 使用獨立的 `tixtar-vps` 專案與具名 volumes。首次啟動會建立空白 PostgreSQL。現有 SQLite、相片、海報及 CSV 都不在映像內。若要搬站，先另行備份與驗證資料庫、media、private 和 R2 存取權，切勿直接切換正式網域。

## 發布

1. 將 GitHub 預設分支設成 `main` 或同步調整 workflow 的觸發條件和 OIDC 限制。本機目前是 `master`。啟用 Actions，將 GHCR 套件設為 private，授權此 repository 寫入。
2. 向 main 開 PR 只執行測試。合併後以 production target 建置 linux/amd64，發布至全小寫 `ghcr.io/owner/repository`，標籤為 main 與完整 40 碼 commit SHA。CI 使用暫時密鑰、SQLite 測試庫與測試信箱。核對 Actions 結果和 Packages 內的 digest，不要覆寫已發布的 SHA 標籤。
3. 以 read:packages 權限的專用帳號登入 GHCR。在 Windows、macOS 或 Linux 將下列 IMAGE 換成完整 SHA 的映像名稱。Apple Silicon 也使用 amd64。

```sh
docker login ghcr.io
docker pull --platform linux/amd64 IMAGE
docker image inspect IMAGE --format '{{.Architecture}} {{json .RepoDigests}}'
```

## 首次啟動

在有救援主控台的 amd64 Linux VPS 安裝 Docker Engine、Compose v2、Tailscale、OpenSSH、sudo 和 flock。確認 Docker 可執行 hello-world。用管理員金鑰登入，透過受保護管道上傳 deploy 目錄至 /opt/tixtar/deploy，只讓 root 寫入。正式環境檔與所有上層部署目錄都不可由 deploy 帳號修改。

填好 `.env.vps` 的 APP_IMAGE、DOMAIN、CLOUDFLARE_TUNNEL_TOKEN、GHCR_USERNAME、GHCR_TOKEN。帳號與 token 使用單行未加引號的值。將 DOMAIN 設為實際主機名，不含協定或路徑。確認資料庫密碼與 DATABASE_URL 一致、Resend 已驗證寄件者、R2 憑證適用於正式站。既有機密不可複製到 GitHub。以 root 執行以下命令。

```sh
cd /opt/tixtar/deploy
chmod 700 /opt/tixtar /opt/tixtar/deploy
chmod 600 .env.vps
docker login ghcr.io
dc() { docker compose --env-file .env.vps -f compose.vps.yml "$@"; }
dc config -q
dc pull
dc up -d --wait --wait-timeout 240
dc ps
dc exec -T web python -m docker.check_demo
docker logout ghcr.io
```

Cloudflare 建立專用 Tunnel，公開主機名指向 `http://web:8000`。VPS 無需對外發布 80、443、5432 或 6379。先用測試網域確認 HTTPS、登入、靜態資源、信件、CSV 和 R2。避免讓本機與 VPS 的同一 Tunnel 同時指向不同資料庫。一般停止用 `dc down`，不要加 `-v`，它會刪除 volume。

## 管理與部署權限

1. 管理電腦與 VPS 加入 tailnet。先在另一個終端以主機的 Tailscale 位址完成 OpenSSH 登入，核對 SSH 主機指紋，保留原連線和供應商救援主控台。確認 tailnet 管理者能登入後才限制 SSH 僅允許 tailscale0，並移除雲端防火牆的公網 22 規則。驗證公網 IPv4、IPv6 均無法連 SSH，並再次測試 tailnet。失聯時從救援主控台復原。
2. Tailscale policy 以 tagOwners 限制管理員可管理 tag:ci。grants 僅允許 tag:ci 到此 VPS 的 tcp:22，另保留管理者存取。檢查沒有更寬的全域允許規則。建立 GitHub OIDC trust，限定此 repository 與 production environment，僅允許 auth_keys 寫入和 tag:ci。GitHub production environment 的允許部署分支限制為 main。
3. 建立專用 deploy 帳號，禁用密碼、不加入 docker 或 sudo 群組。安裝程式如下。使用 root 管理的 SSH AuthorizedKeysFile，限該帳號，並關閉互動式登入、轉送及 TTY。保留執行 forced command 所需的 shell。

```sh
install -o root -g root -m 0755 deploy.sh /usr/local/sbin/deploy.sh
install -o root -g root -m 0755 github-deploy-command /usr/local/sbin/github-deploy-command
printf '%s\n' 'deploy ALL=(root) NOPASSWD: /usr/local/sbin/deploy.sh' > /root/tixtar-sudo
visudo -cf /root/tixtar-sudo && install -o root -g root -m 0440 /root/tixtar-sudo /etc/sudoers.d/tixtar
```

專用公鑰前綴為 `restrict,command="/usr/local/sbin/github-deploy-command"`，後接空格與公鑰。執行 `sshd -t` 後再重載 SSH。測試 `ssh deploy@HOST id` 和 `deploy main` 均被拒絕。透過 VPS 主控台核對 known_hosts 中的指紋。不得將管理員金鑰交給 CI。

4. GitHub production secrets 設定 TS_OAUTH_CLIENT_ID、TS_AUDIENCE、VPS_TAILSCALE_HOST、DEPLOY_SSH_PRIVATE_KEY、VPS_SSH_KNOWN_HOSTS。確認首次啟動完成才將 repository variable VPS_ENABLED 設為 true。runner 只能送出 `deploy <40 碼 SHA>`。部署目錄、Compose 和腳本的修改需由管理者另行更新。

## 驗收與回復

更新前備份 PostgreSQL 和檔案。正常換版先 pull，再暫停 Beat 與 worker，確認 web 初始化成功並健康才重建兩者。檢查 `dc ps` 及公開 HTTPS。失敗時舊環境檔仍保留，但容器可能已部分更新。若 migration 與舊版相容，在部署目錄以 root 執行下列命令。若不相容，先進入維護模式並還原已驗證的備份。

```sh
previous=$(cat .previous-image)
/usr/local/sbin/deploy.sh "${previous##*:}"
dc ps
```

參考 [第十三週教材](https://hackmd.io/@fong54388/r12cRwKxQg) 與 [Tailscale GitHub Action](https://github.com/tailscale/github-action)。
