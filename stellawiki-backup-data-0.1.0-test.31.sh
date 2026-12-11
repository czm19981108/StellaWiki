#!/usr/bin/env bash
# Usage: bash backup-data.sh --apply [BACKUP_ROOT]
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -gt 2 ]]; then
  echo "usage: bash $0 --apply [BACKUP_ROOT]" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.194; then
  echo "run as root on 12.103.47.194" >&2
  exit 1
fi
backup_root="${2:-/srv/stellawiki/backups}"
pg_compression="${BACKUP_PG_COMPRESSION:-0}"
[[ "$pg_compression" =~ ^[0-9]$ ]] || {
  echo "BACKUP_PG_COMPRESSION must be an integer from 0 to 9" >&2
  exit 2
}
timestamp="$(date +%Y%m%d-%H%M%S)"
install -d -m 0700 "$backup_root"
target="$(mktemp -d "$backup_root/$timestamp.XXXXXX")"

started=$SECONDS
echo "backing up PostgreSQL (compression=$pg_compression)" >&2
nerdctl exec stellawiki-postgres pg_dump -U stellawiki -d stellawiki -Fc -Z "$pg_compression" \
  | tee "$target/postgres.dump" \
  | sha256sum | awk '{print $1 "  postgres.dump"}' > "$target/SHA256SUMS"
test -s "$target/postgres.dump"
echo "PostgreSQL dump and checksum: $((SECONDS - started))s" >&2

started=$SECONDS
nerdctl exec stellawiki-rabbitmq rabbitmqctl export_definitions /tmp/definitions.json >&2
nerdctl cp stellawiki-rabbitmq:/tmp/definitions.json "$target/rabbitmq-definitions.json" >&2
nerdctl exec stellawiki-rabbitmq rm -f /tmp/definitions.json >&2
test -s "$target/rabbitmq-definitions.json"
(cd "$target" && sha256sum rabbitmq-definitions.json >> SHA256SUMS)
echo "RabbitMQ definitions and checksum: $((SECONDS - started))s" >&2
echo "$target"
