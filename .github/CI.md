# Tixtar CI 與 GHCR

唯一啟用的 workflow 是 `workflows/ci.yml`。原本包含部署的版本保存在同層的 `ci-with-deploy.yml.disabled`。不要直接將備份放回 workflows 目錄。

| Job | 觸發條件 | 權限 |
| --- | --- | --- |
| test | PR 的目標為 main，或 push 到 main | contents read |
| publish | push 到 main 且 test 成功 | contents read、packages write |

兩個 job 各自使用新的 GitHub 託管 Ubuntu 24.04 runner。test 以 Python 3.13 和 uv 0.9.18 執行 frozen 安裝，檢查 Django、migration、collectstatic，再跑完整 Django 測試。沒有啟用相依套件快取。

因為 manage.py 與 base settings 都會讀取 dotenv，測試環境停用 dotenv 並在執行時產生暫時的 DJANGO_SECRET_KEY。config.settings.ci 使用記憶體 SQLite、郵件、快取與 Celery 後端，避免測試寫入本機資料或呼叫外部服務。這些測試不涵蓋正式 PostgreSQL、Redis 或外部寄信。正式映像使用 config.settings.prod，啟動所需的 DATABASE_URL 等設定不會寫入映像。

publish 使用 GitHub 自動核發的 GITHUB_TOKEN。Dockerfile.prod 僅建置 linux/amd64。完整名稱為 `ghcr.io/<小寫擁有者>/<小寫儲存庫>`，同一個映像同時標記 main 和 push 事件的 40 碼 GITHUB_SHA。以該次 publish 的 Summary 為準，main 之後可能指向別的版本。私人套件須先具備讀取權限。

## 下載指定版本

每次成功發布後，Actions 摘要都有可直接複製的指令。若已在 GitHub 儲存庫的本機副本 checkout 到該次成功發布的 commit，且已登入 GitHub CLI，也可以在專案目錄以下列方式取得實際路徑和 SHA。這些步驟只供本機下載使用。

### macOS Intel

```sh
IMAGE="ghcr.io/$(gh repo view --json nameWithOwner --jq '.nameWithOwner | ascii_downcase')"
SHA=$(git rev-parse --verify HEAD)
docker pull "$IMAGE:$SHA"
docker pull "$IMAGE:main"
```

### macOS Apple Silicon

```sh
IMAGE="ghcr.io/$(gh repo view --json nameWithOwner --jq '.nameWithOwner | ascii_downcase')"
SHA=$(git rev-parse --verify HEAD)
docker pull --platform linux/amd64 "$IMAGE:$SHA"
docker pull --platform linux/amd64 "$IMAGE:main"
```

### Windows PowerShell（Docker Desktop 使用 Linux containers）

```powershell
$Image = "ghcr.io/$(gh repo view --json nameWithOwner --jq '.nameWithOwner | ascii_downcase')"
$Sha = git rev-parse --verify HEAD
docker pull "${Image}:$Sha"
docker pull "${Image}:main"
```
