"""Generate only the Compose credentials. Never replace a previous installation."""
from pathlib import Path
from secrets import token_urlsafe
from subprocess import check_output

target = Path(__file__).resolve().parent.parent / ".env.docker"
if target.exists():
    print("Existing .env.docker preserved.")
    raise SystemExit(0)
volumes = check_output(["docker", "volume", "ls", "--format", "{{.Name}}"], text=True)
if "tixtar-classroom_pgdata" in volumes.splitlines():
    raise SystemExit("Existing PostgreSQL volume found. Restore the original .env.docker first.")
with target.open("x", encoding="utf8") as env:
    for name in ("DEMO_SECRET", "DEMO_POSTGRES_PASSWORD", "DEMO_REDIS_PASSWORD"):
        env.write(f"{name}={token_urlsafe(48)}\n")
