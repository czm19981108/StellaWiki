#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
temporary="$(mktemp -d)"
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/bin"

cat > "$temporary/bin/id" <<'SH'
#!/usr/bin/env bash
[[ "$1" == "-u" ]] && echo 0
SH
cat > "$temporary/bin/ip" <<'SH'
#!/usr/bin/env bash
echo 'inet 12.103.47.194/24'
SH
cat > "$temporary/bin/nerdctl" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2 $3" in
  'exec stellawiki-postgres pg_dump')
    [[ "${MOCK_PG_DUMP_FAIL:-0}" == 1 ]] && exit 9
    printf 'PGDMPmock-archive\n' ;;
  'exec stellawiki-rabbitmq rabbitmqctl') ;;
  'exec stellawiki-rabbitmq rm') ;;
  'cp stellawiki-rabbitmq:/tmp/definitions.json '*) printf '{}\n' > "$3" ;;
  *) echo "unexpected nerdctl call: $*" >&2; exit 1 ;;
esac
SH
chmod +x "$temporary/bin/"*

target="$(PATH="$temporary/bin:$PATH" bash "$script_dir/backup-data.sh" \
  --apply "$temporary/backups")"
test -s "$target/postgres.dump"
test -s "$target/rabbitmq-definitions.json"
(cd "$target" && sha256sum -c SHA256SUMS)
grep -qx 'PGDMPmock-archive' "$target/postgres.dump"
if PATH="$temporary/bin:$PATH" MOCK_PG_DUMP_FAIL=1 \
  bash "$script_dir/backup-data.sh" --apply "$temporary/backups" >/dev/null 2>&1; then
  echo 'failed pg_dump was accepted' >&2
  exit 1
fi
if PATH="$temporary/bin:$PATH" BACKUP_PG_COMPRESSION=bad \
  bash "$script_dir/backup-data.sh" --apply "$temporary/backups" >/dev/null 2>&1; then
  echo 'invalid compression was accepted' >&2
  exit 1
fi
