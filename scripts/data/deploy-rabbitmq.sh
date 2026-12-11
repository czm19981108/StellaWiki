#!/usr/bin/env bash
# Usage: bash deploy-rabbitmq.sh --apply COMPOSE_FILE ENV_FILE
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 3 ]]; then
  echo "usage: bash $0 --apply COMPOSE_FILE ENV_FILE" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.194; then
  echo "run as root on 12.103.47.194" >&2
  exit 1
fi

compose_file="$2"
env_file="$3"
grep -Eq '^RABBITMQ_PASSWORD=.{16,}$' "$env_file" || { echo "RABBITMQ_PASSWORD must contain at least 16 characters" >&2; exit 1; }
chmod 0600 "$env_file"

nerdctl image inspect rabbitmq:4.1.8-management-alpine >/dev/null 2>&1 || {
  echo "missing image: rabbitmq:4.1.8-management-alpine; run scripts/data/import-data-images.sh first" >&2
  exit 1
}

nerdctl run --rm --user 0 -v /srv/stellawiki/rabbitmq:/data \
  rabbitmq:4.1.8-management-alpine chown -R rabbitmq:rabbitmq /data
nerdctl compose --env-file "$env_file" -f "$compose_file" up -d rabbitmq

for _ in {1..60}; do
  nerdctl exec stellawiki-rabbitmq rabbitmq-diagnostics -q check_running >/dev/null 2>&1 && break
  sleep 2
done
nerdctl exec stellawiki-rabbitmq rabbitmq-diagnostics -q check_running
nerdctl exec stellawiki-rabbitmq rabbitmqctl list_users
