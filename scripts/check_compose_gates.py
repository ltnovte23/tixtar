"""Exercise the real web startup script with temporary, isolated Compose projects."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]


def check(phase):
    name = "tixtar-check-" + uuid.uuid4().hex[:12]
    args = ["docker", "compose", "-p", name, "-f", "compose.yml", "-f", "-"]
    if phase != "success":
        args.extend(["--profile", "tunnel"])
    env = dict(os.environ, TUNNEL_TOKEN="", RESEND_API_KEY="", RESEND_FROM_EMAIL="",
               DJANGO_ALLOWED_HOSTS="demo.invalid", DJANGO_CSRF_TRUSTED_ORIGINS="https://demo.invalid")
    for key in ("DEMO_SECRET", "DEMO_POSTGRES_PASSWORD", "DEMO_REDIS_PASSWORD"):
        env[key] = secrets.token_urlsafe(40)
    for key in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME"):
        env[key] = ""
    # Use only tmpfs for DB, queue and files. No shared volumes or public connector.
    override = """
services:
  db:
    volumes: !reset []
    tmpfs: [/var/lib/postgresql/data]
  redis:
    volumes: !reset []
    tmpfs: [/data]
  web:
    ports: !reset []
    volumes: !reset []
    tmpfs: [/tmp]
  worker:
    volumes: !reset []
  beat:
    volumes: !reset []
  tunnel:
    command: ["version"]
"""
    failure = {
        "success": "",
        "migrate": "    environment:\n      DATABASE_URL: postgresql://tixtar@db:5432/nonexistent\n",
        "collectstatic": "    read_only: true\n",
    }[phase]
    override = override.replace("    ports:", failure + "    ports:")

    def run(*cmd):
        return subprocess.run(args + list(cmd), input=override, cwd=ROOT, env=env,
                              encoding="utf-8", errors="replace", capture_output=True, timeout=120)

    try:
        result = run("up", "-d", "--no-build", "--wait", "--wait-timeout", "80")
        if phase == "success":
            result.check_returncode()
            verify = run("exec", "-T", "web", "python", "-m", "docker.check_demo")
            verify.check_returncode()
            print(verify.stdout)
            beat = run("ps", "-q", "beat")
            beat.check_returncode()
            assert len(beat.stdout.splitlines()) == 1
            print("Web, worker and one Beat healthy")
            return
        assert result.returncode, "Stack unexpectedly started"
        logs = run("logs", "web").stdout
        assert phase in logs and "Starting gunicorn" not in logs, phase
        states = [json.loads(line) for line in run("ps", "-a", "--format", "json").stdout.splitlines()]
        by_service = {row["Service"]: row["State"] for row in states}
        assert by_service.get("web") == "exited", by_service
        assert all(by_service.get(s) in (None, "created") for s in ("worker", "beat", "tunnel")), by_service
        print(phase, "blocked startup", by_service)
    finally:
        # This randomly named test project never mounts the classroom volumes.
        run("down", "--volumes").check_returncode()


if __name__ == "__main__":
    subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], check=True)
    for scenario in ("success", "migrate", "collectstatic"):
        check(scenario)
