#!/usr/bin/env bash
# Usage: bash deploy-postgres.sh --apply COMPOSE_FILE ENV_FILE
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
grep -Eq '^POSTGRES_PASSWORD=.{16,}$' "$env_file" || { echo "POSTGRES_PASSWORD must contain at least 16 characters" >&2; exit 1; }
chmod 0600 "$env_file"

nerdctl image inspect pgvector/pgvector:0.8.6-pg17-bookworm >/dev/null 2>&1 || {
  echo "missing image: pgvector/pgvector:0.8.6-pg17-bookworm; run scripts/data/import-data-images.sh first" >&2
  exit 1
}

nerdctl run --rm --user 0 -v /srv/stellawiki/postgresql:/data \
  pgvector/pgvector:0.8.6-pg17-bookworm chown -R postgres:postgres /data
nerdctl compose --env-file "$env_file" -f "$compose_file" up -d postgres

for _ in {1..30}; do
  nerdctl exec stellawiki-postgres pg_isready -U stellawiki -d stellawiki >/dev/null 2>&1 && break
  sleep 2
done
nerdctl exec stellawiki-postgres pg_isready -U stellawiki -d stellawiki
nerdctl exec stellawiki-postgres psql -U stellawiki -d stellawiki -Atc \
  "SELECT extname FROM pg_extension WHERE extname IN ('vector','pg_trgm') ORDER BY extname;"
