#!/bin/bash
set -euo pipefail
[[ $# == 1 && $1 =~ ^[0-9a-f]{40}$ ]] || exit 64
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
cd /opt/tixtar/deploy
exec 9>.deploy.lock
flock -n 9 || exit 75
envfile=.env.vps
read_var() { sed -n "s/^$1=//p" "$envfile"; }
old=$(read_var APP_IMAGE)
[[ $old =~ ^(ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+):([0-9a-f]{40})$ ]] || exit 65
export APP_IMAGE="${BASH_REMATCH[1]}:$1"
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -f "$DOCKER_CONFIG/config.json" .env.vps.next; rmdir "$DOCKER_CONFIG" 2>/dev/null || true' EXIT
read_var GHCR_TOKEN | docker login ghcr.io -u "$(read_var GHCR_USERNAME)" --password-stdin >/dev/null
dc() { docker compose --env-file "$envfile" -f compose.vps.yml "$@"; }
dc config -q
for service in db redis; do
  container=$(dc ps -q "$service")
  [[ -n $container && $(docker inspect -f '{{.State.Health.Status}}' "$container") == healthy ]] || exit 69
done
dc pull web worker beat
if [[ "$old" != "$APP_IMAGE" ]]; then
  printf '%s\n' "$old" > .previous-image
fi
dc stop beat worker
if ! (dc up -d --no-deps --wait --wait-timeout 180 web &&
      dc up -d --no-deps --wait --wait-timeout 120 worker beat &&
      dc ps --quiet web worker beat >/dev/null); then
  echo "Deployment failed. Inspect migrations and restore the previous revision if compatible." >&2
  exit 1
fi
sed "s|^APP_IMAGE=.*|APP_IMAGE=$APP_IMAGE|" "$envfile" > .env.vps.next
mv .env.vps.next "$envfile"
echo "Deployed $1"
