#!/usr/bin/env bash
# Usage: bash scripts/m4/03-export-published-json.sh TASK_ID OUTPUT_JSON [--include-embeddings]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

[[ "$#" -ge 2 && "$#" -le 3 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID OUTPUT_JSON [--include-embeddings]" >&2; exit 2;
}
task_id="$1"
output="$2"
include_embeddings=0
if [[ "$#" -eq 3 ]]; then
  [[ "$3" == "--include-embeddings" ]] || {
    echo "Unknown option: $3" >&2; exit 2;
  }
  include_embeddings=1
fi
[[ "$output" == *.json ]] || { echo "OUTPUT_JSON must end with .json" >&2; exit 2; }

pod="$(worker_pod)"
output_dir="$(dirname -- "$output")"
[[ -d "$output_dir" ]] || { echo "Output directory does not exist: $output_dir" >&2; exit 1; }
temporary="$(mktemp "${output}.tmp.XXXXXX")"
trap 'rm -f -- "$temporary"' EXIT

kubectl -n "$namespace" exec -i "$pod" -- \
  python - "$task_id" "$include_embeddings" >"$temporary" <<'PY'
import asyncio
import json
import sys

from stellawiki.scan_store import connect_postgres


async def main():
    task_id = int(sys.argv[1])
    include_embeddings = sys.argv[2] == "1"
    connection = await connect_postgres()
    try:
        snapshot = await connection.fetchrow("""
            SELECT t.id AS task_id, t.status AS task_status, t.commit_id,
                   r.id AS repository_id, r.name AS repository_name,
                   s.id AS snapshot_id, s.status AS snapshot_status,
                   s.parser_version, s.generator_model, s.embedding_model,
                   s.embedding_dimensions, s.checksum, s.document_count,
                   s.published_at
            FROM scan_tasks t
            JOIN repositories r ON r.id = t.repository_id
            LEFT JOIN knowledge_snapshots s ON s.task_id = t.id
            WHERE t.id = $1
        """, task_id)
        if snapshot is None:
            raise SystemExit("task %s not found" % task_id)
        if snapshot["snapshot_status"] != "published":
            raise SystemExit(
                "task %s snapshot is %s, not currently published" %
                (task_id, snapshot["snapshot_status"] or "missing")
            )
        embedding_column = ", embedding::text AS embedding" if include_embeddings else ""
        documents = await connection.fetch("""
            SELECT id, kind, stable_key, title, content, evidence
        """ + embedding_column + """
            FROM knowledge_documents
            WHERE snapshot_id = $1
            ORDER BY kind, stable_key
        """, snapshot["snapshot_id"])
    finally:
        await connection.close()
    payload = {
        "snapshot": dict(snapshot),
        "embeddings_included": include_embeddings,
        "documents": [dict(document) for document in documents],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


asyncio.run(main())
PY

python3 -m json.tool "$temporary" >/dev/null
chmod 0600 "$temporary"
mv -f -- "$temporary" "$output"
trap - EXIT
echo "exported published snapshot JSON: $output"
echo "documents: $(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1], encoding="utf-8"))["documents"]))' "$output")"
echo "embeddings included: $([[ "$include_embeddings" -eq 1 ]] && echo yes || echo no)"
