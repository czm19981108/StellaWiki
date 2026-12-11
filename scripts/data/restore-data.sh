#!/usr/bin/env bash
# Destructive restore for the empty/test environment only.
# Usage: bash restore-data.sh --apply BACKUP_DIRECTORY
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 2 ]]; then
  echo "usage: bash $0 --apply BACKUP_DIRECTORY" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.194; then
  echo "run as root on 12.103.47.194" >&2
  exit 1
fi
backup="$2"
(cd "$backup" && sha256sum -c SHA256SUMS)

nerdctl cp "$backup/postgres.dump" stellawiki-postgres:/tmp/postgres.dump
nerdctl exec stellawiki-postgres dropdb -U stellawiki --if-exists stellawiki
nerdctl exec stellawiki-postgres createdb -U stellawiki stellawiki
nerdctl exec stellawiki-postgres pg_restore -U stellawiki -d stellawiki /tmp/postgres.dump
nerdctl exec stellawiki-postgres rm -f /tmp/postgres.dump

nerdctl cp "$backup/rabbitmq-definitions.json" stellawiki-rabbitmq:/tmp/definitions.json
nerdctl exec stellawiki-rabbitmq rabbitmqctl import_definitions /tmp/definitions.json
nerdctl exec stellawiki-rabbitmq rm -f /tmp/definitions.json
echo "restore complete"
